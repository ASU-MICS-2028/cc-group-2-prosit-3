#!/usr/bin/env bash
# Build one zip for every backend Lambda: Python 3.12 on arm64 (Graviton, the cheaper option).
#
#   scripts/build_lambda.sh        ->  dist/lambda.zip
#
# Handlers inside the zip:
#   sca_ingest.handler.iot_rule_handler   IoT Core rule -> Lambda
#   sca_ingest.handler.kinesis_handler    IoT Core -> Kinesis -> Lambda
#   sca_api.app.handler                   API Gateway HTTP API
#   sca_jobs.handler.tick_handler         EventBridge schedule, every 5 minutes
#   sca_jobs.handler.predictions_handler  model outputs from the ML jobs
# boto3 is not bundled: the Lambda runtime provides it. Wheels target glibc 2.28;
# the python3.12 runtime (Amazon Linux 2023) has 2.34.
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf dist/lambda dist/lambda.zip
mkdir -p dist/lambda

uv export --frozen --no-dev --no-emit-project --no-hashes --quiet -o dist/requirements.txt
uv pip install --quiet --target dist/lambda -r dist/requirements.txt \
  --python-platform aarch64-manylinux_2_28 --python-version 3.12 --only-binary :all:
cp -R sca_core sca_ingest sca_api sca_jobs dist/lambda/
find dist/lambda -name __pycache__ -type d -prune -exec rm -rf {} +

(cd dist/lambda && zip -qr ../lambda.zip .)
echo "dist/lambda.zip: $(du -h dist/lambda.zip | cut -f1)"
