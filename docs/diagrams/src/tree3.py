from slided import *
d = S(1400, 730)
C = [("LuHeartPulse", "Polluted air", "PM2.5 far above WHO limits; breathing and heart illness"),
     ("LuBiohazard", "Disease", "Unhealthy streets around the markets"),
     ("LuWaves", "Floods", "Deaths, lost homes and stock; about 154 died on 3 June 2015"),
     ("LuTruck", "Wasted effort", "Truck trips and budget wasted; people stop trusting warnings")]
d.kicker(40, 30, "Consequences")
CW = (1320 - 60) / 4
for i, (ic, t, b) in enumerate(C):
    d.card(40 + i * (CW + 20), 44, CW, 108, t, b, ic, H["red"], chars=30)
d.rect(40, 202, 1320, 102, H["ink"])
d.kicker(70, 236, "Core problem", H["amber"])
d.text(70, 268, "Accra cannot see floods, waste overflow and air pollution coming in time to act,", 18, 600, "#FFFFFF")
d.text(70, 288, "", 1)
d.add(f'<text x="840" y="235" font-family="{FONT}" font-size="1"> </text>')
d.text(70, 268 + 0, "", 1)
d.el[-1] = ""
d.text(1000, 268, "", 1); d.el[-1] = ""
d.add(f'<text x="70" y="291" font-family="{FONT}" font-size="18" font-weight="600" fill="#FFFFFF" opacity="0.85">so the city responds after the harm is done.</text>')
d.arrow([(700, 202), (700, 177)], head=False)
d.arrow([(40 + CW / 2, 177), (40 + 3 * (CW + 20) + CW / 2, 177)], head=False)
for i in range(4): d.arrow([(40 + i * (CW + 20) + CW / 2, 177), (40 + i * (CW + 20) + CW / 2, 156)])
d.kicker(40, 344, "How it happens")
MX = [(40, 360, "LuFlame", "Waste is burned", "Overflowing waste is set alight near homes and stalls"),
      (470, 360, "LuTrash2", "Bins overflow", "Waste spills out and washes into the drains"),
      (900, 360, "LuDroplets", "Drains block", "Drains silt up and block before the storms")]
for x, w, ic, t, b in MX: d.card(x, 358, w, 92, t, b, ic, H["amber"], chars=36)
d.arrow([(470, 404), (406, 404)]); d.arrow([(830, 404), (894, 404)])
d.arrow([(220, 358), (220, 308)]); d.arrow([(1080, 358), (1080, 308)])
d.kicker(40, 590, "Root causes")
R = [("LuCalendarClock", "Fixed routes", "Collection ignores how full each bin really is"),
     ("LuEye", "No live data", "Drains and bins are checked by eye, if at all"),
     ("LuWifiOff", "Weak infrastructure", "Unreliable power and internet; tight budgets"),
     ("LuMegaphone", "Late warnings", "Word of mouth or radio; many have no smartphone"),
     ("LuUnlink", "No shared picture", "AMA, NADMO and waste firms work apart")]
RW = (1320 - 80) / 5; RY = 604
for i, (ic, t, b) in enumerate(R):
    d.card(40 + i * (RW + 20), RY, RW, 112, t, b, ic, H["blue"], chars=23, tsize=14)
c = [40 + i * (RW + 20) + RW / 2 for i in range(5)]
d.arrow([(c[0] + 50, RY), (c[0] + 50, 485), (600, 485), (600, 454)])
d.arrow([(c[1], RY), (c[1], 520), (660, 520), (660, 454)])
d.arrow([(c[2], RY), (c[2], 500), (1040, 500), (1040, 454)])
d.arrow([(c[3], RY), (c[3], 548), (1310, 548), (1310, 308)])
d.arrow([(c[4], RY), (c[4], 548)], head=False)
d.save("/home/claude/diag/tree3")
