# AI Photo Album: Cloud Computing & Big Data Systems, Assignment 3

A photo album web app you can search in natural language ("show me cats and dogs"), by typing or **by voice**.

## Architecture
```
Frontend (S3 B1) ──API Gateway (API key)──┬── GET /search?q= ──► LF2 search-photos ──► Lex (SearchIntent) ──► OpenSearch "photos"
                                          └── PUT /photos/{object} ──► S3 proxy ──► Photos bucket (B2)
                                                                                        │ PUT event
                                                                                        ▼
                                                     OpenSearch "photos" ◄── LF1 index-photos ──► Rekognition detectLabels
```

| Component | Resource |
|---|---|
| B1 frontend bucket (static website) | `photo-album-b1-frontend-<account>` |
| B2 photos bucket | `photo-album-b2-photos-<account>` |
| LF1 | `index-photos`: Rekognition labels + `x-amz-meta-customLabels` → OpenSearch |
| LF2 | `search-photos`: Lex disambiguation → OpenSearch query |
| Lex V2 bot | `PhotoSearchBot`, intent `SearchIntent`, slots `KeywordOne` / `KeywordTwo` |
| OpenSearch | domain `photos`, index `photos` (`labels` uses the english analyzer, so "dogs" matches "Dog") |
| API Gateway | `AI Photo Search`, stage `v1`, API key required on both methods |
| CodePipeline | P1 `photo-album-lambdas-pipeline`, P2 `photo-album-frontend-pipeline` |
| CloudFormation | T1 `other-scripts/cloudformation-template.yaml` |

## Repository layout
- `front-end/`: HTML/CSS/JS app, API Gateway generated JavaScript SDK (`apiGateway-js-sdk/`), `buildspec.yml` for P2
- `lambda-functions/`: `index-photos/` (LF1), `search-photos/` (LF2), `build.sh`, `requirements.txt`, `buildspec.yml` for P1
- `other-scripts/`: infrastructure scripts, API Swagger (with API Gateway integrations), Lex bot setup, CodePipeline setup, CloudFormation template T1

## Search behaviour
- Independent: `dogs`, `show me dogs`
- Groups: `show me cats and dogs`, `show me photos with trees and birds in them` (returns photos matching **any** keyword)
- Custom labels: upload with labels `Sam, Sally`, then search `Sam`
- Queries that are not searches (e.g. `hello`, which Lex routes to FallbackIntent) return `{"results": []}`

## Extra credit: voice search
The 🎤 button uses the browser's speech recognition (Web Speech API, Chrome/Edge/Safari). The transcript appears in the
search box and goes through the same `GET /search` → Lex → OpenSearch path.

## Deploying from scratch
```bash
bash other-scripts/create_opensearch.sh            # ~15 min
python other-scripts/setup_lex_bot.py              # prints BOT_ID / BOT_ALIAS_ID
LEX_BOT_ID=... LEX_BOT_ALIAS_ID=... bash other-scripts/deploy_infra.sh
bash other-scripts/deploy_api.sh                   # API + key + SDK + front-end/config.js
bash other-scripts/setup_pipelines.sh              # P1 + P2 (GitHub via AWS CodeConnections)

# T1: spin up a copy of the stack
aws cloudformation deploy --stack-name photoalbum-copy --capabilities CAPABILITY_IAM \
  --template-file other-scripts/cloudformation-template.yaml \
  --parameter-overrides OpenSearchEndpoint=<host> LexBotId=<id> LexBotAliasId=<alias> \
  SourceFrontendBucket=photo-album-b1-frontend-<account>
```
`front-end/config.js` (API URL + API key) is not committed; `deploy_api.sh` and the P2 pipeline generate it.
