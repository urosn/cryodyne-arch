"""Generator loga K1 (plan čipa rev B: 4×4 polja, memorija na dve ivice). Pokretanje: python3 gen_k1_logo.py assets/logo"""
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen

F = "/usr/share/fonts/opentype/inter/"
BLACK = TTFont(F + "InterDisplay-Black.otf")
BOLD = TTFont(F + "InterDisplay-Bold.otf")
MED = TTFont(F + "InterDisplay-Medium.otf")

INK = "#111111"
RED = "#E30613"
GREY = "#9A9A9A"


def text_path(font, text, size, x, y, tracking=0.0):
    """Vrati (d, širina). y je osnovna linija; tracking u em."""
    gs = font.getGlyphSet()
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm
    s = size / upm
    pen = SVGPathPen(gs)
    cx = 0.0
    names = [cmap[ord(c)] for c in text]
    kern = {}
    for i, n in enumerate(names):
        tp = TransformPen(pen, (s, 0, 0, -s, x + cx * s, y))
        gs[n].draw(tp)
        cx += gs[n].width + tracking * upm
    width = (cx - tracking * upm) * s
    return pen.getCommands(), width


def tm(x, y, size, color):
    d, w = text_path(MED, "TM", size, x, y)
    return f'<path d="{d}" fill="{color}"/>', w


def svg(w, h, body, bg=None):
    b = f'<rect width="{w}" height="{h}" fill="{bg}"/>' if bg else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
            f'{b}{body}</svg>')


# ---------- A: plan čipa (die) — 4×4 polja, memorija na dve ivice ----------
def die_icon(x, y, size, ink, accent, pad):
    g = []
    g.append(f'<rect x="{x}" y="{y}" width="{size}" height="{size}" fill="none" stroke="{ink}" stroke-width="{size*0.04}"/>')
    m = size * 0.20          # pojas za memoriju gore/dole
    sm = size * 0.13         # bočni pojas (PCIe levo, čip–čip desno)
    gx0, gy0 = x + sm, y + m
    gw, gh = size - 2 * sm, size - 2 * m
    gap = size * 0.035
    cw, ch = (gw - 3 * gap) / 4, (gh - 3 * gap) / 4
    for r in range(4):
        for c in range(4):
            g.append(f'<rect x="{gx0 + c*(cw+gap):.2f}" y="{gy0 + r*(ch+gap):.2f}" width="{cw:.2f}" height="{ch:.2f}" fill="{ink}"/>')
    # memorijski PHY: 4 bloka gore i 4 dole (crveno)
    bh = m * 0.38
    for c in range(4):
        bx = gx0 + c * (cw + gap)
        g.append(f'<rect x="{bx:.2f}" y="{y + (m - bh)/2 + size*0.01:.2f}" width="{cw:.2f}" height="{bh:.2f}" fill="{accent}"/>')
        g.append(f'<rect x="{bx:.2f}" y="{y + size - m + (m - bh)/2 - size*0.01:.2f}" width="{cw:.2f}" height="{bh:.2f}" fill="{accent}"/>')
    # bočni kontakti
    pw = sm * 0.32
    for i in range(2):
        py = gy0 + gh * (0.28 + 0.44 * i) - ch * 0.25
        g.append(f'<rect x="{x + (sm - pw)/2 + size*0.01:.2f}" y="{py:.2f}" width="{pw:.2f}" height="{ch*0.5:.2f}" fill="{pad}"/>')
        g.append(f'<rect x="{x + size - sm + (sm - pw)/2 - size*0.01:.2f}" y="{py:.2f}" width="{pw:.2f}" height="{ch*0.5:.2f}" fill="{pad}"/>')
    return "".join(g)


