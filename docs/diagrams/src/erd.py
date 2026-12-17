from awsd import *
import math
d = D(1360, 720)
CX = [20, 360, 700, 1040]; RY = [30, 250, 470]; W, H = 290, 175
COL = {"s": "#01A88D", "w": "#545B64", "m": "#ED7100", "a": "#DD344C"}
T = {
 "readings": (0, 0, "s", [("PK", "sensor_id", "FK"), ("PK", "ts"), ("", "value"), ("", "buffered")]),
 "sensors": (1, 0, "s", [("PK", "sensor_id"), ("FK", "zone_id"), ("FK", "gateway_id"), ("", "type, battery")]),
 "gateways": (2, 0, "s", [("PK", "gateway_id"), ("FK", "zone_id"), ("", "online, backlog"), ("", "storm_mode")]),
 "reports": (3, 0, "w", [("PK", "ref"), ("FK", "zone_id"), ("", "device_hash"), ("", "category, urgency")]),
 "collections": (0, 1, "w", [("PK", "id"), ("FK", "sensor_id"), ("FK", "task_id"), ("FK", "user_id")]),
 "zones": (1, 1, "s", [("PK", "zone_id"), ("", "name, kind"), ("", "outline (map)"), ("", "subscribers (count)")]),
 "flood_risk": (2, 1, "m", [("PK", "zone_id", "FK"), ("PK", "at"), ("PK", "model_version"), ("", "score, top_factors")]),
 "audit_log": (3, 1, "a", [("PK", "id"), ("", "subject, who, role"), ("", "action, detail"), ("", "append-only trigger")]),
 "tasks": (0, 2, "w", [("PK", "id"), ("FK", "zone_id"), ("FK", "suggestion_id"), ("", "sensor_ids, status")]),
 "suggestions": (1, 2, "w", [("PK", "id"), ("FK", "zone_id"), ("FK", "first_approver"), ("", "draft (en, tw, ga)")]),
 "alerts": (2, 2, "w", [("PK", "id"), ("FK", "suggestion_id"), ("FK", "acknowledged_by"), ("", "recipients (count)")]),
 "users": (3, 2, "a", [("PK", "user_id"), ("FK", "zone_id"), ("", "role, email"), ("", "password_hash")]),
}
for name, (c, r, k, rows) in T.items():
    x, y = CX[c], RY[r]
    d.add(f'<rect x="{x}" y="{y}" width="{W}" height="{H}" fill="#FFFFFF" stroke="#AAB7B8" stroke-width="1.2"/>')
    d.add(f'<rect x="{x}" y="{y}" width="{W}" height="36" fill="#F2F3F3" stroke="#AAB7B8" stroke-width="1.2"/>')
    d.add(f'<rect x="{x+14}" y="{y+13}" width="10" height="10" fill="{COL[k]}"/>')
    d.text(x + 32, y + 23.5, name, 14.5, 600, "start")
    for i, row in enumerate(rows):
        yy = y + 64 + i * 26
        if row[0]: d.text(x + 14, yy, row[0], 11, 700, "start", "#D45B07" if row[0] == "PK" else "#147EBA")
        d.text(x + 44, yy, row[1], 13, 400, "start")
        if len(row) > 2: d.text(x + 44 + len(row[1]) * 7.4 * FS + 8, yy, row[2], 11, 700, "start", "#147EBA")
C = "#545B64"
def end(p, q, kind):
    """draw cardinality marker at point p, line coming from q"""
    (x, y), (qx, qy) = p, q
    L = math.hypot(qx - x, qy - y); ux, uy = (qx - x) / L, (qy - y) / L; px, py = -uy, ux
    if kind == "many":
        b = (x + ux * 14, y + uy * 14)
        for s in (-1, 0, 1):
            d.add(f'<line x1="{b[0]}" y1="{b[1]}" x2="{x + px*8*s}" y2="{y + py*8*s}" stroke="{C}" stroke-width="1.4"/>')
        m = (x + ux * 18, y + uy * 18)
    else:
        m = (x + ux * 10, y + uy * 10)
    d.add(f'<line x1="{m[0]-px*8}" y1="{m[1]-py*8}" x2="{m[0]+px*8}" y2="{m[1]+py*8}" stroke="{C}" stroke-width="1.4"/>')
def rel(pts):  # first point = many end, last = one end
    d.arrow(pts, head=False, color=C, w=1.4)
    end(pts[0], pts[1], "many"); end(pts[-1], pts[-2], "one")
rel([(310, 90), (360, 90)])
rel([(650, 90), (700, 90)])
rel([(505, 205), (505, 250)])
rel([(700, 170), (680, 170), (680, 300), (650, 300)])
rel([(310, 290), (340, 290), (340, 170), (360, 170)])
rel([(165, 425), (165, 470)])
rel([(700, 360), (650, 360)])
rel([(505, 470), (505, 425)])
rel([(310, 560), (360, 560)])
rel([(700, 560), (650, 560)])
rel([(990, 560), (1040, 560)])
lx = 20; ly = 678
for k, t in [("s", "Sensors and zones"), ("w", "Workflow"), ("m", "ML"), ("a", "Accounts and audit")]:
    d.add(f'<rect x="{lx}" y="{ly-10}" width="10" height="10" fill="{COL[k]}"/>'); d.text(lx + 16, ly, t, 12.5, 400, "start"); lx += len(t) * 7 * FS + 40
d.text(lx + 10, ly, "Crow's foot = many rows, bar = one row", 12.5, 400, "start")
d.text(20, ly + 24, "Not shown: latest_readings, rejected_messages, ingest_metrics, sim_clock, bin_forecasts, air_forecasts, anomalies, models, weather_forecasts, password_tokens, email_outbox.", 11.5, 400, "start", MUTED)
d.save("/home/claude/diag/erd")
