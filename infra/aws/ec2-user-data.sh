#!/bin/bash
# SmartCity Accra: first-boot setup for the AWS demo server (runs once, as root).
# launch-ec2.sh fills in __EIP__ and __HOST__ before passing this file to EC2.
# Log: /var/log/smartcity-setup.log on the server.
exec > /var/log/smartcity-setup.log 2>&1
set -ex
EIP=__EIP__
HOST=__HOST__
apt-get update -y
apt-get install -y git make openssl
curl -fsSL https://get.docker.com | sh
usermod -aG docker ubuntu
cd /home/ubuntu
git clone https://github.com/ASU-MICS-2028/cc-group-2-prosit-3.git app
cd app
# Fresh secrets for this server. They stay on the server, never in git.
PW=$(openssl rand -hex 16)
JWT=$(openssl rand -hex 32)
DB="postgresql://sca:$PW@db:5432/sca"
cat > docker-compose.override.yml <<YML
services:
  db:
    environment: {POSTGRES_PASSWORD: "$PW"}
  init:
    environment: {DATABASE_URL: "$DB"}
  ingest:
    environment: {DATABASE_URL: "$DB"}
  api:
    environment:
      DATABASE_URL: "$DB"
      JWT_SECRET: "$JWT"
      SCA_PUBLIC_URL: "http://$HOST:5173"
      CORS_ORIGINS: "http://$EIP:5173,http://$HOST:5173"
  ml-worker:
    environment: {DATABASE_URL: "$DB"}
  frontend:
    environment:
      VITE_MQTT_WS: "ws://$HOST:9001"
      ALLOWED_HOSTS: "$HOST"
YML
chown -R ubuntu:ubuntu /home/ubuntu/app
docker compose up -d --build
echo "SETUP DONE: http://$HOST:5173"
