#!/bin/bash
# Move the demo server from the default VPC into the project VPC (vpc.yaml).
# Run in AWS CloudShell next to smartcity-ids.txt and vpc.yaml (the same folder as update-server.sh):
#
#   bash move-to-vpc.sh              create the VPC stack, copy the server into it, move the Elastic IP
#   bash move-to-vpc.sh --rollback   put the Elastic IP back on the old server and start it again
#   bash move-to-vpc.sh --cleanup    once the new server is checked: delete the old server, its image and firewall
#
# The Elastic IP moves with the server, so the address, its EC2 DNS name and the CloudFront link stay the same.
# The old server is only stopped, not deleted, until you run --cleanup. Expect about 10 minutes of downtime.
set -euo pipefail
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-eu-west-1}
NAME=smartcity-accra
STACK=$NAME-vpc
CF=${CF:-d1nuovat96cddz.cloudfront.net}
IDS=smartcity-ids.txt   # written by launch-ec2.sh, read by update-server.sh
# shellcheck disable=SC1090
source <(tr ' ' '\n' < "$IDS")
# fields that older ID files do not have
HOST=${HOST:-ec2-${EIP//./-}.$AWS_DEFAULT_REGION.compute.amazonaws.com} VPC=${VPC:-} OLD_IID=${OLD_IID:-} OLD_SG=${OLD_SG:-} AMI=${AMI:-}

q() { aws ec2 describe-instances --instance-ids "$1" --query "Reservations[0].Instances[0].$2" --output text; }
out() { aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
save() { echo "IID=$IID EIP=$EIP HOST=$HOST SG=$SG ALLOC=$ALLOC VPC=${VPC:-} OLD_IID=${OLD_IID:-} OLD_SG=${OLD_SG:-} AMI=${AMI:-}" > "$IDS"; }
wait_app() {
  for i in $(seq 1 60); do
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "https://$CF/api/v1/zones/makola/status" || true)
    if [ "$code" = 200 ]; then echo "App answers through CloudFront (try $i)"; return 0; fi
    sleep 10
  done
  echo "The app did not answer within 10 minutes. Check it, or run: bash move-to-vpc.sh --rollback"; return 1
}

if [ "${1:-}" = --rollback ]; then
  [ -n "${OLD_IID:-}" ] || { echo "Nothing to roll back"; exit 1; }
  aws ec2 start-instances --instance-ids "$OLD_IID" >/dev/null
  aws ec2 wait instance-running --instance-ids "$OLD_IID"
  aws ec2 associate-address --allocation-id "$ALLOC" --instance-id "$OLD_IID" --allow-reassociation >/dev/null
  aws ec2 stop-instances --instance-ids "$IID" >/dev/null
  IID=$OLD_IID SG=$OLD_SG OLD_IID='' OLD_SG=''; save
  wait_app; echo "Rolled back to the old server."; exit 0
fi

if [ "${1:-}" = --cleanup ]; then
  [ -n "${OLD_IID:-}" ] || { echo "Nothing to clean up"; exit 0; }
  aws ec2 terminate-instances --instance-ids "$OLD_IID" >/dev/null
  aws ec2 wait instance-terminated --instance-ids "$OLD_IID"
  if [ -n "${AMI:-}" ]; then
    SNAPS=$(aws ec2 describe-images --image-ids "$AMI" --query 'Images[0].BlockDeviceMappings[].Ebs.SnapshotId' --output text)
    aws ec2 deregister-image --image-id "$AMI"
    for s in $SNAPS; do aws ec2 delete-snapshot --snapshot-id "$s"; done
  fi
  aws ec2 delete-security-group --group-id "$OLD_SG" || echo "Old firewall $OLD_SG still in use; delete it later"
  OLD_IID='' OLD_SG='' AMI=''; save
  echo "Old server, image and firewall removed."; exit 0
fi

echo "1/5 Creating or updating the VPC (CloudFormation stack $STACK)"
PL=$(aws ec2 describe-managed-prefix-lists --filters Name=prefix-list-name,Values=com.amazonaws.global.cloudfront.origin-facing \
  --query 'PrefixLists[0].PrefixListId' --output text)
aws cloudformation deploy --template-file vpc.yaml --stack-name "$STACK" --capabilities CAPABILITY_IAM \
  --parameter-overrides "CloudFrontPrefixList=$PL" --tags Project=$NAME --no-fail-on-empty-changeset
VPC=$(out VpcId); SUBNET=$(out PublicSubnetA); WEBSG=$(out WebSecurityGroup)
if [ "$(q "$IID" VpcId)" = "$VPC" ]; then echo "The server is already in $VPC"; SG=$WEBSG; save; exit 0; fi

echo "2/5 Taking an image of the server (it restarts once so the database is consistent)"
TYPE=$(q "$IID" InstanceType); KEY=$(q "$IID" KeyName)
AMI=$(aws ec2 create-image --instance-id "$IID" --name "$NAME-$(date -u +%Y%m%d-%H%M)" \
  --description "SmartCity Accra server before moving to $VPC" --query ImageId --output text)
until [ "$(aws ec2 describe-images --image-ids "$AMI" --query 'Images[0].State' --output text)" = available ]; do sleep 20; done

echo "3/5 Starting the copy in the VPC (public subnet A, web firewall, IMDSv2 only)"
NEW=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$TYPE" --key-name "$KEY" \
  --subnet-id "$SUBNET" --private-ip-address 10.20.1.10 --security-group-ids "$WEBSG" \
  --metadata-options HttpTokens=required,HttpEndpoint=enabled \
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME},{Key=Project,Value=$NAME}]" \
  --query 'Instances[0].InstanceId' --output text)
aws ec2 wait instance-running --instance-ids "$NEW"

echo "4/5 Moving the Elastic IP $EIP to the new server"
aws ec2 associate-address --allocation-id "$ALLOC" --instance-id "$NEW" --allow-reassociation >/dev/null
OLD_IID=$IID OLD_SG=$SG IID=$NEW SG=$WEBSG; save

echo "5/5 Waiting for the app"
wait_app
aws ec2 stop-instances --instance-ids "$OLD_IID" >/dev/null
echo "Done. Server $IID in $VPC. The old server $OLD_IID is stopped (not deleted)."
echo "After checking the site, run: bash move-to-vpc.sh --cleanup"
