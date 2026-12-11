"""Crteži za PDF o ISA Xcry na srpskom (0.3.5), iz drawings_en.py; crtaju se direktno u ReportLab-u, u švajcarskom stilu."""
from reportlab.platypus import Flowable
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import white
from swiss import RED, INK, G1, G2, G3, G4, G5, REDL

pdfmetrics.registerFont(TTFont("Mono", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"))
pdfmetrics.registerFont(TTFont("DV", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))


def sw(t, f, s):
    return pdfmetrics.stringWidth(t, f, s)


class Fig(Flowable):
    """Osnova: crtez zadate visine (mm) + potpis ispod."""
    H = 60

    def __init__(self, caption=None, h=None):
        Flowable.__init__(self)
        self.caption = caption
        self.hh = (h or self.H) * mm

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, self.hh + (14 if self.caption else 4)

    def draw(self):
        c = self.canv
        c.saveState()
        c.translate(0, 14 if self.caption else 4)
        self.paint(c, self.aw, self.hh)
        c.restoreState()
        if self.caption:
            c.setFont("InS", 7.2); c.setFillColor(RED); c.drawString(0, 3, self.caption[0])
            c.setFont("In", 7.2); c.setFillColor(G1); c.drawString(sw(self.caption[0], "InS", 7.2) + 5, 3, self.caption[1])

    # pomocne
    def box(self, c, x, y, w, h, fill=None, stroke=INK, lw=0.6):
        c.setLineWidth(lw); c.setStrokeColor(stroke)
        if fill is not None:
            c.setFillColor(fill); c.rect(x, y, w, h, stroke=1, fill=1)
        else:
            c.rect(x, y, w, h, stroke=1, fill=0)

    def text(self, c, x, y, t, f="In", s=7.5, col=INK, anchor="l"):
        c.setFont(f, s); c.setFillColor(col)
        if anchor == "c":
            c.drawCentredString(x, y, t)
        elif anchor == "r":
            c.drawRightString(x, y, t)
        else:
            c.drawString(x, y, t)

    def arrow(self, c, x0, y0, x1, y1, col=INK, lw=0.6, head=3.2):
        import math
        c.setStrokeColor(col); c.setLineWidth(lw); c.line(x0, y0, x1, y1)
        a = math.atan2(y1 - y0, x1 - x0)
        p = c.beginPath(); p.moveTo(x1, y1)
        p.lineTo(x1 - head * math.cos(a - 0.4), y1 - head * math.sin(a - 0.4))
        p.lineTo(x1 - head * math.cos(a + 0.4), y1 - head * math.sin(a + 0.4)); p.close()
        c.setFillColor(col); c.drawPath(p, stroke=0, fill=1)


# ------------------------------------------------------------------ 1. cip i polje
class ChipTile(Fig):
    H = 92

    def paint(self, c, W, H):
        # cip
        cw, ch = 62 * mm, 66 * mm
        x0, y0 = 0, H - ch
        self.box(c, x0, y0, cw, ch, lw=0.9)
        self.text(c, x0 + 4, H - 9, "Čip K1-22rD-48", "InS", 8.5)
        self.text(c, x0 + 4, H - 18, "24 polja, mreža 6 × 4 (32 na 14 nm)", "In", 7, G1)
        cs, g = 8.2 * mm, 1.4 * mm
        gx, gy = x0 + 4 * mm, y0 + 5 * mm
        for col in range(6):
            for r in range(4):
                hl = col == 5 and r == 3
                self.box(c, gx + col * (cs + g), gy + r * (cs + g), cs, cs, fill=RED if hl else None,
                         stroke=RED if hl else INK, lw=0.5)
                if hl:
                    self.text(c, gx + col * (cs + g) + cs / 2, gy + r * (cs + g) + cs / 2 - 2.5, "23", "InS", 6.5, white, "c")
        # spolja
        self.box(c, x0, 2 * mm, 29 * mm, 12 * mm); self.text(c, x0 + 3, 2 * mm + 7 * mm, "Domaćin", "InS", 7.5)
        self.text(c, x0 + 3, 2 * mm + 2.8 * mm, "PCIe 4.0 x16", "In", 6.6, G1)
        self.box(c, x0 + 33 * mm, 2 * mm, 29 * mm, 12 * mm); self.text(c, x0 + 36 * mm, 2 * mm + 7 * mm, "LPDDR5X", "InS", 7.5)
        self.text(c, x0 + 36 * mm, 2 * mm + 2.8 * mm, "64 GB, 1024 bita", "In", 6.6, G1)
        c.setStrokeColor(INK); c.setLineWidth(0.6)
        c.line(x0 + 14 * mm, 14 * mm, x0 + 14 * mm, y0); c.line(x0 + 47 * mm, 14 * mm, x0 + 47 * mm, y0)
        # polje uvecano
        tx = 74 * mm; tw = W - tx
        self.box(c, tx, 0, tw, H, stroke=RED, lw=1.1)
        hx = gx + 5 * (cs + g) + cs; hy = gy + 3 * (cs + g)
        c.setStrokeColor(RED); c.setLineWidth(0.5); c.setDash(2, 2)
        c.line(hx, hy + cs, tx, H); c.line(hx, hy, tx, 0); c.setDash()
        self.text(c, tx + 4, H - 9, "Jedno polje", "InS", 8.5)
        # jezgro
        kx, ky, kw, kh = tx + 4 * mm, 30 * mm, 27 * mm, H - 30 * mm - 14 * mm
        self.box(c, kx, ky, kw, kh, fill=REDL, stroke=RED, lw=1)
        for i, (t, f) in enumerate([("RISC-V jezgro", "InS"), ("RV32IMAF", "In"), ("+ Zicsr + Xcry", "In"), ("", "In"),
                                    ("izdaje naloge", "In"), ("u redove jedinica", "In"), ("i čeka samo", "In"),
                                    ("na semaforu", "In")]):
            self.text(c, kx + kw / 2, ky + kh - 9 - i * 9, t, f, 7, INK if i < 3 else G1, "c")
        units = [("MX0 · sistolički niz 64×64", "FP8 / MXFP4 / NVFP4, FP32 akumulacija"),
                 ("MX1 · sistolički niz 64×64", "drugi niz, sopstveni red naloga"),
                 ("VPU · 64 × FP32", "norme, kvantizacija, top-k, poređenje"),
                 ("STU · jedinica stanja", "STU.GDN (async), Mamba-2"),
                 ("DMA · prenosi i NoC", "2D, gather/scatter, slanje poljima i čipovima")]
        ux = kx + kw + 9 * mm; uw = tx + tw - 4 * mm - ux; uh = (kh - 4 * 2 * mm) / 5
        for i, (a, b) in enumerate(units):
            uy = ky + kh - (i + 1) * uh - i * 2 * mm
            self.box(c, ux, uy, uw, uh)
            self.text(c, ux + 3, uy + uh - 8.5, a, "InS", 7.3)
            self.text(c, ux + 3, uy + 3.2, b, "In", 6.5, G1)
            self.arrow(c, kx + kw, uy + uh / 2, ux, uy + uh / 2)
        # SRAM i NoC
        sy = 15 * mm
        self.box(c, kx, sy, tx + tw - 4 * mm - kx, 11 * mm, fill=G5)
        self.text(c, kx + (tx + tw - 4 * mm - kx) / 2, sy + 6 * mm, "SRAM 2,5 MB, 32 banke (scratchpad)", "InS", 7.5, INK, "c")
        self.text(c, kx + (tx + tw - 4 * mm - kx) / 2, sy + 2.3 * mm, "zajednički za sve jedinice · bez keša podataka", "In", 6.5, G1, "c")
        self.box(c, kx, 3 * mm, tx + tw - 4 * mm - kx, 9 * mm)
        self.text(c, kx + (tx + tw - 4 * mm - kx) / 2, 6.3 * mm, "Ruter mreže na čipu → susedna polja", "InS", 7.2, INK, "c")
        c.setStrokeColor(INK); c.line(kx + kw / 2, ky, kx + kw / 2, sy + 11 * mm)
        c.line(ux + uw / 2, ky + 0.5, ux + uw / 2, sy + 11 * mm)
        c.line(kx + 20 * mm, sy, kx + 20 * mm, 12 * mm)


# ------------------------------------------------------------------ 2. sistolicki niz
class Systolic(Fig):
    H = 74

    def paint(self, c, W, H):
        n = 6; cs = 7.5 * mm; ox = 46 * mm; oy = 20 * mm
        self.text(c, ox, H - 6, "Težine ostaju u ćelijama (weight-stationary)", "InS", 7.6)
        for i in range(n):
            for j in range(n):
                x = ox + j * cs; y = oy + (n - 1 - i) * cs
                self.box(c, x, y, cs - 1.2, cs - 1.2, fill=G5 if (i + j) % 2 else None, lw=0.4)
                self.text(c, x + (cs - 1.2) / 2, y + 2.6 * mm, "w", "InI", 6.2, G1, "c")
        self.text(c, ox + n * cs / 2, oy + n * cs + 3, "64 × 64 ćelije (prikazano 6 × 6)", "In", 6.6, G1, "c")
        # aktivacije ulaze sleva
        for i in range(n):
            y = oy + (n - 1 - i) * cs + (cs - 1.2) / 2
            self.arrow(c, ox - 11 * mm, y, ox - 1.5, y, RED if i == 0 else INK, 0.6)
        self.text(c, 0, oy + n * cs - 6, "aktivacije A", "InS", 7.2, RED)
        self.text(c, 0, oy + n * cs - 15, "M redova ulazi", "In", 6.4, G1)
        self.text(c, 0, oy + n * cs - 23, "red po red,", "In", 6.4, G1)
        self.text(c, 0, oy + n * cs - 31, "pomereno za 1 takt", "In", 6.4, G1)
        # parcijalne sume nanize
        for j in range(n):
            x = ox + j * cs + (cs - 1.2) / 2
            self.arrow(c, x, oy - 1, x, oy - 7 * mm)
        self.box(c, ox - 8 * mm, oy - 16 * mm, n * cs + 15 * mm, 8 * mm, fill=REDL, stroke=RED)
        self.text(c, ox - 8 * mm + (n * cs + 15 * mm) / 2, oy - 16 * mm + 3 * mm, "akumulatori acc0 / acc1: 256 × 64 × FP32 · port za pražnjenje: MX.ST, MX.RSCALE", "InS", 6.8, INK, "c")
        # senka
        sx = ox + n * cs + 14 * mm
        self.box(c, sx, oy + 2 * cs, 30 * mm, 2 * cs, fill=G5)
        self.text(c, sx + 15 * mm, oy + 3 * cs + 2, "težine u senci", "InS", 7.2, INK, "c")
        self.text(c, sx + 15 * mm, oy + 3 * cs - 7, "puni ih MX.LDW (64 takta)", "In", 6.4, G1, "c")
        self.text(c, sx + 15 * mm, oy + 2 * cs + 4, "dok niz računa", "In", 6.4, G1, "c")
        self.arrow(c, sx, oy + 3 * cs, ox + n * cs + 1, oy + 3 * cs, RED)
        self.text(c, sx - 3, oy + 3 * cs + 4, "MX.SWAP", "InS", 6.6, RED, "r")
        tx = sx; ty = oy - 6 * mm
        for k, t in enumerate(["0.3: MX.MM drži ulaz M taktova;", "rezultati stižu posle M + 127. Uzastopni",
                               "MX.MM sa M = 256 pune niz 100 %."]):
            self.text(c, tx, ty - k * 9, t, "InS" if k == 0 else "In", 6.8, INK if k == 0 else G1)


# ------------------------------------------------------------------ 3. blok FP4
class FP4Block(Fig):
    H = 42

    def paint(self, c, W, H):
        def row(y, title, n, sname, sbits, note):
            self.text(c, 0, y + 15, title, "InS", 7.6)
            self.text(c, 0, y + 6, note, "In", 6.6, G1)
            x0 = 48 * mm; ew = (W - x0 - 22 * mm) / n
            for i in range(n):
                self.box(c, x0 + i * ew, y, ew - 0.6, 9, fill=G5 if (i // 2) % 2 else None, lw=0.4)
            self.text(c, x0, y - 7, f"{n} E2M1 elemenata od 4 bita = {n // 2} bajtova", "In", 6.4, G1)
            sx = W - 19 * mm
            self.box(c, sx, y, 19 * mm, 9, fill=REDL, stroke=RED)
            self.text(c, sx + 9.5 * mm, y + 2.8, sname, "InS", 6.8, INK, "c")
            self.text(c, sx + 9.5 * mm, y - 7, sbits, "In", 6.4, G1, "c")
        row(H - 20, "NVFP4", 16, "FP8 skala", "1 bajt", "blok 16, skala E4M3")
        row(H - 20 - 20 * mm, "MXFP4 (OCP MX)", 32, "skala E8M0", "1 bajt = 2^k", "blok 32, skala stepen dvojke")


# ------------------------------------------------------------------ 4/5. bitska polja
class BitFields(Fig):
    """rows: [(naslov, [(ime, bita, akcenat), ...])], ukupno bita po redu."""

    def __init__(self, rows, total, caption=None, h=None, msb_first=True):
        self.rows, self.total, self.msb = rows, total, msb_first
        Fig.__init__(self, caption, h or (14 + 17 * len(rows)))

    def paint(self, c, W, H):
        x0 = 30 * mm; bw = (W - x0) / self.total
        for k, (title, fields) in enumerate(self.rows):
            y = H - 18 - k * 17 * mm
            self.text(c, 0, y + 4, title, "InS", 7.6)
            bit = self.total
            x = x0
            for name, nb, acc in fields:
                w = nb * bw
                self.box(c, x, y, w, 10, fill=REDL if acc else None, stroke=RED if acc else INK, lw=0.7 if acc else 0.5)
                f, s = ("InS", 6.6)
                lab = name if sw(name, f, s) < w - 2 else (name[:max(1, int(w / 4))] if w > 6 else "")
                self.text(c, x + w / 2, y + 3.2, lab, f, s, INK, "c")
                if nb >= 5 or bit == self.total:
                    self.text(c, x + 1, y + 13, str(bit - 1), "In", 5.4, G2)
                if nb >= 8:
                    self.text(c, x + w - 1, y + 13, str(bit - nb), "In", 5.4, G2, "r")
                bit -= nb
                x += w


# ------------------------------------------------------------------ 6. tok jednog naloga
class Lifecycle(Fig):
    H = 60

    def paint(self, c, W, H):
        lanes = ["Jezgro", "Red DMA", "Red MX0", "Semafor sem1"]
        x0 = 26 * mm; lw = W - x0; lh = 10.5 * mm; top = H - 4
        for i, n in enumerate(lanes):
            y = top - (i + 1) * lh
            self.text(c, 0, y + lh / 2 - 2, n, "InS", 7.3)
            c.setStrokeColor(G3); c.setLineWidth(0.3); c.line(x0, y, W, y)
        def X(t): return x0 + t * lw / 100
        def bar(lane, t0, t1, fill, label, col=INK, stroke=None):
            y = top - (lane + 1) * lh + 2.5
            self.box(c, X(t0), y, X(t1) - X(t0), lh - 5, fill=fill, stroke=stroke or fill, lw=0.5)
            self.text(c, (X(t0) + X(t1)) / 2, y + (lh - 5) / 2 - 2.3, label, "InS", 6.3, col, "c")
        bar(0, 0, 13, INK, "DMA.2D s=1", white)
        bar(0, 14, 27, INK, "MX0.MM w=1", white)
        bar(0, 28, 100, G4, "jezgro ne čeka: sledeći blok, TD.ADV, novi nalozi ...")
        bar(1, 13, 46, G2, "DMA prenosi blok", white)
        bar(2, 27, 47, white, "čeka sem1 > 0", INK, INK)
        bar(2, 47, 92, RED, "MX0.MM računa (M + 127 taktova)", white)
        y = top - 4 * lh + 2.5
        for t0, t1, v in ((0, 46, "0"), (46, 47, ""), (47, 100, "0")):
            pass
        self.box(c, X(0), y, X(46) - X(0), lh - 5, fill=G5, stroke=G5)
        self.text(c, X(23), y + 2.6, "0", "InS", 6.6, G1, "c")
        self.box(c, X(46), y, X(47) - X(46) + 0.8, lh - 5, fill=RED, stroke=RED)
        self.box(c, X(47.6), y, X(100) - X(47.6), lh - 5, fill=G5, stroke=G5)
        self.text(c, X(74), y + 2.6, "0", "InS", 6.6, G1, "c")
        self.text(c, X(46) - 2, y - 8, "DMA gotov: sem1 = 1 (V)", "In", 6.2, RED, "r")
        self.text(c, X(48) + 2, y - 8, "MX0.MM počinje: sem1 = 0 (P)", "In", 6.2, G1)
        pass


# ------------------------------------------------------------------ 7. adresni prostor
class AddressMap(Fig):
    H = 34

    def paint(self, c, W, H):
        parts = [("Lokalni SRAM", "0x00_0000_0000", "2,5 MB", 0.13, True),
                 ("", "", "", 0.04, None),
                 ("Polja, ovaj čip", "0x01_0000_0000", "NTILES × 16 MB", 0.17, False),
                 ("Polja, drugi čipovi", "0x02_0000_0000", "8 čipova × 512 MB", 0.18, False),
                 ("", "", "", 0.04, None),
                 ("Lokalni LPDDR5X", "0x80_0000_0000", "64 GB, samo DMA", 0.18, False),
                 ("LPDDR drugih čipova", "0x90_0000_0000", "čip c na +c × 64 GB", 0.26, False)]
        x = 0; y = H - 22
        for name, addr, sz, f, acc in parts:
            w = f * W
            if acc is None:
                c.setStrokeColor(G3); c.setDash(1.5, 1.5); c.rect(x, y, w, 12, stroke=1, fill=0); c.setDash()
                self.text(c, x + w / 2, y + 4, "…", "In", 7, G2, "c")
            else:
                self.box(c, x, y, w, 12, fill=REDL if acc else G5, stroke=RED if acc else INK)
                self.text(c, x + 3, y + 4, name, "InS", 7)
                self.text(c, x, y - 8, addr, "Mono", 6.2, G1)
                self.text(c, x, y - 16, sz, "In", 6.4, G1)
            x += w
        self.text(c, 0, H - 6, "Adresni prostor od 2^40 bajtova kako ga vidi jedno polje (0.3)", "InS", 7.5)


# ------------------------------------------------------------------ 8. KV kes po stranicama
class PagedKV(Fig):
    H = 58

    def paint(self, c, W, H):
        # tabela
        tx, ty = 0, H - 62
        self.text(c, tx, H - 8, "Tabela stranica (U32)", "InS", 7.4)
        self.text(c, tx, H - 16, "u lokalnom SRAM-u: td2", "In", 6.4, G1)
        vals = ["0x5000", "0x1400", "0x9C00", "0x0400"]
        for i, v in enumerate(vals):
            self.box(c, tx, ty + (3 - i) * 9, 22 * mm, 9, fill=REDL if i == 0 else None, stroke=RED if i == 0 else INK, lw=0.5)
            self.text(c, tx + 2, ty + (3 - i) * 9 + 2.8, v, "Mono", 6.4)
        # bazen
        px = 40 * mm; pw = 62 * mm
        self.text(c, px, H - 8, "Skup stranica u LPDDR5X", "InS", 7.4)
        self.text(c, px, H - 16, "baza u td1, stranica = 16 tokena × 64", "In", 6.4, G1)
        slots = 12; sh = (H - 26) / slots
        order = {10: 0, 2: 1, 7: 2, 0: 3}
        for s in range(slots):
            y = 4 + s * sh
            k = order.get(s)
            self.box(c, px, y, pw, sh - 1, fill=(REDL if k == 0 else G5) if k is not None else None,
                     stroke=RED if k == 0 else (INK if k is not None else G3), lw=0.4)
            if k is not None:
                self.text(c, px + 3, y + sh / 2 - 2.5, f"stranica {k}", "In", 6.2)
        # bafer
        bx = px + pw + 22 * mm; bw = W - bx
        self.text(c, bx, H - 8, "BUFK u SRAM-u: td5", "InS", 7.4)
        self.text(c, bx, H - 16, "64 tokena po redu", "In", 6.4, G1)
        bh = (H - 26) / 4
        for k in range(4):
            y = 4 + (3 - k) * bh
            self.box(c, bx, y, bw, bh - 1, fill=REDL if k == 0 else G5, stroke=RED if k == 0 else INK, lw=0.5)
            self.text(c, bx + 3, y + bh / 2 - 2.5, f"stranica {k}: tokeni {16 * k}–{16 * k + 15}", "In", 6.4)
            s = [kk for kk, vv in order.items() if vv == k][0]
            self.arrow(c, px + pw, 4 + s * sh + sh / 2, bx, y + bh / 2, RED if k == 0 else G1, 0.45)
        self.arrow(c, tx + 22 * mm, ty + 3 * 9 + 4.5, px, 4 + 10 * sh + sh / 2, RED, 0.45)
        self.text(c, 0, 2, "DMA.GATHER td5, td1", "Mono", 6.6, RED)


# ------------------------------------------------------------------ 9. komandni red domacina
class HostRing(Fig):
    H = 44

    def paint(self, c, W, H):
        self.box(c, 0, 6, 44 * mm, H - 14, fill=G5)
        self.text(c, 3, H - 16, "Domaćin (drajver)", "InS", 7.5)
        rx = 4 * mm; ry = 14; n = 8; sw_ = (40 * mm - 4) / n
        for i in range(n):
            self.box(c, rx + i * sw_, ry, sw_ - 1, 9, fill=INK if 2 <= i <= 5 else white, lw=0.4)
        self.text(c, rx, ry + 13, "kružni bafer, zapisi od 64 B", "In", 6.2, G1)
        self.text(c, rx + 2 * sw_, ry - 8, "rep", "In", 6, G1); self.text(c, rx + 6 * sw_, ry - 8, "glava", "In", 6, G1)
        # PCIe
        mx = 44 * mm
        self.arrow(c, mx, H - 22, mx + 38 * mm, H - 22, RED, 0.8)
        self.text(c, mx + 19 * mm, H - 18, "upis u doorbell (BAR0)", "InS", 6.6, RED, "c")
        self.arrow(c, mx + 38 * mm, 24, mx, 24, INK, 0.6)
        self.text(c, mx + 19 * mm, 28, "dohvatanje komandi (DMA)", "In", 6.4, G1, "c")
        self.arrow(c, mx + 38 * mm, 12, mx, 12, G2, 0.5)
        self.text(c, mx + 19 * mm, 15.5, "redni broj, MSI-X", "In", 6.4, G1, "c")
        cx = mx + 38 * mm
        self.box(c, cx, 6, W - cx, H - 14)
        self.text(c, cx + 3, H - 16, "Čip: kontroler (CVA6)", "InS", 7.5)
        for k, t in enumerate(["KERNEL_LAUNCH → polja iz maske", "DMA_H2D / DMA_D2H", "WAIT_EVENT / SIGNAL_EVENT",
                               "do 16 redova, 1 po particiji i prioritetu"]):
            self.text(c, cx + 3, H - 27 - k * 8.5, t, "In", 6.6, INK if k < 3 else G1)


# ------------------------------------------------------------------ 10. vremenski tok iz simulatora
class Timeline(Fig):
    """log: [(start, end, tile, unit, op)] iz Chip(trace=True)."""

    def __init__(self, log, lanes, total, caption=None, h=None, title=None, marks=()):
        self.log, self.lanes, self.total, self.title, self.marks = log, lanes, total, title, marks
        Fig.__init__(self, caption, h or (16 + 7.5 * len(lanes)))

    def paint(self, c, W, H):
        x0 = 30 * mm; gw = W - x0
        top = H - 14
        if self.title:
            self.text(c, 0, H - 6, self.title, "InS", 7.5)
        lh = (top - 12) / len(self.lanes)

        def X(t): return x0 + gw * t / self.total
        # skala
        step = 500 if self.total > 3000 else (200 if self.total > 1200 else 100)
        c.setFont("In", 5.8); c.setFillColor(G2)
        t = 0
        while t <= self.total:
            c.setStrokeColor(G4); c.setLineWidth(0.3); c.line(X(t), 10, X(t), top)
            c.drawCentredString(X(t), 3, f"{t}")
            t += step
        for i, (name, pred, col) in enumerate(self.lanes):
            y = top - (i + 1) * lh
            self.text(c, 0, y + lh / 2 - 2.2, name, "InS", 6.8)
            for s, e, tile, unit, op in self.log:
                if pred(tile, unit, op):
                    c.setFillColor(col(op) if callable(col) else col)
                    c.rect(X(s), y + 1.2, max(X(e) - X(s), 0.5), lh - 2.4, stroke=0, fill=1)
            c.setStrokeColor(G3); c.setLineWidth(0.3); c.line(x0, y, W, y)
        self.text(c, W, top + 3, "taktovi", "In", 5.8, G2, "r")


# ------------------------------------------------------------------ 11. MoE tok
class MoEFlow(Fig):
    H = 62

    def paint(self, c, W, H):
        gap = 12 * mm; bw = (W - 2 * gap) / 3; y0 = 12; top = H - 12; bh = top - y0
        names = [("Polje 0: ruter", ["MX: ocene X · W_r", "jezgro: top-1, tabele", "GATHER po ekspertu",
                                         "čeka 2 odgovora (sem3)", "SCATTER u mesta tokena"]),
                 ("Polje 1: ekspert 0", ["težine W_0 ostaju u nizu", "čeka tokene (sem1)", "MX: SiLU(x · W_0)",
                                         "NOC.SEND nazad"]),
                 ("Polje 2: ekspert 1", ["težine W_1 ostaju u nizu", "čeka tokene (sem1)", "MX: SiLU(x · W_1)",
                                         "NOC.SEND nazad"])]
        xs = [i * (bw + gap) for i in range(3)]
        for i, (n, lines) in enumerate(names):
            x = xs[i]
            self.box(c, x, y0, bw, bh, fill=REDL if i == 0 else None, stroke=RED if i == 0 else INK, lw=0.8)
            self.text(c, x + 3, top - 9, n, "InS", 7.6)
            for k, t in enumerate(lines):
                self.text(c, x + 3, top - 20 - k * 8.5, t, "In", 6.6, INK)
        # tokeni: polje 0 -> 1 direktno, polje 0 -> 2 lukom iznad
        self.arrow(c, bw, top - 30, xs[1], top - 30, RED, 0.8)
        self.text(c, bw + gap / 2, top - 27, "tokeni", "InS", 6, RED, "c")
        c.setStrokeColor(RED); c.setLineWidth(0.8)
        c.line(bw / 2, top, bw / 2, H - 3); c.line(bw / 2, H - 3, xs[2] + bw / 2, H - 3)
        self.arrow(c, xs[2] + bw / 2, H - 3, xs[2] + bw / 2, top, RED, 0.8)
        self.text(c, xs[1] + bw / 2, H - 1 + 0.5, "", "In", 6, RED, "c")
        # rezultati: 1 -> 0 direktno, 2 -> 0 lukom ispod
        self.arrow(c, xs[1], y0 + 14, bw, y0 + 14, INK, 0.6)
        self.text(c, bw + gap / 2, y0 + 17, "rezultat", "In", 6, G1, "c")
        c.setStrokeColor(INK); c.setLineWidth(0.6)
        c.line(xs[2] + bw / 2, y0, xs[2] + bw / 2, 3); c.line(xs[2] + bw / 2, 3, bw / 2 + 6, 3)
        self.arrow(c, bw / 2 + 6, 3, bw / 2 + 6, y0, INK, 0.6)
