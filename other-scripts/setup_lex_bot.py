"""Creates the Amazon Lex V2 bot used by LF2 to disambiguate search queries.

Bot: PhotoSearchBot, one intent "SearchIntent" with two optional keyword slots,
so it picks up keyword searches ("trees") and sentence searches
("show me photos with trees and birds in them").

Usage: python setup_lex_bot.py   -> prints BOT_ID and BOT_ALIAS_ID
"""
import json
import time

import boto3

REGION = "us-east-1"
BOT_NAME = "PhotoSearchBot"
LOCALE = "en_US"
ROLE_NAME = "PhotoSearchLexRole"

iam = boto3.client("iam")
lex = boto3.client("lexv2-models", region_name=REGION)

SAMPLE_KEYWORDS = [
    "dog", "dogs", "cat", "cats", "tree", "trees", "bird", "birds", "person",
    "people", "car", "cars", "beach", "mountain", "mountains", "flower",
    "flowers", "sky", "water", "food", "city", "building", "buildings",
    "animal", "animals", "park", "ball", "grass", "sunset", "snow", "ocean",
    "pet", "child", "man", "woman", "bicycle", "boat", "road", "landmark",
    "bridge", "computer", "phone", "book", "pizza", "horse", "plant", "Sam", "Sally",
]

ONE = "{KeywordOne}"
TWO = "{KeywordTwo}"
UTTERANCES = [
    ONE,
    f"{ONE} and {TWO}",
    f"{ONE} {TWO}",
    f"{ONE} or {TWO}",
    f"show me {ONE}",
    f"show {ONE}",
    f"show me {ONE} and {TWO}",
    f"show me {ONE} or {TWO}",
    f"show me photos of {ONE}",
    f"show me photos of {ONE} and {TWO}",
    f"show me photos with {ONE}",
    f"show me photos with {ONE} in them",
    f"show me photos with {ONE} and {TWO}",
    f"show me photos with {ONE} and {TWO} in them",
    f"show me pictures of {ONE}",
    f"show me pictures of {ONE} and {TWO}",
    f"show me images of {ONE}",
    f"show me images of {ONE} and {TWO}",
    f"show me the {ONE}",
    f"photos of {ONE}",
    f"photos of {ONE} and {TWO}",
    f"photos with {ONE}",
    f"photos with {ONE} and {TWO}",
    f"pictures of {ONE}",
    f"pictures with {ONE} and {TWO}",
    f"images of {ONE}",
    f"find {ONE}",
    f"find {ONE} and {TWO}",
    f"find photos of {ONE}",
    f"find photos of {ONE} and {TWO}",
    f"search for {ONE}",
    f"search for {ONE} and {TWO}",
    f"i want to see {ONE}",
    f"i want to see {ONE} and {TWO}",
    f"give me {ONE}",
    f"give me {ONE} and {TWO}",
    f"get me photos of {ONE}",
    f"display {ONE}",
    f"display {ONE} and {TWO}",
    f"any {ONE}",
    f"do you have photos of {ONE}",
    f"do you have pictures of {ONE} and {TWO}",
]


def wait(fn, key, ok, fail=("Failed",), **kwargs):
    while True:
        try:
            status = fn(**kwargs)[key]
        except lex.exceptions.ResourceNotFoundException:
            status = "NotFoundYet"
        print(f"  {fn.__name__}: {status}")
        if status in ok:
            return
        if status in fail:
            raise RuntimeError(json.dumps(fn(**kwargs), default=str))
        time.sleep(5)


def get_role_arn():
    trust = {
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"Service": "lexv2.amazonaws.com"},
            "Action": "sts:AssumeRole",
        }],
    }
    try:
        return iam.get_role(RoleName=ROLE_NAME)["Role"]["Arn"]
    except iam.exceptions.NoSuchEntityException:
        arn = iam.create_role(RoleName=ROLE_NAME, AssumeRolePolicyDocument=json.dumps(trust))["Role"]["Arn"]
        time.sleep(10)  # IAM propagation
        return arn


def main():
    role_arn = get_role_arn()

    bot_id = lex.create_bot(
        botName=BOT_NAME,
        description="Disambiguates natural language photo search queries",
        roleArn=role_arn,
        dataPrivacy={"childDirected": False},
        idleSessionTTLInSeconds=300,
    )["botId"]
    print("botId", bot_id)
    wait(lex.describe_bot, "botStatus", ("Available",), botId=bot_id)

    lex.create_bot_locale(
        botId=bot_id, botVersion="DRAFT", localeId=LOCALE,
        nluIntentConfidenceThreshold=0.40,
    )
    wait(lex.describe_bot_locale, "botLocaleStatus", ("NotBuilt", "Built"),
         botId=bot_id, botVersion="DRAFT", localeId=LOCALE)

    slot_type_id = lex.create_slot_type(
        slotTypeName="KeywordType",
        description="Any photo label / keyword",
        botId=bot_id, botVersion="DRAFT", localeId=LOCALE,
        slotTypeValues=[{"sampleValue": {"value": v}} for v in SAMPLE_KEYWORDS],
        # OriginalValue -> any word the user says is accepted, not only the samples
        valueSelectionSetting={"resolutionStrategy": "OriginalValue"},
    )["slotTypeId"]

    intent_id = lex.create_intent(
        intentName="SearchIntent",
        description="Search the photo album by keywords",
        botId=bot_id, botVersion="DRAFT", localeId=LOCALE,
        sampleUtterances=[{"utterance": "show me photos"}],
    )["intentId"]

    slot_ids = []
    for name in ("KeywordOne", "KeywordTwo"):
        slot_ids.append(lex.create_slot(
            slotName=name,
            slotTypeId=slot_type_id,
            botId=bot_id, botVersion="DRAFT", localeId=LOCALE, intentId=intent_id,
            valueElicitationSetting={
                "slotConstraint": "Optional",
                "promptSpecification": {
                    "messageGroups": [{"message": {"plainTextMessage": {"value": "What would you like to search for?"}}}],
                    "maxRetries": 1,
                    "allowInterrupt": True,
                },
            },
        )["slotId"])

    lex.update_intent(
        intentId=intent_id,
        intentName="SearchIntent",
        description="Search the photo album by keywords",
        botId=bot_id, botVersion="DRAFT", localeId=LOCALE,
        sampleUtterances=[{"utterance": u} for u in UTTERANCES],
        slotPriorities=[{"priority": i + 1, "slotId": s} for i, s in enumerate(slot_ids)],
    )

    lex.build_bot_locale(botId=bot_id, botVersion="DRAFT", localeId=LOCALE)
    wait(lex.describe_bot_locale, "botLocaleStatus", ("Built",),
         botId=bot_id, botVersion="DRAFT", localeId=LOCALE)

    version = lex.create_bot_version(
        botId=bot_id,
        botVersionLocaleSpecification={LOCALE: {"sourceBotVersion": "DRAFT"}},
    )["botVersion"]
    wait(lex.describe_bot_version, "botStatus", ("Available",), botId=bot_id, botVersion=version)

    alias_id = lex.create_bot_alias(
        botAliasName="prod", botId=bot_id, botVersion=version,
        botAliasLocaleSettings={LOCALE: {"enabled": True}},
    )["botAliasId"]
    wait(lex.describe_bot_alias, "botAliasStatus", ("Available",), botId=bot_id, botAliasId=alias_id)

    print(f"BOT_ID={bot_id}")
    print(f"BOT_ALIAS_ID={alias_id}")


if __name__ == "__main__":
    main()
