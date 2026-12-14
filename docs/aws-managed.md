# Moving to managed AWS services

The demo runs everything on one EC2 server ([deploy-aws.md](deploy-aws.md)). This step moves the
parts that should not live on one server onto AWS managed services. The code and template are in
`infra/aws/managed/`. Nothing here has been run yet: one person with AWS access runs the steps below
in **AWS CloudShell**, about 40 minutes in total (RDS takes about 10 minutes to create).

## What changes

| Part | Before (one server) | After (managed) |
|---|---|---|
| Database | PostgreSQL container | **Amazon RDS for PostgreSQL 16** (`db.t4g.micro`, encrypted, daily backup, reachable only from the server; password in Secrets Manager) |
| Device messages | Mosquitto on the server | **AWS IoT Core**: each gateway has its own X.509 certificate and may publish only to its own zone's topics |
| Ingest + live view | read Mosquitto | unchanged: Mosquitto on the server **bridges** IoT Core in (`mosquitto-managed.conf.template`) |
| Web app | Caddy on the server | **S3 + CloudFront** (`/api` and `/mqtt` still go to the server through CloudFront) |
| Staff logins | local passwords | **Amazon Cognito** user pool with groups `ama`, `nadmo`, `collector`, `admin`; the API accepts Cognito ID tokens and matches them to staff accounts by verified email |
| SMS | Arkesel or simulated | adds **Amazon SNS** to test numbers ([sms-testing.md](sms-testing.md)) |
| Alarms | none | **CloudWatch alarms by email**: server down, server CPU, database CPU, database storage, sensor uptime below 99.5% |

Why the bridge: the browser live view subscribes over WebSockets, and IoT Core only accepts signed
browser connections. Bridging keeps the live view and the ingest service exactly as they are, while
the devices really talk to IoT Core with certificates.

## Before you start

- CloudShell in **eu-west-1**, with `smartcity-accra-key.pem` and `smartcity-ids.txt` uploaded
  (the same files `update-server.sh` uses).
- `git clone https://github.com/ASU-MICS-2028/cc-group-2-prosit-3 app-src`, then
  `cp app-src/infra/aws/managed/deploy.sh .`
- Cost: RDS `db.t4g.micro` and 20 GB are in the free tier for 12 months on older accounts; on the
  free plan they use credits. CloudFront, S3, IoT Core, Cognito and the alarms cost cents at this size.
  **Stop the RDS instance when not demoing** (it restarts itself after 7 days).

## Steps

```bash
bash deploy.sh stack you@ashesi.edu.gh   # 1. stack (about 15 min). Confirm the alarm email.
bash deploy.sh iot                       # 2. certificates into ./certs (never commit these)
bash deploy.sh role                      # 3. IAM role on the server
bash deploy.sh copy-db                   # 4. copy today's data into RDS (stops ingest briefly)
bash deploy.sh switch                    # 5. server uses RDS + IoT Core
bash deploy.sh web                       # 6. web app to S3 + CloudFront; prints the new address
```

Then on the server (once, optional): add a cron line so the uptime alarm has data:

```bash
*/15 * * * * cd ~/app && docker compose exec -T api sca-backend uptime --hours 1 --cloudwatch
```

### Check it worked

1. Open the `WebUrl` printed by step 6. Log in (demo accounts still work).
2. `bash ../update-server.sh --storm` and watch the live page: readings now arrive through IoT Core.
   In the AWS console, **IoT Core → MQTT test client**, subscribe to `sca/v1/#` to see them.
3. **RDS → Databases → sca-demo-db → Monitoring**: connections from the server.
4. **CloudWatch → Alarms**: five alarms, all OK.

### Staff logins with Cognito

Invite a staff member in **Cognito → User pools → sca-demo-staff → Create user** with the same email as
their account in the dashboard (Admin → Users), and add them to the matching group. Their Cognito ID
token is accepted by the API (`Authorization: Bearer <ID token>`); role and zone still come from the
dashboard's account, so suspending someone there takes effect at once.

Not done yet: the dashboard's login screen still uses the local password login. Switching it to the
Cognito hosted sign-in (or `amazon-cognito-identity-js`) is the remaining step.

### Undo

`bash deploy.sh back` returns the server to its own database and broker; RDS keeps its data.
To remove everything: `aws cloudformation delete-stack --stack-name sca-demo` (RDS leaves a final
snapshot; delete it in the RDS console if not needed), then delete the IoT things and certificates.

## Security notes

- Device private keys are created in CloudShell and copied only to the server (`~/app/certs`, mode 700).
  AWS keeps only the public certificates. `certs/` is in `.gitignore`.
- The database password is generated and kept by Secrets Manager; it is written only to the server's
  `.env` (mode 600, git-ignored).
- The database accepts connections only from the server's security group, with TLS.
- Each gateway's IoT policy uses its `zone` attribute: a stolen Makola certificate cannot publish East
  Legon readings.

Adapted from Alice's `backend/initial` branch (`backend/template.yaml`, `DEPLOY.md`,
`provision_gateways.py`): the IoT gateway policy, Cognito groups and alarms come from there.
