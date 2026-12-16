#!/bin/bash
# Launch the SmartCity Accra demo server on EC2. Run it in AWS CloudShell from this folder:
#   bash launch-ec2.sh <your-public-ip>      (find it at https://checkip.amazonaws.com)
# It creates: a key pair (smartcity-accra-key.pem, saved here), a security group, an Elastic IP
# and an m7i-flex.large Ubuntu 24.04 server (free-plan eligible) that installs and starts the app.
set -e
MYIP=${1:?usage: bash launch-ec2.sh <your-public-ip>}
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-eu-west-1}
TYPE=${INSTANCE_TYPE:-m7i-flex.large}
NAME=smartcity-accra

aws ec2 create-key-pair --key-name $NAME-key --query KeyMaterial --output text > $NAME-key.pem
chmod 400 $NAME-key.pem
VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SG=$(aws ec2 create-security-group --group-name $NAME-sg --description "SmartCity Accra demo" --vpc-id "$VPC" --query GroupId --output text)
# SSH only from your own address; the web app (5173) and live view broker (9001) are public.
# The database (5432) and MQTT (1883) stay closed.
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 22 --cidr "$MYIP/32" >/dev/null
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 5173 --cidr 0.0.0.0/0 >/dev/null
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 9001 --cidr 0.0.0.0/0 >/dev/null
read ALLOC EIP < <(aws ec2 allocate-address --domain vpc --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=$NAME}]" --query '[AllocationId,PublicIp]' --output text)
# AWS's free public DNS name for that address
if [ "$AWS_DEFAULT_REGION" = us-east-1 ]; then HOST="ec2-${EIP//./-}.compute-1.amazonaws.com"
else HOST="ec2-${EIP//./-}.$AWS_DEFAULT_REGION.compute.amazonaws.com"; fi
AMI=$(aws ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id --query Parameter.Value --output text)
sed "s/__EIP__/$EIP/g; s/__HOST__/$HOST/g" ec2-user-data.sh > /tmp/$NAME-user-data.sh
IID=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$TYPE" --key-name $NAME-key --security-group-ids "$SG" \
  --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=30,VolumeType=gp3}' --user-data file:///tmp/$NAME-user-data.sh \
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME}]" --query 'Instances[0].InstanceId' --output text)
aws ec2 wait instance-running --instance-ids "$IID"
aws ec2 associate-address --instance-id "$IID" --allocation-id "$ALLOC" >/dev/null
echo "IID=$IID EIP=$EIP HOST=$HOST SG=$SG ALLOC=$ALLOC" > smartcity-ids.txt
echo "Server $IID is starting. In about 10 minutes the app is at http://$HOST:5173"
