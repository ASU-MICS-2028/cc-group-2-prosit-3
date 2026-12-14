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
| Web app | **https://d1nuovat96cddz.cloudfront.net** (Amazon CloudFront in front of the server: HTTPS with Amazon's certificate, trusted everywhere and not blocked as dynamic DNS). Also http://ec2-108-128-217-160.eu-west-1.compute.amazonaws.com, https://108-128-217-160.sslip.io (blocked by some firewalls) and the old :5173 link |
| Firewall | `smartcity-accra-sg`: 80 and 443 (web), plus 5173 and 9001 for the old link, open to everyone. SSH (22) only from one address. 5432 (database) and 1883 (MQTT) closed |
| Secrets | Database password and login secret are generated on the server at first boot (`docker-compose.override.yml`). They are never in git |

Demo logins use the password `demo1234` (see the README).

## CloudFront (the address to share)
Browsers now try HTTPS first, and Let's Encrypt will not issue certificates for EC2 DNS names, so the
plain EC2 address shows security errors on many laptops and phones. CloudFront distribution
`E1KFBPIG7N1FG4` (`d1nuovat96cddz.cloudfront.net`) serves the site over HTTPS with Amazon's certificate
and forwards to the server's port 80: `/assets/*` is cached, everything else (API, WebSocket) is not
cached and keeps every header except Host, so Caddy sees the EC2 host name. Covered by the free tier.

## Public entry point (HTTPS)
`infra/aws/docker-compose.web.yml` adds a `web` service: Vite builds the app once (`frontend/Dockerfile`) and
Caddy serves it on ports 80 and 443, forwarding `/api` to the API and `/mqtt` (WebSocket) to the broker.
`sslip.io` turns the Elastic IP into a hostname (`108-128-217-160.sslip.io`), so Caddy can get a free
Let's Encrypt certificate (Let's Encrypt does not issue certificates for EC2 DNS names). Many school, office
and mobile networks block unusual ports such as 5173, so the standard ports matter.

```bash
# on the server, in ~/app (.env is not committed)
printf 'SITE_HOST=108-128-217-160.sslip.io\nEC2_HOST=ec2-108-128-217-160.eu-west-1.compute.amazonaws.com\n' > .env
docker compose -f docker-compose.yml -f docker-compose.override.yml -f infra/aws/docker-compose.web.yml up -d --build web
```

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

The next step, managed services (RDS, IoT Core, S3 + CloudFront, Cognito, alarms), is ready to run:
see [aws-managed.md](aws-managed.md).

- The web app is served by Caddy on the same server. Next: S3 + CloudFront with a real domain.
- The database is a container on the same server. Next: Amazon RDS for PostgreSQL (set `DATABASE_URL`).
- The broker is Mosquitto on the same server. Next: AWS IoT Core (set `MQTT_HOST`, `MQTT_PORT=8883`
  and `MQTT_TLS_*`; the simulator takes `--tls-ca/--tls-cert/--tls-key`). The browser live view connects
  straight to the broker over WebSockets, and IoT Core only accepts signed browser connections, so keep
  Mosquitto for the live view or add Cognito-signed connections.
- Logins use the seeded demo accounts. Cognito is designed but not built.
