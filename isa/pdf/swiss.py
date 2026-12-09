# CRYODYNE red SWISS style library (shared by all project documents)
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.fonts import addMapping
from reportlab.lib.colors import HexColor, white, black
from reportlab.lib.units import mm, cm
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_RIGHT, TA_CENTER
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer, Table, TableStyle,
                                PageBreak, CondPageBreak, Flowable, KeepTogether)
import datetime

import os
FD = os.environ.get("CRYODYNE_FONTS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")) + os.sep
for n, f in [("In", "Inter-Regular"), ("InI", "Inter-Italic"), ("InM", "Inter-Medium"), ("InS", "Inter-SemiBold"),
             ("InB", "Inter-Bold"), ("InL", "Inter-Light"), ("InD", "InterDisplay-Bold"), ("InDS", "InterDisplay-SemiBold"),
             ("InDM", "InterDisplay-Medium")]:
    pdfmetrics.registerFont(TTFont(n, FD + f + ".ttf"))
addMapping("In", 0, 0, "In"); addMapping("In", 1, 0, "InB"); addMapping("In", 0, 1, "InI"); addMapping("In", 1, 1, "InB")
addMapping("InD", 0, 0, "InD"); addMapping("InD", 1, 0, "InD"); addMapping("InD", 0, 1, "InD"); addMapping("InD", 1, 1, "InD")

RED = HexColor("#E2231A"); INK = HexColor("#111111"); G1 = HexColor("#4A4A4A"); G2 = HexColor("#8C8C8C")
G3 = HexColor("#C8C8C8"); G4 = HexColor("#EDEDED"); G5 = HexColor("#F6F6F6"); REDL = HexColor("#FBE3E2")
RD = "#E2231A"

def red(t): return "<font color='%s'>%s</font>" % (RD, t)
def grey(t): return "<font color='#8C8C8C'>%s</font>" % t
CR = "C<font size='-1'>RYODYNE</font><super><font size='-3'>TM</font></super>"   # small caps in running text
CRB = "CRYODYNE<super>TM</super>"                                                      # capitals in headings

# ---------------------------------------------------------------- styles
def S(name, font="In", size=9.2, lead=None, color=INK, **kw):
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=lead or size * 1.42, textColor=color, **kw)
body = S("body", spaceAfter=5.2)
lead = S("lead", size=11.2, lead=16.2, spaceAfter=7)
small = S("small", size=7.8, lead=10.8, spaceAfter=3.5, color=G1)
note = S("note", font="InI", size=7.6, lead=10.6, spaceAfter=4, color=G1)
cell = S("cell", size=7.7, lead=10.2)
cellb = S("cellb", font="InS", size=7.7, lead=10.2)
cellh = S("cellh", font="InS", size=7.0, lead=9.2, color=G1)
cellr = S("cellr", size=7.7, lead=10.2, alignment=TA_RIGHT)
cellhr = S("cellhr", font="InS", size=7.0, lead=9.2, color=G1, alignment=TA_RIGHT)
h2 = S("h2", font="InS", size=10.2, lead=13.5, spaceBefore=7, spaceAfter=4)
h3 = S("h3", font="InS", size=8.4, lead=11, spaceBefore=4, spaceAfter=2.5, color=G1)
bul = S("bul", leftIndent=10, bulletIndent=0, spaceAfter=3.2)
ctitle = S("ctitle", font="InD", size=34, lead=38, spaceAfter=8)
csub = S("csub", font="InDM", size=15, lead=20, color=G1, spaceAfter=6)
cmeta = S("cmeta", size=8.2, lead=12, color=G1)
sech = S("sech", font="InD", size=19, lead=23, spaceAfter=0)

def P(t, st=body): return Paragraph(t, st)
def B(items, st=bul, mark="—"):
    return [Paragraph(i, st, bulletText=mark) for i in items]

