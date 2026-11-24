"""LF2 - search-photos

GET /search?q={query text}
1. Disambiguates the query with the Amazon Lex V2 bot (SearchIntent).
2. If Lex yields keywords K1..Kn, searches the OpenSearch "photos" index.
3. Otherwise returns an empty result list.
Response (per swagger): {"results": [{"url": "...", "labels": [...]}]}
"""
import json
import logging
import os
import re
import urllib.parse
import uuid

import boto3
from opensearchpy import OpenSearch, RequestsHttpConnection, AWSV4SignerAuth

logger = logging.getLogger()
logger.setLevel(logging.INFO)

REGION = os.environ.get("AWS_REGION", "us-east-1")
OS_HOST = os.environ["OPENSEARCH_HOST"]
INDEX = os.environ.get("OPENSEARCH_INDEX", "photos")
BOT_ID = os.environ["LEX_BOT_ID"]
BOT_ALIAS_ID = os.environ["LEX_BOT_ALIAS_ID"]
LOCALE_ID = os.environ.get("LEX_LOCALE_ID", "en_US")

lex = boto3.client("lexv2-runtime")
opensearch = OpenSearch(
    hosts=[{"host": OS_HOST, "port": 443}],
    http_auth=AWSV4SignerAuth(boto3.Session().get_credentials(), REGION, "es"),
    use_ssl=True,
    verify_certs=True,
    connection_class=RequestsHttpConnection,
    timeout=20,
)

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,X-Api-Key,x-amz-meta-customLabels",
    "Access-Control-Allow-Methods": "GET,PUT,OPTIONS",
    "Content-Type": "application/json",
}

# words that may leak into a slot value and are not real labels
STOPWORDS = {
    "a", "an", "the", "me", "show", "find", "get", "give", "photo", "photos",
    "picture", "pictures", "pic", "pics", "image", "images", "of", "with",
    "in", "them", "and", "or", "some", "any", "all", "please", "containing",
}


def respond(status, body):
    return {"statusCode": status, "headers": CORS_HEADERS, "body": json.dumps(body)}


def keywords_from_lex(query):
    """Ask Lex to disambiguate the query; return the keyword slot values.

    Lex can leave a slot empty for words it never saw (e.g. a custom label
    "Whiskers"), so once Lex classifies the query as SearchIntent the words of the
    query (minus filler words) are added to the slot values.
    """
    response = lex.recognize_text(
        botId=BOT_ID,
        botAliasId=BOT_ALIAS_ID,
        localeId=LOCALE_ID,
        sessionId=str(uuid.uuid4()),
        text=query,
    )
    intent = response.get("sessionState", {}).get("intent", {})
    logger.info("Lex intent: %s", json.dumps(intent))
    if intent.get("name") != "SearchIntent":
        return []

    keywords = []
    for slot in (intent.get("slots") or {}).values():
        if not slot or "value" not in slot:
            continue
        value = slot["value"].get("interpretedValue") or slot["value"].get("originalValue")
        if value:
            keywords.append(value)
    # Also add the words of the classified query, so a word Lex did not put in a
    # slot ("sam and whiskers" -> only "sam" in a slot) is still searched.
    keywords.append(response.get("inputTranscript") or query)
    return clean_keywords(keywords)


def clean_keywords(raw_keywords):
    """Split values like "cats and dogs" and drop filler words."""
    keywords = []
    for raw in raw_keywords:
        for part in re.split(r",|\band\b|\bor\b|&", raw.lower()):
            words = [w for w in re.findall(r"[a-z0-9']+", part) if w not in STOPWORDS]
            if words:
                phrase = " ".join(words)
                if phrase not in keywords:
                    keywords.append(phrase)
    return keywords


def search_photos(keywords):
    # A photo matches if ANY keyword matches one of its labels.
    # The english analyzer handles case and plurals (dogs -> dog).
    query = {
        "size": 100,
        "query": {
            "bool": {
                "should": [
                    {"match": {"labels": {"query": keyword, "operator": "and"}}}
                    for keyword in keywords
                ],
                "minimum_should_match": 1,
            }
        },
    }
    result = opensearch.search(index=INDEX, body=query)
    photos = []
    for hit in result["hits"]["hits"]:
        source = hit["_source"]
        url = "https://{}.s3.amazonaws.com/{}".format(
            source["bucket"], urllib.parse.quote(source["objectKey"])
        )
        photos.append({"url": url, "labels": source.get("labels", [])})
    return photos


def lambda_handler(event, context):
    logger.info("Event: %s", json.dumps(event))
    params = event.get("queryStringParameters") or {}
    query = (params.get("q") or "").strip()
    if not query:
        return respond(200, {"results": []})

    try:
        keywords = keywords_from_lex(query)
        if not keywords:
            # Lex may route an unseen single word (e.g. a custom label like "Whiskers")
            # to FallbackIntent; re-ask Lex with the query framed as a search sentence.
            keywords = keywords_from_lex("show me " + query)
        logger.info("Query %r -> keywords %s", query, keywords)
        if not keywords:
            return respond(200, {"results": []})
        return respond(200, {"results": search_photos(keywords), "keywords": keywords})
    except Exception as exc:  # noqa: BLE001
        logger.exception("Search failed")
        return respond(500, {"code": 500, "message": str(exc)})
