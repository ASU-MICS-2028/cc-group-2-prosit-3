# Deploying to AWS

The whole platform runs on one EC2 server with Docker Compose, the same way it runs on a laptop
(`make up`), inside the project's own **VPC** and behind **Amazon CloudFront**. Moving the database to
RDS and the broker to IoT Core comes later (see the end of this page); the VPC already has the private
subnets and firewall rules for them.

## What is running

| Item | Value |
|---|---|
| Region | Europe (Ireland), `eu-west-1` |
| Server | `smartcity-accra`, `m7i-flex.large` (2 vCPU, 8 GB, free-plan eligible), Ubuntu 24.04, 30 GB disk |
| Address | Elastic IP `108.128.217.160`, which stays the same when the server is stopped and started |
| Web app | **https://d1nuovat96cddz.cloudfront.net** (Amazon CloudFront in front of the server: HTTPS with Amazon's certificate, trusted everywhere and not blocked as dynamic DNS). Since the move into the VPC, the server only accepts web traffic from CloudFront, so this is the one address |
| Network | VPC `smartcity-accra-vpc` (10.20.0.0/16), server in public subnet A at 10.20.1.10. See [Network (VPC)](#network-vpc) |
| Firewall | `smartcity-accra-web-sg`: port 80 **from CloudFront only** (AWS-managed prefix list). SSH (22) is opened for one address only while `update-server.sh` runs. Database (5432) and MQTT (1883, 9001) are never open to the internet |
| Secrets | Database password and login secret are generated on the server at first boot (`docker-compose.override.yml`). They are never in git |

Demo logins use the password `demo1234` (see the README).

## Network (VPC)

Defined in [`infra/aws/vpc.yaml`](../infra/aws/vpc.yaml) (CloudFormation stack `smartcity-accra-vpc`), so the
whole network can be re-created, reviewed and changed as code.

```
                         Internet  ── users, CloudFront edge locations
                             │
                     Internet gateway
                             │
 VPC 10.20.0.0/16 (eu-west-1) ────────────────────────────────────────────────────────────
 │                                                                                       │
 │  Public subnet A 10.20.1.0/24 (AZ a)          Public subnet B 10.20.2.0/24 (AZ b)     │
 │   EC2 server 10.20.1.10 + Elastic IP           (spare: second server or load balancer)│
 │   web-sg: 80 from CloudFront only                                                     │
 │      │ 5432 (future)                                                                  │
 │  Private subnet A 10.20.11.0/24 (AZ a)        Private subnet B 10.20.12.0/24 (AZ b)    │
 │   db-sg: 5432 from web-sg only                 RDS subnet group spans A and B          │
 │   no route to the internet                                                            │
 │                                                                                       │
 │  S3 gateway endpoint (both route tables) · Flow Logs (rejected traffic → CloudWatch)  │
 ──────────────────────────────────────────────────────────────────────────────────────────
```

| Part | Setting | Why |
|---|---|---|
| VPC | 10.20.0.0/16, DNS hostnames on | Our own isolated network instead of the shared default VPC; room for 65,000 addresses |
| Subnets | 2 public + 2 private, in two Availability Zones | Public for what must be reached from the internet; private for the database tier. Two AZs is what RDS needs, and what a second server needs for high availability |
| Route tables | Public: 0.0.0.0/0 → internet gateway. Private: local only | The database tier cannot reach or be reached from the internet at all |
| NAT gateway | **None** | Costs about USD 32 a month; nothing in the private subnets needs the internet |
| S3 gateway endpoint | On both route tables | Free; archive exports and EMR input to S3 stay on the AWS network |
| Security group `web-sg` | Inbound 80 from `com.amazonaws.global.cloudfront.origin-facing` only | Nobody can bypass CloudFront to hit the server directly; SSH is opened per deploy by `update-server.sh` and closed again |
| Security group `db-sg` | Inbound 5432 from `web-sg` only | For Amazon RDS: only the application server may talk to the database |
| Network ACLs | Public: in 80, 443, 22, return traffic (1024-65535) and the VPC; out all. Private: VPC only | A second, stateless layer under the security groups (defence in depth) |
| Flow Logs | Rejected traffic to CloudWatch Logs, kept 14 days | Shows blocked connection attempts for security reviews |
| Instance metadata | IMDSv2 only | Blocks a common way of stealing instance credentials |

**Moving the server in.** An instance cannot change VPC, so [`infra/aws/move-to-vpc.sh`](../infra/aws/move-to-vpc.sh)
deploys the stack, takes an image (AMI) of the running server, starts a copy from it in public subnet A,
moves the Elastic IP across and waits until the app answers through CloudFront. The address, the EC2
DNS name and the CloudFront link do not change. The old server is stopped, not deleted, so
`move-to-vpc.sh --rollback` can bring it back; `--cleanup` deletes it, its image and its old firewall.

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
| `vpc.yaml` | The network as code: VPC, subnets, routes, security groups, network ACLs, S3 endpoint, Flow Logs |
| `move-to-vpc.sh [--rollback\|--cleanup]` | Creates the VPC stack and moves the running server into it (see [Network (VPC)](#network-vpc)) |
| `update-server.sh --storm` | Replays the storm day. The simulator runs 12 hours at 60x, so it lasts 12 minutes. Run this just before a demo |

`update-server.sh` opens SSH for CloudShell's own address only while it runs, then closes it again.

To log in yourself, first allow your address in `smartcity-accra-web-sg` for port 22, then
`ssh -i smartcity-accra-key.pem ubuntu@108.128.217.160`, and remove the rule afterwards. The app is in `~/app`, and the first-boot log is `/var/log/smartcity-setup.log`.

## Cost

The account is on the AWS free plan, which only allows free-tier instance types (that is why it is
`m7i-flex.large`, not `t3.medium`). The server, its disk and the public IPv4 address use free-plan
credits while they exist. **Stop the server in the EC2 console when you are not using it.** The
Elastic IP keeps the same address. The VPC, subnets, route tables, security groups, network ACLs and the S3
gateway endpoint cost nothing; Flow Logs cost a few cents a month at this traffic. To remove everything,
terminate the instance, release the Elastic IP, delete the key pair and delete the `smartcity-accra-vpc` stack.

## Known limits of this first step

- The web app is served by Caddy on the same server. Next: S3 + CloudFront with a real domain.
- The database is a container on the same server. Next: Amazon RDS for PostgreSQL (set `DATABASE_URL`).
- The broker is Mosquitto on the same server. Next: AWS IoT Core (set `MQTT_HOST`, `MQTT_PORT=8883`
  and `MQTT_TLS_*`; the simulator takes `--tls-ca/--tls-cert/--tls-key`). The browser live view connects
  straight to the broker over WebSockets, and IoT Core only accepts signed browser connections, so keep
  Mosquitto for the live view or add Cognito-signed connections.
- Logins use the seeded demo accounts. Cognito is designed but not built.