# ---------------------------------------------------------------- page furniture
class Doc(BaseDocTemplate):
    def __init__(self, path, title, kind, date="19 November 2026", version="Version 1", conf="Confidential",
                 pagesize=A4, **kw):
        self.ptitle, self.kind, self.date, self.version, self.conf = title, kind, date, version, conf
        W, H = pagesize
        BaseDocTemplate.__init__(self, path, pagesize=pagesize, leftMargin=22 * mm, rightMargin=18 * mm,
                                 topMargin=24 * mm, bottomMargin=20 * mm, title=title + " - " + kind,
                                 author="CRYODYNE", **kw)
        fr = Frame(self.leftMargin, self.bottomMargin, W - self.leftMargin - self.rightMargin,
                   H - self.topMargin - self.bottomMargin, id="f", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        self.addPageTemplates([PageTemplate(id="p", frames=[fr], onPage=self.furniture)])
        self.cw = W - self.leftMargin - self.rightMargin

    def furniture(self, c, d):
        W, H = d.pagesize
        c.saveState()
        x0, x1 = d.leftMargin, W - d.rightMargin
        y = H - 13 * mm
        logo(c, x0, y, 9.5)
        c.setFont("In", 7); c.setFillColor(G1)
        c.drawRightString(x1, y, "%s  ·  %s" % (self.ptitle, self.kind))
        c.setStrokeColor(INK); c.setLineWidth(0.6); c.line(x0, y - 3.2 * mm, x1, y - 3.2 * mm)
        c.setFillColor(RED); c.rect(x0, y - 3.2 * mm - 0.4, 14 * mm, 1.6, stroke=0, fill=1)
        yf = 11 * mm
        c.setStrokeColor(G3); c.setLineWidth(0.4); c.line(x0, yf + 4.2 * mm, x1, yf + 4.2 * mm)
        c.setFont("In", 6.8); c.setFillColor(G1)
        c.drawString(x0, yf, "%s  ·  %s  ·  %s  ·  contact@cryodyne.si" % (self.conf, self.version, self.date))
        c.setFont("InS", 7.5); c.setFillColor(INK); c.drawRightString(x1, yf, "%d" % d.page)
        c.restoreState()

def logo(c, x, y, size, color=INK, tm=True):
    """CRYODYNE wordmark: InterDisplay Bold, tight kerning, TM in superscript of the same font."""
    c.saveState(); c.setFillColor(color)
    t = c.beginText(x, y); t.setFont("InD", size); t.setCharSpace(-0.045 * size); t.textOut("CRYODYNE"); c.drawText(t)
    w = pdfmetrics.stringWidth("CRYODYNE", "InD", size) - 0.045 * size * 7
    if tm:
        c.setFont("InD", size * 0.36); c.drawString(x + w + size * 0.06, y + size * 0.5, "TM")
    c.restoreState()
    return w

# ---------------------------------------------------------------- flowables
class Rule(Flowable):
    def __init__(self, w=None, color=INK, lw=0.6, accent=True, space=(2, 6)):
        Flowable.__init__(self); self.w, self.color, self.lw, self.accent, self.sp = w, color, lw, accent, space
    def wrap(self, aw, ah):
        self.aw = self.w or aw; return self.aw, self.sp[0] + self.sp[1]
    def draw(self):
        c = self.canv; y = self.sp[1]
        c.setStrokeColor(self.color); c.setLineWidth(self.lw); c.line(0, y, self.aw, y)
        if self.accent: c.setFillColor(RED); c.rect(0, y - 0.4, 10 * mm, 1.8, stroke=0, fill=1)

class SecHead(Flowable):
    """Swiss section head: number in red, title in display weight, rule above."""
    def __init__(self, num, title, sub=None, color=None):
        Flowable.__init__(self); self.num, self.title, self.sub, self.col = num, title, sub, color
    def wrap(self, aw, ah):
        self.aw = aw; self.h = 16 * mm if not self.sub else 21 * mm; return aw, self.h
    def draw(self):
        c = self.canv; h = self.h
        c.setStrokeColor(INK); c.setLineWidth(0.8); c.line(0, h - 1, self.aw, h - 1)
        c.setFillColor(RED); c.rect(0, h - 1.9, 10 * mm, 2.2, stroke=0, fill=1)
        c.setFont("InD", 19); c.setFillColor(RED); c.drawString(0, h - 10 * mm, self.num)
        c.setFillColor(self.col or INK); c.drawString(16 * mm, h - 10 * mm, self.title)
        if self.sub:
            c.setFont("In", 8.5); c.setFillColor(G1); c.drawString(16 * mm, h - 15.5 * mm, self.sub)

def SEC(num, title, sub=None, need=70 * mm, color=None):
    return [CondPageBreak(need), SecHead(num, title, sub, color), Spacer(1, 3)]

class Figures(Flowable):
    """Row of key figures: big number + caption, first can be red."""
    def __init__(self, items, accent=(0,), size=26):
        Flowable.__init__(self); self.items, self.acc, self.size = items, accent, size
    def wrap(self, aw, ah):
        self.aw = aw; return aw, self.size * 1.0 + 26
    def draw(self):
        c = self.canv; n = len(self.items); w = self.aw / n; top = self.size + 24
        for i, (num, cap) in enumerate(self.items):
            x = i * w
            c.setStrokeColor(RED if i in self.acc else INK); c.setLineWidth(1.4 if i in self.acc else 0.6)
            c.line(x, top, x + w - 8, top)
            c.setFont("InD", self.size); c.setFillColor(RED if i in self.acc else INK)
            c.drawString(x, top - self.size - 1, num)
            c.setFont("In", 7.3); c.setFillColor(G1)
            for k, ln in enumerate(cap.split("\n")):
                c.drawString(x, top - self.size - 11 - k * 9, ln)

def T(rows, widths=None, align=None, full=True, bold_last=False, header=True, hl_rows=(), zebra=False,
      fs=None, red_rows=()):
    """Swiss table: hairlines, bold header, numbers right-aligned."""
    n = len(rows[0])
    align = align or ["l"] * n
    out = []
    for ri, r in enumerate(rows):
        rr = []
        for ci, v in enumerate(r):
            if isinstance(v, Flowable): rr.append(v); continue
            v = "" if v is None else str(v)
            if ri == 0 and header: st = cellhr if align[ci] == "r" else cellh
            elif bold_last and ri == len(rows) - 1: st = ParagraphStyle("x", parent=cellb, alignment=TA_RIGHT if align[ci] == "r" else TA_LEFT)
            else: st = cellr if align[ci] == "r" else cell
            if fs: st = ParagraphStyle("f", parent=st, fontSize=fs, leading=fs * 1.32)
            if ri in red_rows and ri != 0: v = red(v)
            rr.append(Paragraph(v, st))
        out.append(rr)
    cw = [w * cm for w in widths] if widths else None
    t = Table(out, colWidths=cw, repeatRows=1 if header else 0, hAlign="LEFT")
    stl = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
           ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 3.2),
           ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2), ("LINEBELOW", (0, 1), (-1, -1), 0.3, G3)]
    if header: stl += [("LINEABOVE", (0, 0), (-1, 0), 0.8, INK), ("LINEBELOW", (0, 0), (-1, 0), 0.5, INK)]
    else: stl += [("LINEABOVE", (0, 0), (-1, 0), 0.8, INK)]
    if bold_last: stl += [("LINEABOVE", (0, -1), (-1, -1), 0.6, INK)]
    for r in hl_rows: stl += [("BACKGROUND", (0, r), (-1, r), REDL)]
    if zebra:
        for r in range(1, len(rows), 2): stl += [("BACKGROUND", (0, r), (-1, r), G5)]
    t.setStyle(TableStyle(stl)); t.spaceAfter = 7
    if widths and full:
        pass
    return t

