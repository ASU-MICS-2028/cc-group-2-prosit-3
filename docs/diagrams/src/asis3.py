from slided import *
d = S(1400, 360)
def lane(y, ic, col, title, sub, steps, labels, G=46):
    d.rect(20, y, 1360, 160, H["mist"], r=12)
    d.circ_icon(58, y + 62, ic, col, r=20)
    d.text(40, y + 108, title, 15, 700); d.text(40, y + 128, sub, 12.5, 500, H["slate"])
    n = len(steps); W = (1150 - (n - 1) * G) / n; by = y + 58
    for i, t in enumerate(steps):
        x = 210 + i * (W + G); last = i == n - 1
        d.rect(x, by, W, 76, H["red"] if last else "#FFFFFF", r=10, stroke=None if last else H["line"], sw=1.2)
        y0 = by + 38 - (len(t) - 1) * 8.5 + 4.5
        for k, l in enumerate(t):
            d.text(x + W / 2, y0 + k * 17, l, 13, 600 if last else 500, "#FFFFFF" if last else H["ink"], "middle")
        if i < n - 1:
            d.arrow([(x + W + 6, by + 38), (x + W + G - 8, by + 38)])
            if labels[i]:
                t = labels[i]; w = len(t) * 7.2 + 20; cx = x + W + G / 2
                d.rect(cx - w / 2, by - 34, w, 22, H["red"], r=11)
                d.text(cx, by - 18.5, t, 11.5, 700, "#FFFFFF", "middle")
lane(10, "LuWaves", H["blue"], "Flooding today", "no early warning",
     [["Drains desilted on", "a yearly plan,", "not by risk"], ["Heavy rain;", "drains block"], ["Residents learn from", "neighbours, radio,", "social media"], ["NADMO and AMA", "respond after", "reports come in"], ["Damage, injuries,", "displacement"]],
     [None, "no early warning", "reactive", None])
lane(190, "LuTrash2", H["amber"], "Waste today", "complaint-driven",
     [["Resident or", "trader sees", "a full skip"], ["Phones or visits", "the sub-metro", "office"], ["Officer inspects", "on foot", "when free"], ["Waste firm", "keeps its fixed", "weekly route"], ["Skip emptied,", "full or not"], ["Overflow is", "burned or washed", "into drains"]],
     ["days later", "no data", "paper hand-off", None, "between visits"], G=40)
d.save("/home/claude/diag/asis3")
