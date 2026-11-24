#!/usr/bin/env bash
# Provisions the main Assignment 3 infrastructure with the AWS CLI:
#   S3 buckets B1 (frontend, static website) and B2 (photos)
#   IAM roles + Lambda functions LF1 (index-photos) and LF2 (search-photos)
#   S3 PUT trigger B2 -> LF1
# Prerequisites: OpenSearch domain "photos" (create_opensearch.sh) and the Lex bot (setup_lex_bot.py).
set -euo pipefail

REGION=us-east-1
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
B1=${B1:-photo-album-b1-frontend-$ACCOUNT}
B2=${B2:-photo-album-b2-photos-$ACCOUNT}
LEX_BOT_ID=${LEX_BOT_ID:?set LEX_BOT_ID}
LEX_BOT_ALIAS_ID=${LEX_BOT_ALIAS_ID:?set LEX_BOT_ALIAS_ID}
OS_HOST=$(aws opensearch describe-domain --domain-name photos --query 'DomainStatus.Endpoint' --output text)
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(dirname "$HERE")

echo "== Buckets"
for b in "$B1" "$B2"; do
  aws s3api head-bucket --bucket "$b" 2>/dev/null || aws s3api create-bucket --bucket "$b" --region $REGION
  aws s3api put-public-access-block --bucket "$b" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=false,RestrictPublicBuckets=false
  aws s3api put-bucket-policy --bucket "$b" --policy "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Sid\":\"PublicRead\",\"Effect\":\"Allow\",\"Principal\":\"*\",\"Action\":\"s3:GetObject\",\"Resource\":\"arn:aws:s3:::$b/*\"}]}"
done
aws s3 website "s3://$B1" --index-document index.html --error-document index.html
aws s3api put-bucket-cors --bucket "$B2" --cors-configuration '{"CORSRules":[{"AllowedOrigins":["*"],"AllowedMethods":["GET","PUT","HEAD"],"AllowedHeaders":["*"]}]}'

echo "== IAM roles"
TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
mkrole() { aws iam get-role --role-name "$1" >/dev/null 2>&1 || aws iam create-role --role-name "$1" --assume-role-policy-document "$TRUST" >/dev/null; \
  aws iam attach-role-policy --role-name "$1" --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole; }
mkrole index-photos-role
mkrole search-photos-role
aws iam put-role-policy --role-name index-photos-role --policy-name index-photos-access --policy-document "{
 \"Version\":\"2012-10-17\",\"Statement\":[
  {\"Effect\":\"Allow\",\"Action\":[\"s3:GetObject\",\"s3:HeadObject\"],\"Resource\":\"arn:aws:s3:::$B2/*\"},
  {\"Effect\":\"Allow\",\"Action\":\"rekognition:DetectLabels\",\"Resource\":\"*\"},
  {\"Effect\":\"Allow\",\"Action\":\"es:ESHttp*\",\"Resource\":\"arn:aws:es:$REGION:$ACCOUNT:domain/photos/*\"}]}"
aws iam put-role-policy --role-name search-photos-role --policy-name search-photos-access --policy-document "{
 \"Version\":\"2012-10-17\",\"Statement\":[
  {\"Effect\":\"Allow\",\"Action\":[\"lex:RecognizeText\",\"lex:RecognizeUtterance\"],\"Resource\":\"arn:aws:lex:$REGION:$ACCOUNT:bot-alias/$LEX_BOT_ID/*\"},
  {\"Effect\":\"Allow\",\"Action\":\"es:ESHttp*\",\"Resource\":\"arn:aws:es:$REGION:$ACCOUNT:domain/photos/*\"}]}"
sleep 10  # IAM propagation

echo "== Lambda functions"
bash "$ROOT/lambda-functions/build.sh"
deploy_fn() { # name role env
  if aws lambda get-function --function-name "$1" >/dev/null 2>&1; then
    aws lambda update-function-code --function-name "$1" --zip-file "fileb://$ROOT/lambda-functions/dist/$1.zip" >/dev/null
    aws lambda wait function-updated --function-name "$1"
    aws lambda update-function-configuration --function-name "$1" --environment "$3" >/dev/null
  else
    aws lambda create-function --function-name "$1" --runtime python3.12 --handler lambda_function.lambda_handler \
      --role "arn:aws:iam::$ACCOUNT:role/$2" --zip-file "fileb://$ROOT/lambda-functions/dist/$1.zip" \
      --timeout 30 --memory-size 256 --environment "$3" >/dev/null
  fi
  aws lambda wait function-updated --function-name "$1"
}
deploy_fn index-photos index-photos-role "Variables={OPENSEARCH_HOST=$OS_HOST}"
deploy_fn search-photos search-photos-role "Variables={OPENSEARCH_HOST=$OS_HOST,LEX_BOT_ID=$LEX_BOT_ID,LEX_BOT_ALIAS_ID=$LEX_BOT_ALIAS_ID}"

echo "== S3 PUT trigger B2 -> LF1"
aws lambda add-permission --function-name index-photos --statement-id s3-put-trigger --action lambda:InvokeFunction \
  --principal s3.amazonaws.com --source-arn "arn:aws:s3:::$B2" --source-account "$ACCOUNT" >/dev/null 2>&1 || true
aws s3api put-bucket-notification-configuration --bucket "$B2" --notification-configuration "{
 \"LambdaFunctionConfigurations\":[{\"Id\":\"index-photos-on-put\",
 \"LambdaFunctionArn\":\"arn:aws:lambda:$REGION:$ACCOUNT:function:index-photos\",\"Events\":[\"s3:ObjectCreated:Put\"]}]}"

echo "Done. B1=$B1 B2=$B2 OS_HOST=$OS_HOST"
