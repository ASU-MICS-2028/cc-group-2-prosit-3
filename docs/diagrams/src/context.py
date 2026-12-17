from awsd import *
d = D(1400, 800)
d.group(510, 100, 380, 530, "cloud", "SmartCity Accra platform", "AWS")
g = [(600, 215, "AmazonCloudFront", ("CloudFront", "web apps")), (700, 215, "Servers", ("API", "approvals")),
     (800, 215, "AmazonEC2", ("EC2", "8 containers")), (600, 365, "AWSIoTMQTTProtocol", ("MQTT", "ingest")),
     (700, 365, "AmazonAuroraPostgreSQLInstance", ("PostgreSQL", "audit log")), (800, 365, "Gear", ("ML, AI", "agents"))]
for x, y, ic, lb in g: d.icon(x, y, ic, lb, size=40)
d.text(700, 500, "Approval workflow, audit log nobody can edit,", 12, 400, "middle", MUTED)
d.text(700, 517, "open data API, MapReduce batch layer", 12, 400, "middle", MUTED)
# left
L = [(200, "AWSIoTSensor", ("Sensors and gateways", "24 sensors, 2 gateways (simulated)"), "readings, MQTT over TLS", False),
     (365, "Officebuilding", ("Ghana Meteorological Agency", "rain forecast (simulated now)"), "forecast", True),
     (530, "Officebuilding", ("ECG, Police, Ghana Water", "proposed integrations"), "future data feeds", True)]
for y, ic, lb, el, dash in L:
    d.icon(150, y, ic, lb, dashed=dash)
    d.arrow([(180, y), (508, y)], dashed=dash); d.label(345, y - 6, el)
R = [(160, "Users", ("AMA officers",), "suggestions, decisions", True),
     (250, "Users", ("NADMO officers",), "escalated flood alerts", False),
     (340, "Mobileclient", ("Waste collectors",), "routes, bins emptied", True),
     (430, "Mobileclient", ("Citizens and traders",), "alerts, reports", True),
     (520, "Client", ("Public, researchers",), "open data, CSV", False),
     (600, "User", ("System admin",), "sensors, staff accounts", True)]
for y, ic, lb, el, both in R:
    d.icon(1230, y, ic, (), size=40)
    d.lines(1262, y + 5, list(lb), 12.5, 500, "start")
    d.arrow([(892, y), (1206, y)], both=both); d.label(1050, y - 6, el)
d.icon(640, 705, "Chat", ("SMS gateway", "Arkesel, test numbers"))
d.arrow([(640, 632), (640, 677)]); d.label(645, 655, "approved alerts", "start", bg=False)
d.icon(800, 705, "AmazonSimpleEmailService", ("Amazon SES", "email, outbox now"), size=40, dashed=True)
d.arrow([(800, 632), (800, 681)], dashed=True)
d.el = ['<g transform="translate(0,-70)">'] + d.el + ["</g>"]; d.h = 720
d.save("/home/claude/diag/context")
