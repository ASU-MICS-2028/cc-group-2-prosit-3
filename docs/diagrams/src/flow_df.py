from slided import *
d = S(1400, 560)
G, N = 44, 5
W = (1320 - (N - 1) * G) / N
CH = 124
r1 = [("LuActivity", "Sensors", "Drain level, bin fill, PM2.5, rain", H["blue"]),
      ("LuRouter", "Edge gateway", "Sends changes only; every minute in a storm", H["blue"]),
      ("LuRadioTower", "MQTT broker", "TLS; Mosquitto now, AWS IoT Core next", H["blue"]),
      ("LuFilter", "Ingest service", "Validates, rejects bad data, bulk writes", H["blue"]),
      ("LuDatabase", "PostgreSQL", "Readings, alerts and the audit log", H["blue"])]
r2 = [("LuCpu", "ML worker", "Every 15 minutes: flood, bins, PM2.5", H["amber"]),
      ("LuWorkflow", "AI agents", "Suggest an action with reasons and confidence", H["amber"]),
      ("LuUserCheck", "Officer decides", "Approve, edit or reject; nothing is sent without it", H["teal"]),
      ("LuMessageSquare", "People are told", "SMS on any phone and apps; English, Twi, Ga", H["green"]),
      ("LuGlobe", "Open data", "Zone averages, one hour late, SDG 11", H["slate"])]
Y1, Y2 = 20, 200
def x(i): return 40 + i * (W + G)
for i, (ic, t, b, c) in enumerate(r1):
    d.card(x(i), Y1, W, CH, t, b, ic, c, chars=21, tsize=14)
    d.text(x(i) + W - 16, Y1 + 30, f"{i+1:02d}", 12, 700, H["soft"], "end")
for i, (ic, t, b, c) in enumerate(r2):
    j = 4 - i
    d.card(x(j), Y2, W, CH, t, b, ic, c, chars=21, tsize=14)
    d.text(x(j) + W - 16, Y2 + 30, f"{i+6:02d}", 12, 700, H["soft"], "end")
for i in range(4):
    d.arrow([(x(i) + W + 6, Y1 + CH / 2), (x(i + 1) - 8, Y1 + CH / 2)])
    d.arrow([(x(i + 1) - 6, Y2 + CH / 2), (x(i) + W + 8, Y2 + CH / 2)])
d.arrow([(x(4) + W / 2, Y1 + CH + 4), (x(4) + W / 2, Y2 - 8)])
# metrics panel
d.rect(40, 372, 1320, 168, H["ink"])
d.kicker(70, 406, "Measured on the running system (simulated sensor data)", H["amber"])
M = [("5,000", "readings a minute in the", "load test, none lost"), ("235 ms", "slowest write in", "that test"),
     ("192", "messages replayed after", "a 40-minute outage"), ("24 h", "of readings each gateway", "can hold offline")]
for i, (big, a, b) in enumerate(M):
    xx = 70 + i * 325
    d.text(xx, 462, big, 38, 700, H["amber"])
    d.text(xx, 492, a, 13.5, 500, "#FFFFFF"); d.text(xx, 511, b, 13.5, 500, "#FFFFFF")
d.save("/home/claude/diag/flow_df")
