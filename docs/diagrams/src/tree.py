from slided import *
d = S(1400, 740)
# consequences
d.kicker(40, 34, "Consequences")
C = [("LuTruck", "Wasted trips", "Truck trips and budget wasted; people stop trusting warnings"),
     ("LuHeartPulse", "Polluted air", "PM2.5 far above WHO guidelines; breathing and heart illness"),
     ("LuBiohazard", "Disease", "Unhealthy streets around the markets"),
     ("LuWaves", "Floods", "Deaths, lost homes and market stock; 3 June 2015: about 154 deaths")]
CW = (1320 - 3 * 20) / 4
for i, (ic, t, b) in enumerate(C):
    d.card(40 + i * (CW + 20), 48, CW, 118, t, b, ic, H["red"])
# core
d.rect(40, 222, 1320, 96, H["ink"])
d.kicker(70, 256, "Core problem", H["amber"])
d.text(70, 290, "Accra cannot see floods, waste overflow and air pollution coming in time to act,", 18, 600, H["white"])
d.text(70, 290 + 1, "", 1)
d.text(1000, 256, "", 1)
d.add(f'<text x="70" y="312" font-family="{FONT}" font-size="18" font-weight="600" fill="#FFFFFF">so it responds after the harm is done.</text>')
d.arrow([(700, 222), (700, 194)], head=False)
d.arrow([(40 + CW / 2, 194), (40 + 3 * (CW + 20) + CW / 2, 194)], head=False)
for i in range(4): d.arrow([(40 + i * (CW + 20) + CW / 2, 194), (40 + i * (CW + 20) + CW / 2, 170)])
# mechanisms
d.kicker(40, 372, "How it happens")
MW = (1320 - 2 * 60) / 3
M = [("LuFlame", "Waste is burned", "Overflowing waste is set alight near homes and stalls"),
     ("LuTrash2", "Bins overflow", "Waste spills out and washes into the drains"),
     ("LuDroplets", "Drains block", "Drains silt up and block before the storms")]
for i, (ic, t, b) in enumerate(M):
    d.card(40 + i * (MW + 60), 386, MW, 104, t, b, ic, H["amber"])
y = 438
d.arrow([(40 + MW + 60, y), (40 + MW + 4, y)])
d.arrow([(40 + 2 * MW + 60, y), (40 + 2 * MW + 116, y)])
for i in (0, 2):
    x = 40 + i * (MW + 60) + MW / 2
    d.arrow([(x, 386), (x, 322)])
# root causes
d.kicker(40, 596, "Root causes")
RW = (1320 - 4 * 20) / 5
R = [("LuCalendarClock", "Fixed routines", "Collection ignores how full each bin really is"),
     ("LuWifiOff", "Weak infrastructure", "Unreliable internet and power; tight budgets"),
     ("LuEye", "No live data", "Drains and bins are checked by eye, if at all"),
     ("LuMegaphone", "Late warnings", "Word of mouth or radio; many have no smartphone"),
     ("LuUnlink", "No shared picture", "AMA, NADMO and waste firms work apart")]
for i, (ic, t, b) in enumerate(R):
    d.card(40 + i * (RW + 20), 610, RW, 112, t, b, ic, H["blue"], chars=24, tsize=14)
by = 550
d.arrow([(40 + RW / 2, by), (40 + 4 * (RW + 20) + RW / 2, by)], head=False)
for i in range(5): d.arrow([(40 + i * (RW + 20) + RW / 2, 610), (40 + i * (RW + 20) + RW / 2, by)], head=False)
for i in range(3):
    x = 40 + i * (MW + 60) + MW / 2
    d.arrow([(x, by), (x, 494)])
d.save("/home/claude/diag/tree")
