from awsd import *
d = D(1400, 600)
lanes = [("Gear", "AI (ML worker)"), ("User", "AMA officer"), ("User", "Second officer"),
         ("Users", "NADMO"), ("Mobileclient", "Residents and|collectors")]
LH, T = 104, 30
mid = lambda i: T + i * LH + LH / 2
for i, (ic, name) in enumerate(lanes):
    y = T + i * LH
    d.add(f'<rect x="20" y="{y}" width="1130" height="{LH}" fill="{"#F7F8F8" if i % 2 == 0 else "#FFFFFF"}" stroke="#D5DBDB"/>')
    d.add(f'<line x1="230" y1="{y}" x2="230" y2="{y+LH}" stroke="#D5DBDB"/>')
    d.icon(52, mid(i), ic, (), size=34)
    parts = name.split("|")
    for k, nmx in enumerate(parts):
        d.text(80, mid(i) + 5 + (k - (len(parts) - 1) / 2) * 17 * FS, nmx, 13, 600, "start")
def diamond(cx, cy, t, w=120, h=66):
    d.add(f'<path d="M{cx},{cy-h/2} L{cx+w/2},{cy} L{cx},{cy+h/2} L{cx-w/2},{cy} Z" fill="#FFFFFF" stroke="#545B64" stroke-width="1.4"/>')
    d.text(cx, cy + 4.5, t, 12.5, 600)
RED = "#D13212"; GRN = "#1D8102"
chip(d, 352, mid(0), "Drafts a suggestion", w=236, h=50, sub="evidence, reasons, 3 languages")
chip(d, 360, mid(1), "Reviews it", w=150, h=42, bold=True)
diamond(570, mid(1), "Decide")
diamond(790, mid(1), "City-wide?")
chip(d, 1030, mid(1), "Send", w=150, h=46, stroke=GRN, bold=True)
chip(d, 655, mid(0), "Reason saved for retraining", w=200, h=42)
chip(d, 790, mid(2), "A different officer approves", w=210, h=42)
chip(d, 360, mid(3), "Escalated to NADMO", w=180, h=42, stroke=RED)
chip(d, 1030, mid(4), "SMS and app alerts", w=230, h=50, sub="English, Twi, Ga", stroke=GRN)
d.arrow([(360, mid(0) + 25), (360, mid(1) - 21)])
d.arrow([(435, mid(1)), (508, mid(1))])
d.arrow([(570, mid(1) - 33), (570, mid(0) + 21)]); d.label(578, mid(0) + 40, "Reject", "start", fill=RED, size=12)
d.arrow([(630, mid(1)), (728, mid(1))]); d.label(679, mid(1) - 8, "Approve", fill=GRN, size=12)
d.arrow([(850, mid(1)), (953, mid(1))]); d.label(900, mid(1) - 8, "No", size=12)
d.arrow([(790, mid(1) + 33), (790, mid(2) - 21)]); d.label(798, mid(1) + 52, "Yes", "start", size=12, bg=False)
d.arrow([(895, mid(2)), (990, mid(2)), (990, mid(1) + 23)])
d.arrow([(1070, mid(1) + 23), (1070, mid(4) - 25)])
d.arrow([(360, mid(1) + 21), (360, mid(3) - 21)], dashed=True, color=RED)
d.text(372, mid(2) - 2, "Red alert, no decision", 12, 500, "start", RED); d.text(372, mid(2) + 14, "in 10 minutes", 12, 500, "start", RED)
# audit log column
d.add(f'<rect x="1170" y="{T}" width="210" height="{5*LH}" fill="#F2F3F3" stroke="#D5DBDB"/>')
d.icon(1275, 200, "Logs", ("Audit log",), size=48)
for k, l in enumerate(["Every step is recorded:", "who, what and when.", "Nobody can edit it,", "not even an admin."]):
    d.text(1275, 290 + k * 18, l, 12, 400, "middle", MUTED)
for i in range(5):
    d.arrow([(1150, mid(i)), (1168, mid(i))], color="#AAB7B8", w=1)
d.save("/home/claude/diag/workflow")
