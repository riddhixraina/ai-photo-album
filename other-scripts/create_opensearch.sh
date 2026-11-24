#!/usr/bin/env bash
# Creates the OpenSearch (ElasticSearch) domain "photos" used to index photo labels.
set -euo pipefail
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
aws opensearch create-domain --domain-name photos --engine-version OpenSearch_2.19 \
 --cluster-config InstanceType=t3.small.search,InstanceCount=1 \
 --ebs-options EBSEnabled=true,VolumeType=gp3,VolumeSize=10 \
 --encryption-at-rest-options Enabled=true --node-to-node-encryption-options Enabled=true \
 --domain-endpoint-options EnforceHTTPS=true \
 --access-policies "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Principal\":{\"AWS\":\"arn:aws:iam::$ACCOUNT:root\"},\"Action\":\"es:*\",\"Resource\":\"arn:aws:es:us-east-1:$ACCOUNT:domain/photos/*\"}]}"
