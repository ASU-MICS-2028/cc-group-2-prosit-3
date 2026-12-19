from slided import *
d = S(1400, 640)
lanes = [("LuCpu", "AI (ML worker)", H["blue"]), ("LuUserCheck", "AMA officer", H["teal"]), ("LuUsers", "Second officer", H["teal"]),
         ("LuShieldAlert", "NADMO", H["red"]), ("LuSmartphone", "Residents and collectors", H["green"])]
T, LH, X0, XE = 20, 116, 20, 1130
mid = lambda i: T + i * LH + LH / 2
for i, (ic, name, col) in enumerate(lanes):
    y = T + i * LH
    d.rect(X0, y + 4, XE - X0, LH - 8, H["mist"] if i % 2 == 0 else "#F8FAF9", r=12)
    d.circ_icon(X0 + 38, mid(i), ic, col, r=20)
    parts = name.split(" and ") if len(name) > 16 else [name]
    if len(parts) == 2: parts = [parts[0] + " and", parts[1]]
    for k, p in enumerate(parts):
        d.text(X0 + 70, mid(i) + 5 + (k - (len(parts) - 1) / 2) * 18, p, 14, 700)
def node(cx, cy, w, h, t, sub=None, fill="#FFFFFF", stroke=H["line"], tc=H["ink"], subc=H["slate"]):
    d.rect(cx - w / 2, cy - h / 2, w, h, fill, r=10, stroke=stroke, sw=1.5)
    if sub:
        d.text(cx, cy - 3, t, 14, 700, tc, "middle"); d.text(cx, cy + 15, sub, 11.5, 500, subc, "middle")
    else:
        d.text(cx, cy + 5, t, 14, 700, tc, "middle")
def diamond(cx, cy, t, w=124, h=70):
    d.add(f'<path d="M{cx},{cy-h/2} Q{cx},{cy-h/2} {cx+w/2},{cy} L{cx},{cy+h/2} L{cx-w/2},{cy} Z" fill="#FFFFFF" stroke="{H["ink"]}" stroke-width="1.8" stroke-linejoin="round"/>')
    d.text(cx, cy + 5, t, 13.5, 700, H["ink"], "middle")
def tag(x, y, t, col, anchor="middle"):
    w = len(t) * 7.6 + 18
    x0 = x - w / 2 if anchor == "middle" else x
    d.rect(x0, y - 13, w, 22, col, r=11)
    d.text(x0 + w / 2, y + 3, t, 11.5, 700, "#FFFFFF", "middle")
node(390, mid(0), 250, 54, "Drafts a suggestion", "evidence, reasons, 3 languages")
node(390, mid(1), 160, 46, "Reviews it")
diamond(590, mid(1), "Decide")
diamond(810, mid(1), "City-wide?")
node(1035, mid(1), 150, 50, "Send", fill=H["green"], stroke=H["green"], tc="#FFFFFF")
node(680, mid(0), 230, 46, "Reason saved for retraining")
node(810, mid(2), 240, 46, "A different officer approves")
node(390, mid(3), 200, 46, "Escalated to NADMO", fill="#FFFFFF", stroke=H["red"], tc=H["red"])
node(1020, mid(4), 200, 54, "SMS and app alerts", "English, Twi, Ga", fill=H["green"], stroke=H["green"], tc="#FFFFFF", subc="#E8F6EF")
d.arrow([(390, mid(0) + 27), (390, mid(1) - 25)])
d.arrow([(470, mid(1)), (524, mid(1))])
d.arrow([(590, mid(1) - 35), (590, mid(0) + 25)], color=H["red"]); tag(590, mid(0) + 58, "Reject", H["red"])
d.arrow([(652, mid(1)), (744, mid(1))], color=H["green"]); tag(698, mid(1) - 22, "Approve", H["green"])
d.arrow([(872, mid(1)), (956, mid(1))]); tag(914, mid(1) - 22, "No", H["slate"])
d.arrow([(810, mid(1) + 35), (810, mid(2) - 25)]); tag(810, mid(1) + 58, "Yes", H["slate"])
d.arrow([(930, mid(2)), (1000, mid(2)), (1000, mid(1) + 27)])
d.arrow([(1060, mid(1) + 27), (1060, mid(4) - 29)], color=H["green"])
d.arrow([(390, mid(1) + 25), (390, mid(3) - 25)], color=H["red"], dash=True)
d.text(404, mid(2) - 2, "Red alert, no decision", 12.5, 700, H["red"]); d.text(404, mid(2) + 16, "in 10 minutes", 12.5, 700, H["red"])
# audit panel
d.rect(1150, T + 4, 230, 5 * LH - 8, H["ink"], r=12)
d.circ_icon(1265, 150, "LuFileLock", H["amber"], r=26)
d.kicker(1265, 212, "Audit log", H["amber"], "middle")
for k, l in enumerate(["Every step is recorded:", "who, what and when.", "", "Nobody can edit it,", "not even an admin."]):
    d.text(1265, 260 + k * 22, l, 13.5, 500, "#FFFFFF", "middle")
for i in range(5): d.arrow([(XE + 2, mid(i)), (1146, mid(i))], color=H["soft"], w=1.5)
d.save("/home/claude/diag/flow2")
