from slided import *
d = S(1400, 530)
def box(x, y, w, h, lines, stroke, fill="#FFFFFF", tc=H["ink"], size=13.5, weight=500):
    d.rect(x, y, w, h, fill, r=8, stroke=stroke, sw=1.6)
    n = len(lines); y0 = y + h / 2 - (n - 1) * 9 + 5
    for i, l in enumerate(lines): d.text(x + w / 2, y0 + i * 18, l, size, weight, tc, "middle")
# left labels
for y, a, b in [(80, "Consequences", "what people suffer"), (190, "Core problem", ""), (300, "How it happens", "what goes wrong"), (460, "Root causes", "why it happens")]:
    d.text(40, y, a, 15, 700, H["ink"]); 
    if b: d.text(40, y + 20, b, 12.5, 500, H["slate"])
# consequences
C = [["PM2.5 far above WHO limits;", "breathing and heart illness"], ["Disease and unhealthy", "streets around markets"],
     ["Floods: deaths, lost homes", "and stock (154 dead, 2015)"], ["Wasted truck trips and budget;", "trust in warnings falls"]]
CX = [230, 520, 810, 1100]; CW = 260
for x, t in zip(CX, C): box(x, 40, CW, 64, t, H["red"])
# core
d.rect(230, 150, 1130, 72, H["ink"], r=8)
d.text(795, 182, "Accra cannot see floods, waste overflow and air pollution coming in time to act,", 15.5, 600, "#FFFFFF", "middle")
d.text(795, 204, "so the city responds after the harm is done.", 15.5, 600, "#FFFFFF", "middle")
d.arrow([(795, 150), (795, 128)], head=False)
d.arrow([(CX[0] + CW / 2, 128), (CX[3] + CW / 2, 128)], head=False)
for x in CX: d.arrow([(x + CW / 2, 128), (x + CW / 2, 108)])
# mechanisms
box(230, 262, 250, 60, ["Overflowing waste", "is burned"], H["amber"])
box(600, 262, 280, 60, ["Bins overflow; waste", "washes into drains"], H["amber"])
box(1000, 262, 250, 60, ["Drains silt up and", "block before storms"], H["amber"])
d.arrow([(600, 292), (486, 292)]); d.arrow([(880, 292), (994, 292)])
d.arrow([(355, 262), (355, 226)]); d.arrow([(1125, 262), (1125, 226)])
# roots
R = [["Fixed collection routes", "ignore how full bins are"], ["No live data: drains and", "bins checked by eye"],
     ["Unreliable power and", "internet; tight budgets"], ["Warnings come late, by", "word of mouth or radio"],
     ["AMA, NADMO and waste", "firms share no picture"]]
RX = [230 + i * 232 for i in range(5)]; RW = 202
for x, t in zip(RX, R): box(x, 430, RW, 64, t, H["slate"], fill=H["mist"], size=13)
c = [x + RW / 2 for x in RX]
d.arrow([(c[0], 430), (c[0], 368), (720, 368), (720, 326)])
d.arrow([(c[1], 430), (c[1], 392), (760, 392), (760, 326)])
d.arrow([(c[2], 430), (c[2], 380), (1110, 380), (1110, 326)])
d.arrow([(c[3], 430), (c[3], 406), (1305, 406), (1305, 226)])
d.arrow([(c[4], 430), (c[4], 406)], head=False)
d.save("/home/claude/diag/tree2")
