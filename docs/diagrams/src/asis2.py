from slided import *
d = S(1400, 330)
def box(x, y, w, h, lines, stroke, fill="#FFFFFF", tc=H["ink"], size=13):
    d.rect(x, y, w, h, fill, r=8, stroke=stroke, sw=1.6)
    n = len(lines); y0 = y + h / 2 - (n - 1) * 8.5 + 4.5
    for i, l in enumerate(lines): d.text(x + w / 2, y0 + i * 17, l, size, 500, tc, "middle")
def lane(y, title, sub, steps, labels, G=44):
    d.rect(20, y, 1360, 140, H["mist"], r=12)
    d.text(40, y + 66, title, 15, 700); d.text(40, y + 86, sub, 12.5, 500, H["slate"])
    n = len(steps); W = (1130 - (n - 1) * G) / n; by = y + 52
    for i, t in enumerate(steps):
        x = 230 + i * (W + G)
        box(x, by, W, 66, t, H["red"] if i == n - 1 else H["soft"])
        if i < n - 1:
            d.arrow([(x + W + 4, by + 33), (x + W + G - 6, by + 33)])
            lab = labels[i]
            if lab:
                for k, l in enumerate(lab):
                    d.text(x + W + G / 2, by - 22 + k * 14 - (len(lab) - 1) * 7, l, 11.5, 600, H["red"], "middle")
lane(20, "Flooding today", "no early warning", [["Drains desilted on", "a yearly plan,", "not by risk"], ["Heavy rain;", "drains block"], ["Residents learn from", "neighbours, radio,", "social media"], ["NADMO and AMA", "respond after", "reports come in"], ["Damage, injuries,", "displacement"]],
     [None, ["no early warning"], ["reactive"], None])
lane(175, "Waste today", "complaint-driven", [["Resident or", "trader sees", "a full skip"], ["Phones or visits", "the sub-metro", "office"], ["Officer inspects", "on foot", "when free"], ["Waste firm", "keeps its fixed", "weekly route"], ["Skip emptied,", "full or not"], ["Overflow is", "burned or washed", "into drains"]],
     [["days later"], ["no data,", "no priority"], ["paper or", "phone hand-off"], None, ["between visits"]], G=40)
d.save("/home/claude/diag/asis2")
