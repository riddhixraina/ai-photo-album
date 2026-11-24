"""LF1 - index-photos

Triggered by S3 PUT events on the photos bucket (B2).
1. Detects labels in the image with Amazon Rekognition (detectLabels).
2. Reads the x-amz-meta-customLabels metadata with S3 headObject (array A1).
3. Stores a JSON document in the OpenSearch "photos" index:
   {objectKey, bucket, createdTimestamp, labels: [...custom labels, ...rekognition labels]}
"""
import json
import logging
import os
import urllib.parse

import boto3
from opensearchpy import OpenSearch, RequestsHttpConnection, AWSV4SignerAuth

logger = logging.getLogger()
logger.setLevel(logging.INFO)

REGION = os.environ.get("AWS_REGION", "us-east-1")
OS_HOST = os.environ["OPENSEARCH_HOST"]
INDEX = os.environ.get("OPENSEARCH_INDEX", "photos")
MIN_CONFIDENCE = float(os.environ.get("MIN_CONFIDENCE", "70"))

s3 = boto3.client("s3")
rekognition = boto3.client("rekognition")

opensearch = OpenSearch(
    hosts=[{"host": OS_HOST, "port": 443}],
    http_auth=AWSV4SignerAuth(boto3.Session().get_credentials(), REGION, "es"),
    use_ssl=True,
    verify_certs=True,
    connection_class=RequestsHttpConnection,
    timeout=20,
)

INDEX_MAPPING = {
    "mappings": {
        "properties": {
            "objectKey": {"type": "keyword"},
            "bucket": {"type": "keyword"},
            "createdTimestamp": {"type": "date", "format": "yyyy-MM-dd'T'HH:mm:ss"},
            # english analyzer -> lowercase + stemming, so "dogs" matches "Dog"
            "labels": {
                "type": "text",
                "analyzer": "english",
                "fields": {"raw": {"type": "keyword"}},
            },
        }
    }
}


def ensure_index():
    if not opensearch.indices.exists(index=INDEX):
        logger.info("Creating index %s", INDEX)
        # ignore=400: another concurrent invocation may have just created it
        opensearch.indices.create(index=INDEX, body=INDEX_MAPPING, ignore=400)


def get_custom_labels(bucket, key):
    """headObject -> x-amz-meta-customLabels (S3 lowercases metadata keys)."""
    head = s3.head_object(Bucket=bucket, Key=key)
    metadata = {k.lower(): v for k, v in head.get("Metadata", {}).items()}
    raw = metadata.get("customlabels", "")
    labels = [label.strip() for label in raw.split(",") if label.strip()]
    return labels, head["LastModified"]


def detect_labels(bucket, key):
    response = rekognition.detect_labels(
        Image={"S3Object": {"Bucket": bucket, "Name": key}},
        MaxLabels=50,
        MinConfidence=MIN_CONFIDENCE,
    )
    labels = []
    for label in response["Labels"]:
        labels.append(label["Name"])
        for alias in label.get("Aliases", []):
            labels.append(alias["Name"])
    return labels


def dedupe(labels):
    seen, result = set(), []
    for label in labels:
        if label.lower() not in seen:
            seen.add(label.lower())
            result.append(label)
    return result


def lambda_handler(event, context):
    logger.info("Event: %s", json.dumps(event))
    ensure_index()
    indexed = []
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])

        custom_labels, last_modified = get_custom_labels(bucket, key)  # A1
        rekognition_labels = detect_labels(bucket, key)
        labels = dedupe(custom_labels + rekognition_labels)

        document = {
            "objectKey": key,
            "bucket": bucket,
            "createdTimestamp": last_modified.strftime("%Y-%m-%dT%H:%M:%S"),
            "labels": labels,
        }
        logger.info("Indexing document: %s", json.dumps(document))
        opensearch.index(index=INDEX, id=f"{bucket}/{key}", body=document, refresh=True)
        indexed.append(document)

    return {"statusCode": 200, "body": json.dumps({"indexed": indexed})}