def concept_a(ink=INK, accent=RED, pad=GREY, bg=None, sub=INK):
    W, H = 720, 220
    body = die_icon(30, 30, 160, ink, accent, pad)
    d, w = text_path(BLACK, "K1", 150, 222, 168, tracking=-0.045)
    body += f'<path d="{d}" fill="{ink}"/>'
    # potpis CRYODYNE™ + opis
    sx = 222 + w + 34
    d2, w2 = text_path(BOLD, "CRYODYNE", 30, sx, 86, tracking=-0.02)
    body += f'<path d="{d2}" fill="{sub}"/>'
    t, _ = tm(sx + w2 + 3, 70, 11, sub)
    body += t
    d3, _ = text_path(MED, "AI ACCELERATOR", 17, sx, 124, tracking=0.08)
    body += f'<path d="{d3}" fill="{accent}"/>'
    d4, w4 = text_path(MED, "HYBRID SSM + ATTENTION", 17, sx, 152, tracking=0.08)
    body += f'<path d="{d4}" fill="{pad}"/>'
    W = int(sx + max(w2 + 30, w4) + 30)
    return svg(W, H, body, bg)


def icon_a(ink=INK, accent=RED, pad=GREY, bg=None):
    return svg(220, 220, die_icon(20, 20, 180, ink, accent, pad), bg)


# ---------- B: monogram od polja — K ispisan upaljenim poljima mreže 4×4 ----------
K_CELLS = {(0, 0), (1, 0), (2, 0), (3, 0), (1, 1), (2, 1), (0, 2), (3, 2)}  # K u kolonama 0–2; kolona 3 je „1“


def concept_b(ink=INK, accent=RED, off="#E4E4E4", bg=None, sub=INK, pad=GREY):
    W, H = 720, 220
    x, y, cs, gap = 30, 30, 37, 4.5
    body = ""
    for r in range(4):
        for c in range(4):
            on = (r, c) in K_CELLS
            col = accent if c == 3 else (ink if on else off)
            body += f'<rect x="{x + c*(cs+gap):.1f}" y="{y + r*(cs+gap):.1f}" width="{cs}" height="{cs}" fill="{col}"/>'
    x1 = x + 3 * (cs + gap)
    sx = x1 + cs + 40
    d, w = text_path(BLACK, "K1", 96, sx, 128, tracking=-0.045)
    body += f'<path d="{d}" fill="{ink}"/>'
    d2, w2 = text_path(BOLD, "CRYODYNE", 26, sx + 3, 176, tracking=-0.02)
    body += f'<path d="{d2}" fill="{sub}"/>'
    t, _ = tm(sx + 3 + w2 + 3, 162, 9.5, sub)
    body += t
    d3, _ = text_path(MED, "AI ACCELERATOR", 15, sx + w + 30, 88, tracking=0.08)
    body += f'<path d="{d3}" fill="{accent}"/>'
    d4, _ = text_path(MED, "4 × 4 TILES · 22 nm", 15, sx + w + 30, 114, tracking=0.08)
    body += f'<path d="{d4}" fill="{pad}"/>'
    return svg(W, H, body, bg)


# ---------- C: izmereni znak — jezik merenja (lenjir) iz novog stila ----------
def concept_c(ink=INK, accent=RED, pad=GREY, bg=None, sub=INK):
    W, H = 720, 220
    body = ""
    d, w = text_path(BLACK, "K1", 150, 40, 178, tracking=-0.045)
    body += f'<path d="{d}" fill="{ink}"/>'
    # lenjir iznad znaka
    x0, x1, yr = 40, 40 + w, 26
    body += f'<rect x="{x0}" y="{yr}" width="{w:.1f}" height="2" fill="{ink}"/>'
    n = 20
    for i in range(n + 1):
        tx = x0 + w * i / n
        hh = 12 if i % 5 == 0 else 6
        body += f'<rect x="{tx - 1:.1f}" y="{yr + 2}" width="2" height="{hh}" fill="{accent if i % 5 == 0 else ink}"/>'
    # kotna linija ispod
    yb = 196
    body += f'<rect x="{x0}" y="{yb}" width="{w:.1f}" height="1.6" fill="{pad}"/>'
    body += f'<rect x="{x0}" y="{yb - 6}" width="1.6" height="13" fill="{pad}"/><rect x="{x1 - 1.6:.1f}" y="{yb - 6}" width="1.6" height="13" fill="{pad}"/>'
    sx = 40 + w + 44
    body += f'<rect x="{sx - 22}" y="58" width="3" height="120" fill="{accent}"/>'
    d2, w2 = text_path(BOLD, "CRYODYNE", 30, sx, 92, tracking=-0.02)
    body += f'<path d="{d2}" fill="{sub}"/>'
    t, _ = tm(sx + w2 + 3, 76, 11, sub)
    body += t
    d3, _ = text_path(MED, "AI ACCELERATOR", 17, sx, 132, tracking=0.08)
    body += f'<path d="{d3}" fill="{accent}"/>'
    d4, _ = text_path(MED, "K1-22 DUO · 22 nm", 17, sx, 162, tracking=0.08)
    body += f'<path d="{d4}" fill="{pad}"/>'
    return svg(W, H, body, bg)


