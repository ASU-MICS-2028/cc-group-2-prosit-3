"""Tiny SVG builder for AWS-reference-style architecture diagrams."""
import base64, html, os, re, subprocess
IC = "/tmp/icons/npm/package/icons"
FONT = "Inter, 'Helvetica Neue', Arial, sans-serif"
FS = float(os.environ.get("FS", "1"))
INK = "#232F3E"; LINE = "#545B64"; BADGE = "#1D6FB8"; MUTED = "#5F6B7A"

def _icon_uri(name):
    for sub in ("architecture-service", "resource", "architecture-group", "category"):
        p = f"{IC}/{sub}/{name}.svg"
        if os.path.exists(p):
            s = open(p, "rb").read()
            return "data:image/svg+xml;base64," + base64.b64encode(s).decode()
    raise FileNotFoundError(name)

GROUPS = {  # name: (stroke, fill, icon, dashed, text colour)
    "cloud":   ("#232F3E", "none", "AWSCloudlogo", False, "#232F3E"),
    "region":  ("#00A4A6", "none", "Region", True, "#00A4A6"),
    "vpc":     ("#8C4FFF", "none", "VirtualprivatecloudVPC", False, "#8C4FFF"),
    "public":  ("#7AA116", "#F2F6E8", "Publicsubnet", False, "#248814"),
    "private": ("#00A4A6", "#E6F6F7", "Privatesubnet", False, "#147EBA"),
    "az":      ("#00A4A6", "none", None, True, "#00A4A6"),
    "ec2":     ("#ED7100", "none", "EC2instancecontents", False, "#D45B07"),
    "sg":      ("#DD344C", "none", None, True, "#DD344C"),
    "grey":    ("#E9EBED", "#F2F3F3", None, False, "#232F3E"),
    "plain":   ("#AAB7B8", "none", None, True, "#5F6B7A"),
}

class D:
    def __init__(self, w, h):
        self.w, self.h, self.el = w, h, []
    def add(self, s): self.el.append(s)
    def text(self, x, y, s, size=13, weight=400, anchor="middle", fill=INK, italic=False):
        st = ' font-style="italic"' if italic else ''
        size = size * FS
        self.add(f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{st}>{html.escape(s)}</text>')
    def lines(self, x, y, ls, size=13, weight=400, anchor="middle", fill=INK, lh=None, italic=False):
        lh = (lh or size * 1.3) * FS
        for i, l in enumerate(ls):
            w = weight if i == 0 else 400
            f = fill if i == 0 else MUTED
            sz = size if i == 0 else size - 1.5
            self.text(x, y + i * lh, l, sz, w, anchor, f, italic)
    def group(self, x, y, w, h, kind, label="", sub=""):
        st, fi, ic, dash, tc = GROUPS[kind]
        da = ' stroke-dasharray="6 4"' if dash else ''
        sw = 1.5 if kind != "grey" else 0
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fi}" stroke="{st}" stroke-width="{sw}"{da}/>')
        tx = x + 10
        if ic:
            self.add(f'<image x="{x}" y="{y}" width="32" height="32" href="{_icon_uri(ic)}"/>')
            tx = x + 40
        if label:
            self.text(tx, y + 21, label, 13, 500 if kind != "grey" else 600, "start", tc)
            if sub:
                self.text(tx + len(label) * 8.2 * FS + 8, y + 21, sub, 12, 400, "start", MUTED)
    def icon(self, cx, cy, name, label=(), size=48, dashed=False, op=1, lpos="below"):
        o = f' opacity="{op}"' if op != 1 else ''
        self.add(f'<image x="{cx-size/2}" y="{cy-size/2}" width="{size}" height="{size}" href="{_icon_uri(name)}"{o}/>')
        if dashed:
            self.add(f'<rect x="{cx-size/2-5}" y="{cy-size/2-5}" width="{size+10}" height="{size+10}" fill="none" stroke="#879196" stroke-dasharray="4 3"/>')
        if label and lpos == "below":
            self.lines(cx, cy + size / 2 + 18, list(label), 12.5, 500)
        elif label:
            n = len(label); y0 = cy - (n - 1) * 8 + 4
            if lpos == "right": self.lines(cx + size / 2 + 10, y0, list(label), 12.5, 500, "start")
            else: self.lines(cx - size / 2 - 10, y0, list(label), 12.5, 500, "end")
    def arrow(self, pts, dashed=False, head=True, both=False, color=LINE, w=1.5):
        d = "M" + " L".join(f"{x},{y}" for x, y in pts)
        da = ' stroke-dasharray="5 4"' if dashed else ''
        me = ' marker-end="url(#ah)"' if head else ''
        ms = ' marker-start="url(#as)"' if both else ''
        self.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}"{da}{me}{ms}/>')
    def badge(self, x, y, n, r=11):
        self.add(f'<rect x="{x-r}" y="{y-r}" width="{2*r}" height="{2*r}" rx="3" fill="{BADGE}"/>')
        self.text(x, y + 4.6, str(n), 13, 700, "middle", "#FFFFFF")
    def label(self, x, y, s, anchor="middle", size=11.5, fill=MUTED, bg=True):
        if bg:
            w = len(s) * size * 0.52 + 8
            x0 = x - w / 2 if anchor == "middle" else (x - 4 if anchor == "start" else x - w + 4)
            self.add(f'<rect x="{x0}" y="{y-size+1}" width="{w}" height="{size+5}" fill="#FFFFFF"/>')
        self.text(x, y + 2, s, size, 400, anchor, fill)
    def svg(self):
        defs = (f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
                f'<path d="M0,1 L9,5 L0,9 z" fill="{LINE}"/></marker>'
                f'<marker id="as" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
                f'<path d="M10,1 L1,5 L10,9 z" fill="{LINE}"/></marker></defs>')
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}">'
                f'{defs}<rect width="{self.w}" height="{self.h}" fill="#FFFFFF"/>' + "".join(self.el) + "</svg>")
    def save(self, base, scale=2):
        base += os.environ.get("OUTSUF", "")
        open(base + ".svg", "w").write(self.svg())
        subprocess.run(["rsvg-convert", "-z", str(scale), base + ".svg", "-o", base + ".png"], check=True)

def steps(d, x, y, w, items, cols=2, size=12.5, lh=17, gap=10, chars=None):
    """Numbered step list like the AWS reference architecture side panel."""
    import textwrap
    colw = (w - (cols - 1) * 30) / cols
    chars = chars or int(colw / (size * 0.5))
    per = -(-len(items) // cols)
    for c in range(cols):
        yy = y
        for i, t in enumerate(items[c * per:(c + 1) * per]):
            n = c * per + i + 1
            xx = x + c * (colw + 30)
            d.badge(xx + 11, yy + 2, n)
            for j, l in enumerate(textwrap.wrap(t, chars)):
                d.text(xx + 30, yy + 6 + j * lh, l, size, 400, "start")
            yy += max(1, len(textwrap.wrap(t, chars))) * lh + gap

def chip(d, cx, cy, text, w=112, h=30, sub=None, fill="#FFFFFF", stroke="#AAB7B8", bold=False):
    d.add(f'<rect x="{cx-w/2}" y="{cy-h/2}" width="{w}" height="{h}" rx="4" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>')
    if sub:
        d.text(cx, cy - 2, text, 12, 600 if bold else 500, "middle")
        d.text(cx, cy + 12, sub, 10.5, 400, "middle", MUTED)
    else:
        d.text(cx, cy + 4.5, text, 12, 600 if bold else 500, "middle")