class Ladder(Flowable):
    """Funding ladder: columns per round, height ~ log amount; first round red."""
    def __init__(self, rounds, h=58 * mm, indicative_from=None):
        Flowable.__init__(self); self.r, self.h, self.ind = rounds, h, indicative_from
    def wrap(self, aw, ah):
        self.aw = aw; return aw, self.h
    def draw(self):
        import math
        c = self.canv; n = len(self.r); w = self.aw / n; base = 22 * mm; top = self.h - 4
        mx = max(math.log10(max(x[2], 0.1) * 10) for x in self.r)
        c.setStrokeColor(INK); c.setLineWidth(0.6); c.line(0, base, self.aw, base)
        for i, (name, when, amt, label, what) in enumerate(self.r):
            x = i * w + 2; bw = w - 10
            hh = (top - base - 14) * math.log10(max(amt, 0.1) * 10) / mx
            ind = self.ind is not None and i >= self.ind
            col = RED if i == 0 else (G3 if ind else INK)
            c.setFillColor(col); c.rect(x, base, bw, hh, stroke=0, fill=1)
            c.setFont("InD", 11); c.setFillColor(RED if i == 0 else INK)
            c.drawString(x, base + hh + 3, label)
            c.setFont("InS", 8); c.setFillColor(INK); c.drawString(x, base - 10, name)
            c.setFont("In", 7); c.setFillColor(G1); c.drawString(x, base - 19, when)
            yy = base - 28
            for ln in what.split("\n"):
                c.drawString(x, yy, ln); yy -= 8.5

