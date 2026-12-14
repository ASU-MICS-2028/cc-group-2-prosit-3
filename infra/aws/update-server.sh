#!/bin/bash
# Update the running demo server to the latest code, or restart the storm demo.
# Run in AWS CloudShell next to smartcity-accra-key.pem and smartcity-ids.txt:
#   bash update-server.sh [branch]     pull that branch (default: main) and restart the web app
#   bash update-server.sh --storm      replay the storm day (simulator, 12 h at 60x = 12 minutes)
# CloudShell's address is let through the firewall for SSH only while this runs.
set -e
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-eu-west-1}
source <(tr ' ' '\n' < smartcity-ids.txt)
MY=$(curl -s https://checkip.amazonaws.com)
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 22 --cidr "$MY/32" >/dev/null
trap 'aws ec2 revoke-security-group-ingress --group-id "$SG" --protocol tcp --port 22 --cidr "$MY/32" >/dev/null && echo "SSH closed again"' EXIT
if [ "$1" = --storm ]; then
  CMD='cd ~/app && docker compose -f docker-compose.yml -f docker-compose.override.yml -f infra/aws/docker-compose.web.yml up -d --force-recreate simulator'
else
  BR=${1:-main}
  CMD="cd ~/app && git fetch -q origin $BR && git checkout -q -B $BR origin/$BR && git log --oneline -1 && docker compose up -d --build && docker compose -f docker-compose.yml -f docker-compose.override.yml -f infra/aws/docker-compose.web.yml up -d --build web simulator"
fi
ssh -i smartcity-accra-key.pem -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 ubuntu@"$EIP" "$CMD; docker compose ps --format '{{.Service}}: {{.State}}'"
