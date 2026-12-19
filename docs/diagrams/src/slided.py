"""SVG helpers matching the SmartCity Accra slide deck: Montserrat, mist cards, ink panels, circle icons."""
import base64, html, json, os, subprocess, textwrap
FONT = "Montserrat, sans-serif"
H = dict(ink="#111416", char="#1C2529", mist="#F1F4F3", line="#D9DFDE", slate="#6B7A80", red="#E5533D",
         green="#23A26D", amber="#EFA22F", blue="#3D86C6", teal="#0E7C78", white="#FFFFFF", soft="#B8C2C5")
LU = json.load(open(os.path.join(os.path.dirname(__file__), "lu.json")))
def icon_uri(name, color="#FFFFFF"):
    s = LU[name].replace("currentColor", color)
    if "xmlns" not in s: s = s.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    return "data:image/svg+xml;base64," + base64.b64encode(s.encode()).decode()
class S:
    def __init__(s, w, h): s.w, s.h, s.el = w, h, []
    def add(s, x): s.el.append(x)
    def text(s, x, y, t, size=14, weight=500, fill=H["ink"], anchor="start", ls=0):
        lsa = f' letter-spacing="{ls}"' if ls else ""
        s.add(f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{lsa}>{html.escape(t)}</text>')
    def wrap(s, x, y, t, chars, size=13, weight=400, fill=H["slate"], lh=None, anchor="start"):
        lh = lh or size * 1.35; ls = textwrap.wrap(t, chars)
        for i, l in enumerate(ls): s.text(x, y + i * lh, l, size, weight, fill, anchor)
        return len(ls)
    def kicker(s, x, y, t, color=H["red"], anchor="start"):
        s.text(x, y, t.upper(), 12, 700, color, anchor, ls=2)
    def rect(s, x, y, w, h, fill=H["mist"], r=12, stroke=None, sw=1.5, dash=False):
        st = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ''
        da = ' stroke-dasharray="6 5"' if dash else ''
        s.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"{st}{da}/>')
    def circ_icon(s, cx, cy, name, color, r=20):
        s.add(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{color}"/>')
        k = r * 1.05
        s.add(f'<image x="{cx-k/2}" y="{cy-k/2}" width="{k}" height="{k}" href="{icon_uri(name)}"/>')
    def card(s, x, y, w, h, title, body, icon=None, color=H["blue"], fill=H["mist"], chars=None, stroke=None, tsize=15):
        s.rect(x, y, w, h, fill, stroke=stroke)
        tx = x + 18
        if icon:
            s.circ_icon(x + 36, y + 36, icon, color); tx = x + 68
        s.text(tx, y + 32, title, tsize, 700)
        if body:
            s.wrap(tx, y + 54, body, chars or int((x + w - tx - 12) / 7.0), 12.5)
    def arrow(s, pts, color=H["slate"], dash=False, w=2, head=True):
        d = "M" + " L".join(f"{a},{b}" for a, b in pts)
        da = ' stroke-dasharray="6 5"' if dash else ''
        mk = f' marker-end="url(#h{color[1:]})"' if head else ''
        s.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linejoin="round"{da}{mk}/>')
        s._mk = getattr(s, "_mk", set()); s._mk.add(color)
    def svg(s):
        mks = "".join(f'<marker id="h{c[1:]}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path d="M0,0.5 L9,5 L0,9.5 z" fill="{c}"/></marker>' for c in getattr(s, "_mk", set()))
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {s.w} {s.h}" width="{s.w}" height="{s.h}"><defs>{mks}</defs><rect width="{s.w}" height="{s.h}" fill="#FFFFFF"/>' + "".join(s.el) + "</svg>"
    def save(s, base, scale=2):
        open(base + ".svg", "w").write(s.svg())
        subprocess.run(["rsvg-convert", "-z", str(scale), base + ".svg", "-o", base + ".png"], check=True)
