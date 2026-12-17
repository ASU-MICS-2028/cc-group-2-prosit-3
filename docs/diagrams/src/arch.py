from awsd import *
import os
SLIDE = os.environ.get("SLIDE")
d = D(1400, 830 if SLIDE else 1000)
# groups
d.group(20, 120, 170, 400, "grey", "Field (simulated)")
d.group(230, 50, 930, 530, "cloud", "AWS Cloud")
d.group(250, 92, 760, 472, "region", "Region eu-west-1 (Ireland)")
d.group(268, 132, 724, 418, "vpc", "VPC 10.20.0.0/16", "public subnet")
d.group(286, 172, 688, 360, "ec2", "Amazon EC2", "Docker Compose, 8 containers")
# field
d.icon(105, 262, "AWSIoTDeviceGateway", ("Edge gateways (2)", "Raspberry Pi, 24 h buffer"))
d.icon(105, 430, "AWSIoTSensor", ("Sensors (24)", "drain, bin, PM2.5, rain"))
d.arrow([(105, 404), (105, 330)]); d.badge(105, 367, 1)
d.label(119, 367, "LoRaWAN", "start", bg=False)
# EC2 contents
R1, R2 = 268, 462
d.icon(370, R1, "AWSIoTMQTTProtocol", ("MQTT broker", "Mosquitto, TLS"))
d.icon(545, R1, "GenericApplication", ("Ingest service", "validates, bulk writes"))
d.icon(725, R1, "AmazonAuroraPostgreSQLInstance", ("PostgreSQL 16", "readings, alerts, audit log"))
d.icon(900, R1, "Servers", ("API and web app", "FastAPI, Caddy"))
d.icon(545, R2, "AmazonEMRCluster", ("MapReduce batch", "sca-mr, EMR-ready"))
d.icon(725, R2, "Gear", ("ML worker, AI agents", "every 15 minutes"))
d.arrow([(129, R1), (346, R1)]); d.badge(208, R1, 2)
d.arrow([(394, R1), (521, R1)])
d.arrow([(569, R1 - 10), (701, R1 - 10)]); d.badge(615, R1 - 10, 3)
d.arrow([(569, R2), (655, R2), (655, R1 + 12), (701, R1 + 12)], dashed=True, both=True); d.badge(655, 380, 7)
d.arrow([(725, R1 + 66), (725, R2 - 26)], both=True); d.badge(725, 365, 4)
d.arrow([(749, R1), (876, R1)], both=True)
# edge + users
d.icon(1080, R1, "AmazonCloudFront", ("Amazon CloudFront", "HTTPS front door"))
d.arrow([(924, R1), (1056, R1)], both=True)
UX = 1295
d.icon(UX, 150, "Users", ("AMA and NADMO officers", "review and approve"))
d.icon(UX, 290, "Client", ("Public", "open data, SDG 11"))
d.icon(UX, 430, "Mobileclient", ("Residents, collectors", "citizen and collector apps"))
d.arrow([(1104, R1), (1190, R1)], head=False); d.badge(1147, R1, 5)
d.arrow([(1190, 150), (1190, 430)], head=False)
for y in (150, 290, 430): d.arrow([(1190, y), (UX - 28, y)])
# SMS
d.icon(UX, 620, "Chat", ("SMS gateway", "Arkesel; Amazon SNS next"))
d.arrow([(900, R1 + 66), (900, 620), (UX - 28, 620)]); d.badge(1100, 620, 6)
d.label(1010, 612, "approved alerts only", bg=False)
d.arrow([(UX, 594), (UX, 500)])
# designed next
d.group(230, 690, 930, 125, "plain", "Designed next, not switched on yet (pull request #14)")
nx = [("AWSIoTCore", "AWS IoT Core", "replaces Mosquitto"), ("AmazonRDS", "Amazon RDS", "private subnets"),
      ("AmazonCognito", "Amazon Cognito", "staff sign-in, MFA"), ("AWSLambda", "AWS Lambda", "ML worker"),
      ("AmazonEMR", "Amazon EMR", "batch layer"), ("AmazonSimpleStorageService", "Amazon S3", "archive, web app"),
      ("AmazonSimpleNotificationService", "Amazon SNS", "SMS"), ("AmazonSimpleEmailService", "Amazon SES", "email")]
for i, (ic, a, b) in enumerate(nx):
    d.icon(305 + i * 112, 748, ic, (a, b), size=36)
if not SLIDE: steps(d, 20, 850, 1360, [
    "Sensors in East Legon and Makola send readings over LoRaWAN to two edge gateways, which check them and keep 24 hours of data if the internet is down.",
    "Gateways publish over MQTT with TLS to the broker on EC2.",
    "The ingest service validates every reading and bulk-writes it to PostgreSQL.",
    "Every 15 minutes the ML worker predicts floods, full bins and PM2.5, and the AI agents draft suggestions.",
    "Officers review suggestions in the web app through CloudFront; the public sees open data.",
    "Only after an officer approves are alerts sent by SMS, in English, Twi and Ga.",
    "Nightly, the MapReduce batch layer turns the readings archive into daily SDG 11 indicators.",
], cols=2, chars=88)
d.save("/home/claude/diag/arch_slide" if SLIDE else "/home/claude/diag/arch")
