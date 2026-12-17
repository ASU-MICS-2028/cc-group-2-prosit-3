from awsd import *
d = D(1400, 570)
X = [110, 390, 670, 950, 1250]
row1 = [("AWSIoTSensor", ("Sensors", "drain level, bin fill,", "PM2.5, rain")),
        ("AWSIoTDeviceGateway", ("Edge gateway", "sends changes only;", "every minute in a storm")),
        ("AWSIoTMQTTProtocol", ("MQTT broker", "TLS; Mosquitto now,", "AWS IoT Core next")),
        ("GenericApplication", ("Ingest service", "validates, rejects bad", "data, bulk writes")),
        ("AmazonAuroraPostgreSQLInstance", ("PostgreSQL", "readings, alerts,", "audit log"))]
row2 = [("Client", ("Open data", "zone averages, one hour", "late, SDG 11")),
        ("Mobileclient", ("People are told", "SMS on any phone, apps;", "English, Twi, Ga")),
        ("User", ("Officer decides", "approve, edit or reject;", "nothing is sent without it")),
        ("Toolkit", ("AI agents", "suggest an action with", "reasons and confidence")),
        ("Gear", ("ML worker", "every 15 minutes:", "flood, bins, PM2.5"))]
Y1, Y2 = 80, 285
n = 1
for x, (ic, lb) in zip(X, row1):
    d.icon(x, Y1, ic, lb); d.badge(x - 40, Y1 - 22, n); n += 1
for i in range(4): d.arrow([(X[i] + 30, Y1), (X[i + 1] - 30, Y1)])
d.arrow([(X[4], Y1 + 84), (X[4], Y2 - 30)])
for x, (ic, lb) in zip(X, row2):
    pass
for k, (x, (ic, lb)) in enumerate(zip(X, row2)):
    d.icon(x, Y2, ic, lb); d.badge(x - 40, Y2 - 22, 10 - k)
for i in range(4, 0, -1): d.arrow([(X[i] - 30, Y2), (X[i - 1] + 30, Y2)])
# metrics
d.group(20, 410, 1360, 140, "grey", "Measured on the running system (simulated sensor data)")
M = [("5,000", "readings a minute, none lost"), ("235 ms", "slowest write in that test"),
     ("192", "replayed after a 40-min outage"), ("24 h", "held offline by each gateway")]
for i, (big, small) in enumerate(M):
    x = 60 + i * 340
    d.text(x, 485, big, 30, 700, "start", INK)
    d.text(x, 515, small, 12.5, 400, "start", MUTED)
d.save("/home/claude/diag/dataflow")
