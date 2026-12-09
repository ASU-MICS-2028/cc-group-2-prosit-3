# Deploying the backend to AWS

Everything the backend needs in AWS is in one AWS SAM template, [template.yaml](template.yaml): the Lambdas,
the HTTP API, Cognito logins, the IoT rule, the gateway policy, the dead-letter queue and the alarms.
The choices behind it are in [docs/decisions.md](../docs/decisions.md). The database is not in the template:
you create it once (step 1) and pass its URL in.

> All sensor data is simulated, and SMS goes only to the team's own test phones.

## What you need
- The AWS CLI, logged in to the course account (`aws sts get-caller-identity` works)
- The AWS SAM CLI: `brew install aws-sam-cli`
- `uv` and `psql`

## 1. The database (once)

Any PostgreSQL 15+ the Lambdas can reach. For the pilot this is our existing RDS (decisions.md D5, option 1).
Make a database and a login for the app, then load the schema and the demo registry:

```bash
export DATABASE_URL='postgresql://sca_app:<password>@<rds-endpoint>:5432/sca?sslmode=require'
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/schema.sql -f db/seed.sql
```

The seed has demo staff with `@example.org` addresses. Give the admin account a real address you can read,
so you can log in as the first admin and invite everyone else from the admin screen:

```bash
psql "$DATABASE_URL" -c "UPDATE users SET email = '<your email>' WHERE user_id = 'U-09'"
```

**If the database is only reachable inside a VPC** (the RDS default), pass `SubnetIds` and `SecurityGroupIds`
in step 2: private subnets, and a security group that the database's group accepts on port 5432. Lambdas in a
VPC have no internet access, so they also need a NAT gateway or VPC endpoints for SQS, SNS, Cognito and
CloudWatch Logs. If RDS Proxy is added later (decisions.md D6), use its endpoint in `DATABASE_URL`.

## 2. Build and deploy

```bash
cd backend
scripts/build_lambda.sh                         # -> dist/lambda.zip
openssl rand -base64 48                         # copy this: the DevicePepper parameter
sam deploy --guided --capabilities CAPABILITY_IAM
```

`--guided` asks for each parameter:

| Parameter | What to give |
|---|---|
| `Stage` | `dev` (letters and digits; used in every resource name) |
| `DatabaseUrl` | the URL from step 1 |
| `DevicePepper` | the random string above. **Keep it** somewhere safe: changing it later unlinks citizens from their reports |
| `CorsOrigins` | the dashboard's address, e.g. `https://<frontend-host>,http://localhost:5173` |
| `IngestPipeline` | `direct` for the pilot; `kinesis` when the `ingest-throttled` alarm starts firing (D4) |
| `SubnetIds`, `SecurityGroupIds` | see step 1, or leave empty |
| `SmsProvider` | `log` (SMS only written to the logs) until the test phones are set up; then `sns` |
| `SmsTestNumbers` | the team's own phones, `+233...`, comma-separated, optionally `:tw` or `:ga` for the language |
| `SmsSenderId` | leave empty unless a sender ID is registered for Ghana (D10) |
| `AlarmEmail` | where alarms go. AWS sends a confirmation email first |

The answers are saved in `samconfig.toml` (git ignores it: it can hold the parameter values), so later
deploys are just `scripts/build_lambda.sh && sam deploy`.

The stack's **outputs** give what the other parts need:

| Output | Who uses it |
|---|---|
| `ApiUrl` | frontend: base URL for API calls |
| `UserPoolId`, `UserPoolClientId` | frontend: Cognito login |
| `GatewayPolicyName` | step 3 |
| `PredictionsFunctionName` | ML jobs: where model outputs go (contract-proposals.md item 9) |
| `DeadLetterQueueUrl` | you, when the `dead-letters` alarm fires |

## 3. Gateway certificates

One IoT thing and X.509 certificate per gateway. The policy only lets a gateway connect under its own name and
publish to its own zone's topics.

```bash
python scripts/provision_gateways.py --policy sca-dev-gateway --out certs/ --dry-run   # look first
python scripts/provision_gateways.py --policy sca-dev-gateway --out certs/
```

The private keys stay in `certs/` on your machine (git ignores the folder). Then send the simulator's storm day
through real AWS IoT Core:

```bash
cd ../simulator
curl -O https://www.amazontrust.com/repository/AmazonRootCA1.pem
uv run --extra mqtt sca-sim --transport mqtt --ca AmazonRootCA1.pem --certs ../backend/certs \
  --endpoint "$(aws iot describe-endpoint --endpoint-type iot:Data-ATS --query endpointAddress --output text)"
```

## 4. First login

```bash
aws cognito-idp admin-create-user --user-pool-id <UserPoolId> --username '<your email>' \
  --user-attributes Name=email,Value='<your email>' Name=email_verified,Value=true Name=name,Value='Admin'
aws cognito-idp admin-add-user-to-group --user-pool-id <UserPoolId> --username '<your email>' --group-name admin
```

Cognito emails a temporary password. On first login the API links the Cognito user to `U-09` by the
verified email. Invite everyone else from the admin screen (`POST /api/v1/users`): the API creates
their Cognito account and emails them.

## 5. SMS to test phones

With `SmsProvider=sns`, a new account's SNS is in the **SMS sandbox**: it only sends to phone numbers verified
in the SNS console (Text messaging (SMS) → Sandbox destination phone numbers). That is what we want for the
pilot. Verify each test phone there and list the same numbers in `SmsTestNumbers`. SNS also has a monthly SMS
spending limit (USD 1 by default); raise it a little for the demo. Check the SNS SMS pricing and country
support pages for Ghana before quoting numbers in the report.

## 6. Check it works

```bash
API=<ApiUrl>
curl "$API/health"                                     # {"status":"ok"}
curl "$API/open/metrics"                               # counts, uptimePercent once readings arrive
aws lambda invoke --function-name sca-dev-tick /dev/stdout   # one tick by hand
```

CloudWatch → Alarms shows all `sca-dev-*` alarms. `sensor-uptime-below-target` is **in alarm whenever the
simulator is not running**: no readings means 0% uptime. That is the alarm doing its job.

## Alarms

| Alarm | Fires when |
|---|---|
| `sensor-uptime-below-target` | sensor uptime over the last hour is below 99.5% for 15 minutes (brief success measure) |
| `alert-sms-not-sent` | an approved alert has waited over 10 minutes for its SMS |
| `tick-not-running`, `tick-errors` | the 5-minute job stopped: no escalation to NADMO, no new suggestions |
| `ingest-errors` | readings fail to store (usually the database); they are being retried |
| `ingest-throttled` | ingest hit its 20-at-once limit: time to switch `IngestPipeline` to `kinesis` |
| `ingest-behind` (Kinesis only) | readings wait over 2 minutes before they are stored |
| `dead-letters` | a message was rejected or failed for good: read it in the dead-letter queue |
| `api-5xx` | the API returned 5+ server errors in 5 minutes |
| `predictions-errors` | storing model outputs failed |

## Taking it down

```bash
sam delete
```

The Cognito user pool is kept (`DeletionPolicy: Retain`) so staff accounts are not lost by accident. Delete it
in the Cognito console if you really mean to. The database is yours to delete separately, and so are the IoT
things and certificates from step 3.
