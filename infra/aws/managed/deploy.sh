#!/bin/bash
# Move the demo onto managed AWS services. Run in AWS CloudShell (eu-west-1), in a folder with
# smartcity-accra-key.pem and smartcity-ids.txt (from launch-ec2.sh) and this repo cloned as ./app-src.
# Each step is safe to repeat. Full guide: docs/aws-managed.md
#
#   bash deploy.sh stack you@example.com   1. create/update the CloudFormation stack (RDS, IoT, S3+CloudFront, Cognito, alarms)
#   bash deploy.sh iot                     2. device certificates for the gateways, simulator control and bridge
#   bash deploy.sh role                    3. give the server its IAM role (SMS by SNS, uptime metric, DB password)
#   bash deploy.sh copy-db                 4. copy the server's database into RDS (once, before switching)
#   bash deploy.sh switch                  5. write the server's .env, upload certificates, restart in managed mode
#   bash deploy.sh web                     6. build the web app and publish it to S3 + CloudFront
#   bash deploy.sh back                    undo 5: run on the server's own database and broker again
set -euo pipefail
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-eu-west-1}
STAGE=${STAGE:-demo}
STACK=sca-$STAGE
HERE=$(cd "$(dirname "$0")" && pwd)
source <(tr ' ' '\n' < smartcity-ids.txt)   # IID EIP HOST SG ALLOC
out() { aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }

ssh_open() {
  MY=$(curl -s https://checkip.amazonaws.com)
  aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 22 --cidr "$MY/32" >/dev/null 2>&1 || true
  trap 'aws ec2 revoke-security-group-ingress --group-id "$SG" --protocol tcp --port 22 --cidr "$MY/32" >/dev/null && echo "SSH closed again"' EXIT
}
on_server() { ssh -i smartcity-accra-key.pem -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 ubuntu@"$EIP" "$@"; }
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.override.yml -f infra/aws/docker-compose.web.yml"

case "${1:-}" in
stack)
  EMAIL=${2:?usage: deploy.sh stack you@example.com}
  VPC=$(aws ec2 describe-instances --instance-ids "$IID" --query 'Reservations[0].Instances[0].VpcId' --output text)
  SUBNETS=$(aws ec2 describe-subnets --filters "Name=vpc-id,Values=$VPC" "Name=default-for-az,Values=true" \
            --query 'Subnets[].SubnetId' --output text | tr '\t' ',')
  aws cloudformation deploy --stack-name "$STACK" --template-file "$HERE/stack.yaml" \
    --capabilities CAPABILITY_NAMED_IAM --no-fail-on-empty-changeset \
    --parameter-overrides Stage="$STAGE" VpcId="$VPC" SubnetIds="$SUBNETS" ServerSecurityGroupId="$SG" \
      ServerInstanceId="$IID" ServerOriginDomain="$HOST" AlarmEmail="$EMAIL"
  aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].Outputs' --output table
  echo "Confirm the alarm subscription email sent to $EMAIL."
  ;;
iot)
  python3 "$HERE/provision_iot.py" --stage "$STAGE" --out certs
  [ -f certs/AmazonRootCA1.pem ] || curl -s -o certs/AmazonRootCA1.pem https://www.amazontrust.com/repository/AmazonRootCA1.pem
  ;;
role)
  PROFILE=$(out ServerInstanceProfileName)
  CUR=$(aws ec2 describe-iam-instance-profile-associations --filters "Name=instance-id,Values=$IID" \
        --query 'IamInstanceProfileAssociations[0].AssociationId' --output text)
  if [ "$CUR" = None ]; then
    aws ec2 associate-iam-instance-profile --instance-id "$IID" --iam-instance-profile Name="$PROFILE"
  else
    aws ec2 replace-iam-instance-profile-association --association-id "$CUR" --iam-instance-profile Name="$PROFILE"
  fi
  ;;
