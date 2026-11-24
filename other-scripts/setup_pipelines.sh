#!/usr/bin/env bash
# Creates CodePipeline P1 (Lambda functions) and P2 (frontend) sourced from GitHub
# through an AWS CodeConnections connection. Every push to main triggers both.
#   GITHUB_REPO=owner/repo CONNECTION_ARN=arn:aws:codeconnections:... bash setup_pipelines.sh
set -euo pipefail
REGION=us-east-1
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
GITHUB_REPO=${GITHUB_REPO:?set GITHUB_REPO=owner/repo}
CONNECTION_ARN=${CONNECTION_ARN:?set CONNECTION_ARN}
BRANCH=${BRANCH:-main}
B1=${B1:-photo-album-b1-frontend-$ACCOUNT}
ARTIFACTS=photo-album-pipeline-artifacts-$ACCOUNT

aws s3api head-bucket --bucket "$ARTIFACTS" 2>/dev/null || aws s3api create-bucket --bucket "$ARTIFACTS" --region $REGION >/dev/null

echo "== CodeBuild role"
aws iam get-role --role-name photo-album-codebuild-role >/dev/null 2>&1 || aws iam create-role --role-name photo-album-codebuild-role \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"codebuild.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
aws iam put-role-policy --role-name photo-album-codebuild-role --policy-name codebuild-deploy --policy-document "{
 \"Version\":\"2012-10-17\",\"Statement\":[
  {\"Effect\":\"Allow\",\"Action\":[\"logs:CreateLogGroup\",\"logs:CreateLogStream\",\"logs:PutLogEvents\"],\"Resource\":\"*\"},
  {\"Effect\":\"Allow\",\"Action\":[\"s3:GetObject\",\"s3:GetObjectVersion\",\"s3:PutObject\"],\"Resource\":\"arn:aws:s3:::$ARTIFACTS/*\"},
  {\"Effect\":\"Allow\",\"Action\":[\"lambda:UpdateFunctionCode\",\"lambda:GetFunction\"],\"Resource\":[
     \"arn:aws:lambda:$REGION:$ACCOUNT:function:index-photos\",\"arn:aws:lambda:$REGION:$ACCOUNT:function:search-photos\"]},
  {\"Effect\":\"Allow\",\"Action\":[\"s3:ListBucket\",\"s3:PutObject\",\"s3:DeleteObject\",\"s3:GetObject\"],\"Resource\":[\"arn:aws:s3:::$B1\",\"arn:aws:s3:::$B1/*\"]},
  {\"Effect\":\"Allow\",\"Action\":\"apigateway:GET\",\"Resource\":\"*\"}]}"

echo "== CodePipeline role"
aws iam get-role --role-name photo-album-codepipeline-role >/dev/null 2>&1 || aws iam create-role --role-name photo-album-codepipeline-role \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"codepipeline.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
aws iam put-role-policy --role-name photo-album-codepipeline-role --policy-name codepipeline-access --policy-document "{
 \"Version\":\"2012-10-17\",\"Statement\":[
  {\"Effect\":\"Allow\",\"Action\":[\"s3:GetObject\",\"s3:GetObjectVersion\",\"s3:PutObject\",\"s3:GetBucketVersioning\"],\"Resource\":[\"arn:aws:s3:::$ARTIFACTS\",\"arn:aws:s3:::$ARTIFACTS/*\"]},
  {\"Effect\":\"Allow\",\"Action\":[\"codestar-connections:UseConnection\",\"codeconnections:UseConnection\"],\"Resource\":\"$CONNECTION_ARN\"},
  {\"Effect\":\"Allow\",\"Action\":[\"codebuild:StartBuild\",\"codebuild:BatchGetBuilds\"],\"Resource\":\"*\"}]}"
sleep 10

mkproject() { # name buildspec [env]
  local env='[]'
  [ -n "${3:-}" ] && env="$3"
  aws codebuild delete-project --name "$1" >/dev/null 2>&1 || true
  aws codebuild create-project --name "$1" \
    --source "{\"type\":\"CODEPIPELINE\",\"buildspec\":\"$2\"}" \
    --artifacts '{"type":"CODEPIPELINE"}' \
    --environment "{\"type\":\"LINUX_CONTAINER\",\"image\":\"aws/codebuild/amazonlinux-x86_64-standard:5.0\",\"computeType\":\"BUILD_GENERAL1_SMALL\",\"environmentVariables\":$env}" \
    --service-role "arn:aws:iam::$ACCOUNT:role/photo-album-codebuild-role" >/dev/null
}
mkproject photo-album-lambdas-build lambda-functions/buildspec.yml
mkproject photo-album-frontend-deploy front-end/buildspec.yml "[{\"name\":\"FRONTEND_BUCKET\",\"value\":\"$B1\",\"type\":\"PLAINTEXT\"}]"

mkpipeline() { # name project stage-name
  cat > /tmp/pipeline-$1.json <<EOF
{"pipeline":{"name":"$1","pipelineType":"V2","executionMode":"QUEUED",
 "roleArn":"arn:aws:iam::$ACCOUNT:role/photo-album-codepipeline-role",
 "artifactStore":{"type":"S3","location":"$ARTIFACTS"},
 "stages":[
  {"name":"Source","actions":[{"name":"GitHub","actionTypeId":{"category":"Source","owner":"AWS","provider":"CodeStarSourceConnection","version":"1"},
    "configuration":{"ConnectionArn":"$CONNECTION_ARN","FullRepositoryId":"$GITHUB_REPO","BranchName":"$BRANCH","DetectChanges":"true"},
    "outputArtifacts":[{"name":"SourceOutput"}]}]},
  {"name":"$3","actions":[{"name":"CodeBuild","actionTypeId":{"category":"Build","owner":"AWS","provider":"CodeBuild","version":"1"},
    "configuration":{"ProjectName":"$2"},"inputArtifacts":[{"name":"SourceOutput"}],"outputArtifacts":[{"name":"BuildOutput"}]}]}]}}
EOF
  if aws codepipeline get-pipeline --name "$1" >/dev/null 2>&1; then
    aws codepipeline update-pipeline --cli-input-json "file:///tmp/pipeline-$1.json" >/dev/null
  else
    aws codepipeline create-pipeline --cli-input-json "file:///tmp/pipeline-$1.json" >/dev/null
  fi
  echo "pipeline $1 ready"
}
mkpipeline photo-album-lambdas-pipeline photo-album-lambdas-build Build-and-Deploy-Lambdas
mkpipeline photo-album-frontend-pipeline photo-album-frontend-deploy Deploy-Frontend-to-S3
