# Deploying to AWS (demo server)

The whole platform runs on one EC2 server with Docker Compose, the same way it runs on a laptop
(`make up`). This is the first step of the AWS design. Moving the database to RDS and the broker to
IoT Core comes later (see the end of this page).

## What is running

| Item | Value |
|---|---|
| Region | Europe (Ireland), `eu-west-1` |
| Server | `smartcity-accra`, `m7i-flex.large` (2 vCPU, 8 GB, free-plan eligible), Ubuntu 24.04, 30 GB disk |
| Address | Elastic IP `108.128.217.160`, which stays the same when the server is stopped and started |
| Web app | http://ec2-108-128-217-160.eu-west-1.compute.amazonaws.com:5173 (AWS's free DNS name for that IP) |
| Firewall | `smartcity-accra-sg`: 5173 (web app) and 9001 (live view broker) open to everyone. SSH (22) only from one address. 5432 (database) and 1883 (MQTT) closed |
| Secrets | Database password and login secret are generated on the server at first boot (`docker-compose.override.yml`). They are never in git |

Demo logins use the password `demo1234` (see the README).

## Scripts (`infra/aws/`)

Run these in **AWS CloudShell** (the terminal button at the top of the AWS Console). Upload the
`infra/aws` files with CloudShell's *Actions → Upload file*.

| Script | What it does |
|---|---|
| `launch-ec2.sh <your-ip>` | Creates the key pair, firewall, Elastic IP and server. The server then installs Docker, clones this repo and runs `docker compose up` by itself (`ec2-user-data.sh`, about 10 minutes) |
| `update-server.sh [branch]` | Pulls a branch (default `main`) on the server and restarts what changed |
| `update-server.sh --storm` | Replays the storm day. The simulator runs 12 hours at 60x, so it lasts 12 minutes. Run this just before a demo |

`update-server.sh` opens SSH for CloudShell's own address only while it runs, then closes it again.

To log in yourself: `ssh -i smartcity-accra-key.pem ubuntu@108.128.217.160` from the address allowed
in the firewall. The app is in `~/app`, and the first-boot log is `/var/log/smartcity-setup.log`.

## Cost

The account is on the AWS free plan, which only allows free-tier instance types (that is why it is
`m7i-flex.large`, not `t3.medium`). The server, its disk and the public IPv4 address use free-plan
credits while they exist. **Stop the server in the EC2 console when you are not using it.** The
Elastic IP keeps the same address. To remove everything, terminate the instance, then release the
Elastic IP and delete the security group and key pair.

## Known limits of this first step

- It runs Vite's development server on port 5173 over plain HTTP, which is fine for a class demo
  but not for production. Next: build the web app (`npm run build`) and serve it from S3 + CloudFront
  over HTTPS.
- The database is a container on the same server. Next: Amazon RDS for PostgreSQL (set `DATABASE_URL`).
- The broker is Mosquitto on the same server. Next: AWS IoT Core (set `MQTT_HOST`, `MQTT_PORT=8883`
  and `MQTT_TLS_*`; the simulator takes `--tls-ca/--tls-cert/--tls-key`). The browser live view connects
  straight to the broker over WebSockets, and IoT Core only accepts signed browser connections, so keep
  Mosquitto for the live view or add Cognito-signed connections.
- Logins use the seeded demo accounts. Cognito is designed but not built.