copy-db)
  RDS=$(aws secretsmanager get-secret-value --secret-id "$(out DatabaseSecretArn)" --query SecretString --output text |
        python3 -c "import json,sys,urllib.parse as u; s=json.load(sys.stdin); print(f\"postgresql://{s['username']}:{u.quote(s['password'],safe='')}@$(out DatabaseEndpoint):5432/sca?sslmode=require\")")
  ssh_open
  # pg_dump from the database container straight into RDS; nothing is written to disk
  on_server "cd ~/app && $COMPOSE stop ingest ml-worker api && \
    $COMPOSE exec -T db pg_dump -U sca --no-owner --no-privileges sca | docker run --rm -i postgres:16-alpine psql -q -v ON_ERROR_STOP=1 '$RDS' && \
    $COMPOSE start ingest ml-worker api"
  echo "Copied. Next: bash deploy.sh switch"
  ;;
switch)
  [ -f certs/sca-bridge.cert.pem ] || { echo "run: bash deploy.sh iot"; exit 1; }
  RDS=$(aws secretsmanager get-secret-value --secret-id "$(out DatabaseSecretArn)" --query SecretString --output text |
        python3 -c "import json,sys,urllib.parse as u; s=json.load(sys.stdin); print(f\"postgresql://{s['username']}:{u.quote(s['password'],safe='')}@$(out DatabaseEndpoint):5432/sca?sslmode=require\")")
  IOT=$(aws iot describe-endpoint --endpoint-type iot:Data-ATS --query endpointAddress --output text)
  ssh_open
  tar czf - certs | on_server "cd ~/app && rm -rf certs && tar xzf - && chmod 700 certs && chmod 644 certs/*.cert.pem certs/AmazonRootCA1.pem"
  # .env is git-ignored; replace only our keys, keep the rest (SITE_HOST, SMS settings ...)
  on_server "cd ~/app && touch .env && grep -vE '^(RDS_DATABASE_URL|IOT_ENDPOINT|COGNITO_USER_POOL_ID|COGNITO_CLIENT_ID|WEB_URL|AWS_REGION)=' .env > .env.new || true; \
    printf '%s\n' 'RDS_DATABASE_URL=$RDS' 'IOT_ENDPOINT=$IOT' 'COGNITO_USER_POOL_ID=$(out UserPoolId)' \
      'COGNITO_CLIENT_ID=$(out UserPoolClientId)' 'WEB_URL=$(out WebUrl)' 'AWS_REGION=$AWS_DEFAULT_REGION' >> .env.new && \
    mv .env.new .env && chmod 600 .env && \
    sed 's/\${IOT_ENDPOINT}/$IOT/' infra/aws/managed/mosquitto-managed.conf.template > infra/aws/managed/mosquitto-managed.conf && \
    $COMPOSE -f infra/aws/managed/docker-compose.managed.yml up -d --build --remove-orphans && \
    $COMPOSE stop db; docker compose ps --format '{{.Service}}: {{.State}}'"
  echo "Managed mode on. Check: $(out WebUrl)"
  ;;
web)
  BUCKET=$(out WebBucketName)
  (cd app-src/frontend && npm ci --no-audit --no-fund && npx vite build)
  aws s3 sync app-src/frontend/dist "s3://$BUCKET" --delete --exclude index.html \
    --cache-control "public, max-age=31536000, immutable"
  aws s3 cp app-src/frontend/dist/index.html "s3://$BUCKET/index.html" --cache-control no-cache
  aws cloudfront create-invalidation --distribution-id "$(out WebDistributionId)" --paths /index.html >/dev/null
  echo "Published: $(out WebUrl)"
  ;;
back)
  ssh_open
  on_server "cd ~/app && $COMPOSE -f infra/aws/managed/docker-compose.managed.yml down && $COMPOSE up -d --build && docker compose ps --format '{{.Service}}: {{.State}}'"
  echo "Back on the server's own database and broker (RDS data is kept)."
  ;;
*)
  sed -n 2,13p "$0"; exit 1 ;;
esac
