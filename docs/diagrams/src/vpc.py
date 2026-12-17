from awsd import *
d = D(1400, 1090)
d.icon(75, 290, "Users", ("Staff, citizens", "and the public"))
d.group(170, 40, 1215, 840, "cloud", "AWS Cloud")
d.icon(270, 290, "AmazonCloudFront", ("Amazon CloudFront", "HTTPS 443"))
d.icon(270, 560, "AWSCloudShell", ("AWS CloudShell", "deploy scripts"))
d.group(380, 80, 990, 785, "region", "Region eu-west-1 (Ireland)")
d.group(420, 122, 930, 588, "vpc", "VPC smartcity-accra", "10.20.0.0/16, 2 Availability Zones")
d.group(468, 165, 420, 465, "az", "Availability Zone a")
d.group(910, 165, 420, 465, "az", "Availability Zone b")
d.group(488, 200, 380, 215, "public", "Public subnet 10.20.1.0/24", "NACL")
d.group(930, 200, 380, 215, "public", "Public subnet 10.20.2.0/24", "NACL")
d.group(488, 440, 380, 175, "private", "Private subnet 10.20.11.0/24")
d.group(930, 440, 380, 175, "private", "Private subnet 10.20.12.0/24")
# public a
d.group(630, 245, 235, 155, "sg", "web-sg")
d.icon(750, 300, "AmazonEC2", ("EC2 m7i-flex.large", "10.20.1.10, IMDSv2"))
d.lines(1120, 300, ["Spare for a second server", "or a load balancer"], 12.5, 400, fill=MUTED, italic=True)
d.lines(1120, 300, [""], 12)
# private
d.group(630, 478, 235, 125, "sg", "db-sg")
d.icon(750, 530, "AmazonRDS", ("Amazon RDS PostgreSQL", "next: 5432 from web-sg"), dashed=True)
d.icon(1120, 530, "AmazonRDS", ("RDS standby", "next"), dashed=True)
# IGW on VPC edge
d.icon(420, 300, "AmazonVPCInternetGateway", (), size=40)
d.label(420, 350, "Internet gateway", size=12.5, fill=INK)
d.arrow([(99, 300), (246, 300)]); d.badge(135, 300, 1)
d.arrow([(294, 290), (400, 290)]); d.badge(347, 290, 2)
d.arrow([(294, 560), (350, 560), (350, 312), (400, 312)], dashed=True); d.badge(350, 450, 7)
d.lines(337, 500, ["SSH 22, only", "during a deploy"], 11.5, 400, "end", fill=MUTED)
d.arrow([(440, 300), (726, 300)])
d.badge(865, 245, 3)
d.arrow([(750, 380), (750, 504)], dashed=True); d.badge(750, 428, 4)
# endpoint, S3, flow logs
d.arrow([(774, 314), (845, 314), (845, 427), (899, 427), (899, 648)])
d.icon(899, 668, "AmazonVPCEndpoints", ("S3 gateway endpoint",), size=36, lpos="right")
d.arrow([(899, 686), (899, 800), (976, 800)]); d.badge(899, 745, 5)
d.icon(1000, 800, "AmazonSimpleStorageService", ("Amazon S3", "archive exports, EMR input"), size=44, lpos="right")
d.icon(1240, 668, "AmazonVPCFlowLogs", ("VPC Flow Logs",), size=36, lpos="left")
d.arrow([(1240, 686), (1240, 774)]); d.badge(1240, 735, 6)
d.icon(1240, 800, "AmazonCloudWatchLogs", ("CloudWatch Logs", "14 days"), size=44)
steps(d, 20, 915, 1360, [
    "Everyone reaches the platform over HTTPS through Amazon CloudFront, using Amazon's certificate.",
    "CloudFront forwards requests on port 80 through the internet gateway to the server's Elastic IP.",
    "web-sg allows port 80 only from CloudFront's managed prefix list, so direct requests to the server time out. Network ACLs add a second check per subnet.",
    "Private subnets have no route to the internet. The database tier (Amazon RDS, next) accepts port 5432 only from web-sg.",
    "Archive exports reach Amazon S3 through a free gateway endpoint, so no NAT gateway is needed.",
    "VPC Flow Logs send rejected traffic to CloudWatch Logs, kept for 14 days.",
    "SSH is opened for one address from AWS CloudShell only while a deploy runs, then closed.",
], cols=2, chars=86)
d.save("/home/claude/diag/vpc")