# ---------------------------------------------------------------- gantt flowable (page-sized excerpt)
class Gantt(Flowable):
    """tasks: dicts with id,name,s,e,stream,crit,ms(bool),seg. Months 1-based inclusive."""
    def __init__(self, tasks, m0, m1, gates=(), rounds=(), namew=62 * mm, rh=10.5, title=None, step=None, streams=None, fz=6.4):
        Flowable.__init__(self)
        self.t, self.m0, self.m1, self.g, self.rd, self.nw, self.rh = tasks, m0, m1, gates, rounds, namew, rh
        self.fz0 = fz; self.step = step or (1 if m1 - m0 < 16 else (3 if m1 - m0 < 40 else 6)); self.streams = streams
    def wrap(self, aw, ah):
        self.aw = aw
        rows = len(self.t) + (len(set(x["stream"] for x in self.t)) if self.streams else 0)
        self.h = 24 + rows * self.rh + 6; return aw, self.h
    def draw(self):
        c = self.canv; nw = self.nw; gx = nw + 14; gw = self.aw - gx; months = self.m1 - self.m0 + 1
        mw = gw / months; top = self.h - 22
        def X(m): return gx + (m - self.m0) * mw
        # month scale
        c.setFont("In", 6); c.setFillColor(G1)
        for m in range(self.m0, self.m1 + 1):
            if (m - self.m0) % self.step == 0 or m == self.m0:
                c.drawString(X(m) + 1, top + 4, "M%d" % m)
                c.setStrokeColor(G4); c.setLineWidth(0.3); c.line(X(m), 4, X(m), top + 2)
        c.setStrokeColor(INK); c.setLineWidth(0.6); c.line(0, top + 1, self.aw, top + 1)
        y = top - self.rh; last = None; fz = min(self.fz0, self.rh * 0.86)
        for tk in self.t:
            if self.streams and tk["stream"] != last:
                last = tk["stream"]
                c.setFont("InS", fz); c.setFillColor(RED); c.drawString(0, y + 1.6, self.streams.get(last, last).upper())
                c.setStrokeColor(G3); c.setLineWidth(0.3); c.line(0, y + 1, self.aw, y + 1)
                y -= self.rh
            col = RED if tk.get("crit") else (G2 if tk.get("seg") == "S" and False else INK)
            c.setFont("InS" if tk.get("crit") else "InM", fz); c.setFillColor(RED if tk.get("crit") else INK)
            c.drawString(0, y + 0.25 * self.rh, tk["id"])
            c.setFont("In", fz); c.setFillColor(INK)
            nm = tk["name"]
            while pdfmetrics.stringWidth(nm, "In", fz) > nw - 20 and len(nm) > 4: nm = nm[:-2]
            if nm != tk["name"]: nm = nm.rstrip() + "…"
            c.drawString(fz * 3, y + 0.25 * self.rh, nm)
            s, e = max(tk["s"], self.m0), min(tk["e"], self.m1)
            if tk.get("ms"):
                xm = X(tk["e"]) + mw; c.setFillColor(RED if tk.get("crit") else INK)
                p = c.beginPath(); r = min(3.2, self.rh * 0.36); cy = y + self.rh * 0.45
                p.moveTo(xm, cy + r); p.lineTo(xm + r, cy); p.lineTo(xm, cy - r); p.lineTo(xm - r, cy); p.close()
                c.drawPath(p, stroke=0, fill=1)
            elif s <= e:
                bc = RED if tk.get("crit") else (G1 if tk.get("seg") == "S" else INK)
                if tk.get("ind"): bc = G3
                c.setFillColor(bc)
                c.rect(X(s) + 0.6, y + self.rh * 0.15, (e - s + 1) * mw - 1.2, self.rh * 0.6, stroke=0, fill=1)
                if tk.get("seg") == "S":
                    c.setStrokeColor(white); c.setLineWidth(0.5)
                    xx = X(s) + 2
                    while xx < X(e) + mw - 2:
                        c.line(xx, y + self.rh * 0.15, xx + 3, y + self.rh * 0.75); xx += 4
            c.setStrokeColor(G4); c.setLineWidth(0.25); c.line(gx, y, self.aw, y)
            y -= self.rh
        placed = []
        for (gn, gm) in sorted(self.g, key=lambda g: g[1]):
            if self.m0 <= gm <= self.m1:
                xg = X(gm) + mw; c.setStrokeColor(RED); c.setLineWidth(0.7); c.setDash(2, 1.5)
                c.line(xg, y + self.rh, xg, top + 1); c.setDash()
                wl = pdfmetrics.stringWidth(gn, "InS", 6.2)
                lvl = 0
                while any(l == lvl and abs(px - xg) < (pw + wl) / 2 + 3 for px, pw, l in placed): lvl += 1
                placed.append((xg, wl, lvl))
                c.setFont("InS", 6.2); c.setFillColor(RED); c.drawCentredString(xg, top + 10.5 + lvl * 7.5, gn)

def legend_line(items):
    return P("  ".join("<font color='%s'>■</font> %s" % (col, t) for col, t in items), small)