# ---------- pojednostavljena ikonica (favicon) — mreža 32 px, ivice na celim pikselima ----------
# Bez okvira i bočnih kontakata: 4 × 4 polja (4 px, razmak 2 px) i po jedna memorijska traka
# gore i dole. 3 + 2 + 22 + 2 + 3 = 32 px po visini, pa je slika oštra na 16/32/48 px.
def simple_rects(ink, accent):
    r = [f'<rect x="5" y="0" width="22" height="3" fill="{accent}"/>',
         f'<rect x="5" y="29" width="22" height="3" fill="{accent}"/>']
    for i in range(4):
        for j in range(4):
            r.append(f'<rect x="{5 + 6*j}" y="{5 + 6*i}" width="4" height="4" fill="{ink}"/>')
    return "".join(r)


# Za 16 px poseban raspored: polja 2 px, razmak 1 px, a srednji razmak 2 px (kao u rev B:
# redovi 0–1 uz gornju memoriju, redovi 2–3 uz donju). Trake od 1 px: 1+1+12+1+1 = 16.
def simple_rects16(ink, accent):
    pos = [2, 5, 9, 12]
    r = [f'<rect x="2" y="0" width="12" height="1" fill="{accent}"/>',
         f'<rect x="2" y="15" width="12" height="1" fill="{accent}"/>']
    for y in pos:
        for x in pos:
            r.append(f'<rect x="{x}" y="{y}" width="2" height="2" fill="{ink}"/>')
    return "".join(r)


def simple_icon16(ink=INK, accent=RED):
    return svg(16, 16, simple_rects16(ink, accent))


def simple_icon(ink=INK, accent=RED, bg=None):
    return svg(32, 32, simple_rects(ink, accent), bg)


def simple_icon_auto(light, dark):
    """Jedan SVG favicon koji sam menja boje po temi pregledača (prefers-color-scheme)."""
    body = (f'<style>.i{{fill:{light["ink"]}}}.a{{fill:{light["accent"]}}}'
            f'@media (prefers-color-scheme: dark){{.i{{fill:{dark["ink"]}}}.a{{fill:{dark["accent"]}}}}}</style>')
    body += simple_rects("X", "Y").replace('fill="X"', 'class="i"').replace('fill="Y"', 'class="a"')
    return svg(32, 32, body)


# Palete: crvena (SWISS) i plava („bluecollar“, ista kao na sajtu u plavoj varijanti)
PALETTES = {
    "": dict(light=dict(ink=INK, sub=INK, pad=GREY, accent=RED),
             dark=dict(ink="#F0F3F6", sub="#F0F3F6", pad="#7D8590", accent=RED)),
    "-blue": dict(light=dict(ink=INK, sub=INK, pad=GREY, accent="#2456A6"),
                  dark=dict(ink="#F0F3F6", sub="#F0F3F6", pad="#7D8590", accent="#6FA3F2")),
}

if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    for suf, p in PALETTES.items():
        for theme in ("light", "dark"):
            c = p[theme]
            open(f"{out}/k1-logo{suf}-{theme}.svg", "w").write(concept_a(**c))
            open(f"{out}/k1-icon{suf}-{theme}.svg", "w").write(
                icon_a(ink=c["ink"], accent=c["accent"], pad=c["pad"]))
            open(f"{out}/k1-favicon{suf}-{theme}.svg", "w").write(simple_icon(c["ink"], c["accent"]))
            open(f"{out}/k1-favicon16{suf}-{theme}.svg", "w").write(simple_icon16(c["ink"], c["accent"]))
        open(f"{out}/k1-favicon{suf}.svg", "w").write(simple_icon_auto(p["light"], p["dark"]))
