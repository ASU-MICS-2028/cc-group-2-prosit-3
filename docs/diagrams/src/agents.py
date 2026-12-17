from awsd import *
d = D(1400, 520)
d.group(20, 30, 700, 460, "grey", "AI agents", "run with the ML worker every 15 minutes")
d.icon(90, 260, "Gear", ("ML predictions", "flood, bins, PM2.5"), size=44)
A = [(140, "Flood agent", "drain level, rain forecast"), (260, "Waste agent", "bin fill, OR-Tools routes"), (380, "Air agent", "PM2.5 forecast, burning")]
for y, t, s in A:
    chip(d, 290, y, t, w=180, h=54, sub=s, bold=True)
    d.arrow([(200, y), (198, y)], head=False)
d.arrow([(112, 260), (155, 260)], head=False)
d.arrow([(155, 140), (155, 380)], head=False)
for y, _, _ in A: d.arrow([(155, y), (198, y)])
chip(d, 505, 260, "Coordinator", w=170, h=84, sub="", bold=True)
d.text(505, 280, "rain coming: bins near", 11, 400, "middle", MUTED)
d.text(505, 295, "drains first", 11, 400, "middle", MUTED)
for y, _, _ in A: d.arrow([(380, y), (400, y), (400, 260), (418, 260)], head=(y == 260))
d.arrow([(505, 302), (505, 413)])
chip(d, 505, 440, "Suggestion for an officer", w=350, h=50, sub="action, top reasons, confidence; agents never send", bold=True)
# chart
d.group(750, 30, 630, 460, "grey", "Digital twin", "AI plan vs today's routine")
d.text(770, 78, "60 rainy-season days, same weather, same number of pick-ups", 12, 400, "start", MUTED)
rows = [("Overflowing bin-hours", -24), ("Bin-hours burning", -51), ("PM2.5 at Makola", -6), ("Drain overflow hours", -2.5), ("Truck km", 45)]
x0, sc = 1135, 2.8
d.add(f'<line x1="{x0}" y1="110" x2="{x0}" y2="410" stroke="#879196" stroke-width="1"/>')
for i, (lab, v) in enumerate(rows):
    y = 135 + i * 56
    d.text(905, y + 5, lab, 12.5, 500, "end")
    w = abs(v) * sc
    x = x0 - w if v < 0 else x0
    col = "#2E7D32" if v < 0 else "#C2410C"
    d.add(f'<rect x="{x}" y="{y-13}" width="{w}" height="26" fill="{col}"/>')
    t = (f"{v:+g}%").replace("-", "−")
    if v < 0: d.text(x - 8, y + 5, t, 12.5, 600, "end", col)
    else: d.text(x + w + 8, y + 5, t, 12.5, 600, "start", col)
d.text(770, 440, "Trade-off: less burning for the same pick-ups, but two smaller rounds a day", 12, 400, "start", INK)
d.text(770, 458, "in Makola mean 45% more driving. Floods barely change in two months.", 12, 400, "start", INK)
d.save("/home/claude/diag/agents")
