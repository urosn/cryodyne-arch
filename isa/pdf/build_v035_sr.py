"""PDF: CRYODYNE K1 - Xcry instruction set, draft 0.3.5 (English, Swiss style). Made from build_v032.py by mk_v035.py.

All cycle counts in this document are re-measured by this script on isa/xcrysim (same programs as in
isa/examples, same seeds). Model numbers (agents per card, expert imbalance) come from step2/ and step7/
and are copied from their result files; the script says where.
Run: CRYODYNE_FONTS=<dir with Inter> python3 build_v03.py [out.pdf]
"""
import os
import sys
import json
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "examples"))

from reportlab.platypus import (Paragraph, Spacer, PageBreak, CondPageBreak, KeepTogether, Table, TableStyle,
                                XPreformatted, Flowable)
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm, cm
from reportlab.lib.colors import white
import swiss as SW
from swiss import P, S, T, SEC, Rule, Figures, RED, INK, G1, G2, G3, G4, G5, REDL, body, small, cell, cellh
import drawings_sr as D
import run_examples as RE
from xcc import run_gemm
from xcc.gdn_prefill import run_prefill

h3 = S("h3x", font="InS", size=10, lead=13, spaceBefore=6, spaceAfter=3)
mono = ParagraphStyle("mono", fontName="Mono", fontSize=6.7, leading=8.6, textColor=INK)
bul = S("bulx", leftIndent=11, bulletIndent=0, spaceAfter=3)
num = S("numx", leftIndent=13, bulletIndent=0, spaceAfter=3)
CW = 17.0     # text width in cm (A4, margins 22 + 18 mm)


MISSING = "Σαβγσᵀ⊙⌈⌉⌊⌋"     # not in Inter: drawn with DejaVu Sans


def fix(t):
    if not isinstance(t, str):
        return t
    return "".join(f"<font name='DV'>{c}</font>" if c in MISSING else c for c in t)


_P = P


def P(t, st=body):  # noqa: F811
    return _P(fix(t), st)


def Paragraph(t, st, **kw):  # noqa: F811
    from reportlab.platypus import Paragraph as _Pa
    return _Pa(fix(t), st, **kw)


def n0(x):
    return f"{x:,}"


def pct(x):
    return f"{x * 100:.0f} %"


def B(items):
    return [Paragraph(i, bul, bulletText="—") for i in items] + [Spacer(1, 2)]


def N(items):
    return [Paragraph(t, num, bulletText=f"{i + 1}.") for i, t in enumerate(items)] + [Spacer(1, 2)]


def code(text):
    t = XPreformatted(escape(text), mono)
    tb = Table([[t]], colWidths=[None], hAlign="LEFT")
    tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), G5), ("LEFTPADDING", (0, 0), (-1, -1), 6),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 5),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LINEBEFORE", (0, 0), (0, -1), 1.2, RED)]))
    tb.spaceAfter = 7
    return tb


SRMAP = {"512 routed experts, ~10 tokens each, 22 per tile": "512 rutiranih eksperata, ~10 tokena svaki, 22 po polju", "A. BF16 in both arrays (0.3.1)": "A. BF16 u oba niza (0.3.1)", "Accumulator port, one column (int->FP32, add)": "Port akumulatora, jedna kolona (int->FP32, sabiranje)", "B'. BF16 only in MX1, U/W/E/O moved to MX1": "B'. BF16 samo u MX1, U/W/E/O premešteni u MX1", "B. BF16 only in MX1 (MX0 work in FP8)": "B. BF16 samo u MX1 (MX0 radi u FP8)", "C'. as C, lo parts with the hi scale": "C'. kao C, niski delovi sa skalom visokog", "C. FP8 only, BF16 as FP8 hi/lo (3 passes)": "C. samo FP8, BF16 kao FP8 hi/lo (3 prolaza)", "D. as C, inversion chain in plain FP8": "D. kao C, lanac inverzije u običnom FP8", "FP32 (reference)": "FP32 (referenca)", "FP8 everywhere": "FP8 svuda", "PE FP8 (0.3)": "PE FP8 (0.3)", "PE FP8 + BF16 in 2 passes (0.3.1)": "PE FP8 + BF16 u 2 prolaza (0.3.1)", "STU lane (FP32 multiply-add, registered)": "STU traka (FP32 množenje-sabiranje, sa registrom)", "causal attention, 16 heads of 256": "kauzalni attention, 16 glava od 256", "chunked recurrence, 32 heads (LPDDR5X streamed)": "rekurencija po delovima, 32 glave (iz LPDDR5X)", "conv1d (k = 4) + gated RMSNorm on the VPU": "conv1d (k = 4) + gated RMSNorm na VPU-u", "estimate": "procena", "estimate: ops / (24 x 64 lanes)": "procena: operacije / (24 x 64 trake)", "ideal (0.3.1 simulator)": "idealno (simulator 0.3.1)", "mesh, 128 B/cycle links, 192 B/cycle ports": "mreža, veze 128 B/takt, portovi 192 B/takt", "mesh, 192 B/cycle links and ports (D-009)": "mreža, veze i portovi 192 B/takt (D-009)", "mesh, 64 B/cycle links and ports (0.3.1 spec)": "mreža, veze i portovi 64 B/takt (specifikacija 0.3.1)", "router (2048 -> 512) + top-10": "ruter (2048 -> 512) + top-10", "scaled from in_proj": "preračunato iz in_proj", "shared expert": "zajednički ekspert", "simulated (256-token blocks)": "simulirano (blokovi od 256 tokena)", "simulated on 1 tile, split over 24": "simulirano na 1 polju, podeljeno na 24", "simulated on 8 tiles, scaled to 24": "simulirano na 8 polja, preračunato na 24", "simulated per expert (weights from LPDDR5X)": "simulirano po ekspertu (težine iz LPDDR5X)", "simulated per head, err 0.07 %": "simulirano po glavi, greška 0,07 %", "simulated, err 0.66 %": "simulirano, greška 0,66 %", "0.3.1 (tiles, MMZ, pipelined)": "0.3.1 (pločice, MMZ, protočno)"}   # strings from result files


def tbl(rows, widths, align=None, fs=7.0, hl=()):
    rows = [[fix(SRMAP.get(c, c) if isinstance(c, str) else c) for c in r] for r in rows]
    return T(rows, widths, align or ["l"] * len(rows[0]), fs=fs, hl_rows=hl)


def mn(t):
    return f"<font name='Mono' size='-0.8'>{t}</font>"


class Decision(Flowable):
    """Red-ruled box: OPEN DECISION n, question and the default in force."""
    def __init__(self, num_, title, default):
        Flowable.__init__(self)
        self.num, self.title, self.default = num_, title, default

    def wrap(self, aw, ah):
        self.aw = aw
        self.p = Paragraph(f"""<b>{self.title}</b><br/>Odlučeno 11. decembra 2026: {self.default}""", S("dx", size=8.4, lead=11.5))
        w, h = self.p.wrap(aw - 34 * mm, ah)
        self.h = max(h + 10, 16 * mm)
        return aw, self.h

    def draw(self):
        c = self.canv
        c.setFillColor(REDL); c.rect(0, 0, self.aw, self.h, stroke=0, fill=1)
        c.setFillColor(RED); c.rect(0, 0, 2.2, self.h, stroke=0, fill=1)
        c.setFont("InS", 6.6); c.drawString(6, self.h - 11, "DECISION")
        c.setFont("InD", 20); c.drawString(6, self.h - 31, str(self.num))
        self.p.drawOn(c, 32 * mm, self.h - 5 - self.p.height)


class HBars(Flowable):
    """Swiss horizontal bars: rows (label, [values per series]), one accent row."""
    def __init__(self, rows, series, caption, accent=(), maxv=None, h_row=6.2 * mm, unit=""):
        Flowable.__init__(self)
        self.rows, self.series, self.caption, self.acc = rows, series, caption, accent
        self.maxv = maxv or max(max(v) for _, v in rows)
        self.hr, self.unit = h_row, unit

    def wrap(self, aw, ah):
        self.aw = aw
        self.h = len(self.rows) * self.hr * len(self.series) * 0.62 + len(self.rows) * 2 * mm + 18
        return aw, self.h

    def draw(self):
        c = self.canv
        x0 = 52 * mm; gw = self.aw - x0 - 14 * mm
        y = self.h - 12
        c.setFont("In", 6.4); c.setFillColor(G1)
        for k, s in enumerate(self.series):
            c.setFillColor([INK, G2, RED][k % 3] if False else (INK if k == 0 else G2 if k == 1 else G3))
            c.rect(x0 + k * 38 * mm, self.h - 6, 6, 4, stroke=0, fill=1)
            c.setFillColor(G1); c.drawString(x0 + k * 38 * mm + 9, self.h - 6, s)
        bh = self.hr * 0.62
        for i, (lab, vals) in enumerate(self.rows):
            acc = i in self.acc
            yy = y - (i + 1) * (bh * len(vals) + 2 * mm)
            c.setFont("InS" if acc else "In", 7.2); c.setFillColor(RED if acc else INK)
            c.drawString(0, yy + bh * len(vals) / 2 - 2, lab)
            for k, v in enumerate(vals):
                col = (RED if acc else INK) if k == 0 else (G2 if k == 1 else G3)
                c.setFillColor(col)
                c.rect(x0, yy + (len(vals) - 1 - k) * bh, gw * v / self.maxv, bh - 1.2, stroke=0, fill=1)
                c.setFont("In", 6.4); c.setFillColor(INK)
                c.drawString(x0 + gw * v / self.maxv + 3, yy + (len(vals) - 1 - k) * bh + 1.2, f"{v}{self.unit}")
        c.setFont("InS", 7.2); c.setFillColor(RED); c.drawString(0, 1, self.caption[0])
        c.setFont("In", 7.2); c.setFillColor(G1); c.drawString(D.sw(self.caption[0], "InS", 7.2) + 5, 1, self.caption[1])


# ----------------------------------------------------------------- measurements (re-run here)
def measure():
    R = {}
    R["mm02"] = RE.v02(RE.ex_matmul)()
    R["mm_pipe_only"] = RE.ex_matmul()
    R["mm03"] = RE.ex_matmul(prog_name="matmul_v03.s")
    R["at02"] = RE.v02(RE.ex_attention)()
    R["at03"] = RE.ex_attention(prog_name="attn_decode_v03.s")
    R["gdn02"] = RE.v02(RE.ex_gdn)()
    R["gdn03"] = RE.ex_gdn(prog_name="gdn_v03.s")
    R["moe"] = RE.ex_moe()
    R["moe02"] = RE.v02(RE.ex_moe)()
    # GDN per token, T = 1 / 4 / 16, W = 64 / 128 / 256
    g = []
    for Tn in (1, 4, 16):
        for W in (64, 128, 256):
            RE.TIMING.clear(); RE.TIMING.update(mx_pipelined=False, stu_elems_per_cycle=W)
            a = RE.ex_gdn(T=Tn)
            RE.TIMING.clear(); RE.TIMING.update(stu_macs_per_cycle=W)
            b = RE.ex_gdn(T=Tn, prog_name="gdn_v03.s")
            RE.TIMING.clear()
            assert a["ok"] and b["ok"]
            g.append((Tn, W, a["cycles"], b["cycles"]))
    R["gdn_sweep"] = g
    # larger GEMMs
    R["mm_sweep"] = mm_sweep()
    # compiler proof of concept
    xc = []
    for P_ in (1, 2, 4, 8, 24):
        N_ = 2048 if P_ < 24 else 256 * 24
        r = run_gemm(256, 1024, N_, P_)
        xc.append((P_, N_, r["cycles"], r["util"], r["err"]))
    r = run_gemm(256, 1024, 2048, 1, timing=dict(mx_pipelined=False))
    xc.append(("1 (v0.2 timing)", 2048, r["cycles"], r["util"], r["err"]))
    R["xcc"] = xc
    pf = {}
    for T_ in (64, 256, 512):
        for b in (True, False):
            r = run_prefill(T_, basic=b, timing=dict(mx_16bit_passes=2))   # appendix A keeps the 0.3.1 cell
            pf[(T_, b)] = r
    R["pf"] = pf
    for k in ("mm02", "mm03", "at02", "at03", "gdn02", "gdn03", "moe"):
        assert R[k]["ok"], k
    return R


def _mm_run(prog_name, M, K, N, timing):
    """Matrix multiply of any shape; buffers placed after A (same setup as examples/run_examples.py)."""
    import numpy as np
    import xcrysim as X
    from xcrysim import fp
    prog = X.assemble(RE._src(prog_name), dict(M=M, K=K, N=N))
    chip = X.Chip([prog], timing=timing)
    rng = np.random.default_rng(1)
    A = fp.round_to(rng.standard_normal((M, K)), fp.FP8E4M3)
    W = fp.round_to(rng.standard_normal((K, N)) * 0.1, fp.FP8E4M3)
    a0 = 0; a3 = (M * K + 0xFFF) & ~0xFFF; a4 = a3 + 0x1000; a2 = a4 + 0x1000
    RE._put(chip, a0, A, fp.FP8E4M3); RE._put(chip, X.DRAM_BASE, W, fp.FP8E4M3)
    t = chip.tiles[0]; t.x[10], t.x[11], t.x[12], t.x[13], t.x[14] = a0, 0, a2, a3, a4
    cyc = chip.run()
    C = RE._get(chip, a2, (M, N), fp.BF16)
    ref = fp.round_to(fp.silu((A.astype(np.float64) @ W).astype(np.float32)), fp.BF16)
    assert RE._rel(C, ref) <= 1e-6
    return cyc, M * K * N / 4096 / cyc


def mm_sweep():
    """Matrix-multiply shapes: draft 0.2 timing, pipelined array with the 0.2 program, 0.3 program."""
    out = []
    for M, K, N in ((256, 256, 128), (256, 512, 256), (256, 1024, 512), (128, 1024, 512)):
        a = _mm_run("matmul.s", M, K, N, dict(mx_pipelined=False))
        b = _mm_run("matmul.s", M, K, N, {})
        c = _mm_run("matmul_v03.s", M, K, N, {})
        out.append((f"{M}×{K} · {K}×{N}", a[0], a[1], b[0], b[1], c[0], c[1]))
    return out


def load_json(path):
    with open(path) as f:
        return json.load(f)


# ----------------------------------------------------------------- figures from traces
def mx_col(op):
    return RED if op.endswith(".MM") else (INK if op.endswith((".ST", ".RSCALE")) else G2)


def timelines(R):
    lanes = [("DMA", lambda t, u, o: u == "DMA", G2),
             ("""MX0 · težine""", lambda t, u, o: o.endswith(".LDW"), INK),
             ("MX0 · niz", lambda t, u, o: u == "MX0" and o.endswith(".MM"), mx_col),
             ("""MX0 · port za pražnjenje""", lambda t, u, o: u == "MX0" and o.endswith((".ST", ".RSCALE")), INK)]
    tot = R["mm02"]["cycles"]
    F = {}
    F["tl02"] = D.Timeline(R["mm02"]["chip"].log, lanes[:3], tot, None,
                           title=f"""Primer 9.1, vreme i program nacrta 0.2: {n0(tot)} taktova""")
    F["tl03"] = D.Timeline(R["mm03"]["chip"].log, lanes, tot,
                           ("""Slika 6.""", f"""Primer 9.1 u xcrysim-u, ista razmera. Crveno MX0.MM, crno MX0.ST. Nacrt 0.3: {n0(R['mm03']['cycles'])} taktova; upis se prazni dok sledeći blok računa."""),
                           title=f"""Primer 9.1, nacrt 0.3 (protočni niz, dva akumulatora): {n0(R['mm03']['cycles'])} taktova""")
    lanes_at = [("DMA (sakupljanje)", lambda t, u, o: u == "DMA", G2),
                ("""MX0 · težine""", lambda t, u, o: o.endswith(".LDW"), INK),
                ("MX0 · niz", lambda t, u, o: u == "MX0" and o.endswith(".MM"), mx_col),
                ("MX0 · pražnjenje (softmax)", lambda t, u, o: u == "MX0" and o.endswith((".ST", ".RSCALE")), INK)]
    F["tl_at"] = D.Timeline(R["at03"]["chip"].log, lanes_at, R["at03"]["cycles"],
                            ("""Slika 8.""", f"""Primer 9.2, nacrt 0.3: {n0(R['at03']['cycles'])} taktova (nacrt 0.2: {n0(R['at02']['cycles'])}). Softmax radi u portu za pražnjenje; VPU miruje."""),
                            title="""Primer 9.2: korak attention-a pri dekodiranju sa spojenim online softmax-om""")
    return F


# ----------------------------------------------------------------- document
def build(out):
    R = measure()
    F = timelines(R)
    ag = load_json(os.path.join(REPO, "results", "agents_stu.json"))
    R32 = load_json(os.path.join(HERE, "results_v032.json"))
    doc = SW.Doc(out, "K1 · Xcry", """Skup instrukcija, nacrt 0.3.5""", date="11. decembar 2026",
                 version="""Nacrt 0.3.5""", conf="""Poverljivo""")
    pfp, pfb = R["pf"][(512, False)], R["pf"][(512, True)]
    a031 = load_json(os.path.join(REPO, "results", "agents_031.json"))["measured 8.3"]
    cw = doc.cw
    s = []
    mm02, mm03, at02, at03 = R["mm02"], R["mm03"], R["at02"], R["at03"]
    gd = {(t, w): (a, b) for t, w, a, b in R["gdn_sweep"]}

    # ============================================================ cover
    s += [Spacer(1, 26 * mm), Rule(space=(0, 10)),
          P("Xcry", S("cv1", font="InD", size=64, lead=66, color=RED)),
          P("""Skup instrukcija familije čipova K1""", S("cv2", font="InD", size=25, lead=30)),
          P("""Nacrt 0.3.5 · model izvršavanja, kodiranje, memorijski model, izuzeci, veza sa domaćinom, više čipova, primeri, merenja, prvi RTL i FP4 dvostrukom brzinom FP8""", S("cv3", font="InDM", size=12.5, lead=17, color=G1, spaceAfter=16)),
          Figures([("55", """instrukcija\n(46 u nacrtu 0.2)"""), (f"{mm03['mx_util'] * 100:.0f} %", """iskorišćenje niza, pr. 9.1\n(53 % u nacrtu 0.2)"""),
                   (f"{at02['cycles'] / at03['cycles']:.1f}×", """brži korak attention-a\npri dekodiranju, pr. 9.2"""),
                   (f"{R32['noc'][-1]['all24'] / 1213 * 100:.0f} %", f"""propusnog opsega LPDDR5X stiže\ndo polja ({R32['noc'][1]['all24'] / 1213 * 100:.0f} % u 0.3.1), B.4""")], accent=(0,), size=27),
          Spacer(1, 20 * mm)]
    meta = [["""Dokument""", """Nacrt 0.3.5 · 11. decembar 2026 · zamenjuje nacrte od 0.3.4 do 0.3 od 10–11. decembra 2026 i nacrt 0.2 od 9. decembra 2026. Srpski prevod; izvorni tekst je engleski."""],
            ["""Čip""", """K1-22rD-48 (D-48): familija K1, 22 nm, revizija D, 48 sistoličkih nizova u 24 polja. Broj polja je sada parametar NTILES; varijanta na 14 nm ima 32 polja."""],
            ["""Izvor istine""", """isa/xcry.yaml (verzija 0.3.5) u github.com/urosn/cryodyne-arch"""],
            ["""Provera""", """simulator xcrysim, 77 testova, 8 primera programa i generisani operatori (GEMM, prefill Gated DeltaNet-a po delovima i ceo sloj, prefill attention-a, MLIR spuštanje), sve upoređeno sa NumPy-jem; RTL MX niza kosimuliran prema xcrysim-u"""],
            ["""Status""", """Predlog arhitekture. Brojevi taktova dolaze iz procenjenog vremenskog modela simulatora, ne iz RTL-a ni silicijuma. Površine su procene do sinteze."""]]
    s.append(T([["", ""]] + meta, [3.0, CW - 3.0], header=False))
    s.append(PageBreak())

    # ============================================================ 00 summary
    s += SEC("00", """Sažetak""", need=80 * mm)
    s.append(P("""Nacrt 0.3 zatvara praznine nađene u pregledu nacrta 0.2. Menja skup instrukcija tamo gde je simulator pokazao izgubljene performanse, specificira sve što RTL timu treba a što je nacrt 0.2 ostavio otvorenim, dodaje adresiranje između čipova i usklađuje model performansi sa ISA-om. Tri izbora koja menjaju cenu ili obim proizvoda odlučena su 11. decembra 2026. Nacrt 0.3.1 dodaje prefill rekurentnih slojeva po delovima, simuliran od početka do kraja, i četiri mala dodatka nizu koja su mu trebala.""", SW.lead))
    rows = [["""Primer (xcrysim)""", """Nacrt 0.2""", """Nacrt 0.3.1""", """Promena""", """Rezultat prema referenci"""],
            ["""9.1 množenje matrica 256×256 · 256×128""", f"{n0(mm02['cycles'])} cyc · {pct(mm02['mx_util'])}",
             f"{n0(mm03['cycles'])} cyc · {pct(mm03['mx_util'])}", f"{mm02['cycles'] / mm03['cycles']:.2f}×", """bit po bit isto kao NumPy"""],
            ["9.1 at 256×1024 · 1024×512", f"{n0(R['mm_sweep'][2][1])} cyc · {pct(R['mm_sweep'][2][2])}",
             f"{n0(R['mm_sweep'][2][5])} cyc · {pct(R['mm_sweep'][2][6])}", f"{R['mm_sweep'][2][1] / R['mm_sweep'][2][5]:.2f}×", """bit po bit isto"""],
            ["""9.2 korak attention-a pri dekodiranju, kontekst 256""", f"{n0(at02['cycles'])} cyc", f"{n0(at03['cycles'])} cyc",
             f"{at02['cycles'] / at03['cycles']:.1f}×", """bit po bit isto kao referenca istog postupka"""],
            ["""9.3 Gated DeltaNet, 1 token (dekodiranje), W = 128""", f"{n0(gd[(1, 128)][0])} cyc", f"{n0(gd[(1, 128)][1])} cyc",
             f"{gd[(1, 128)][0] / gd[(1, 128)][1]:.2f}×", "output 1.2·10<super>−7</super>"],
            ["""9.3 Gated DeltaNet, 16 tokena, W = 128""", f"{n0(gd[(16, 128)][0])} cyc", f"{n0(gd[(16, 128)][1])} cyc",
             f"{gd[(16, 128)][0] / gd[(16, 128)][1]:.2f}×", """stanje posle FP16 2,5·10<super>−4</super>"""],
            ["""A. GDN prefill, 512 tokena, jedna glava""", f"""{gd[(16, 128)][0] / 16:.0f} takt./token (STU)""", f"""{pfp['per_token']:.0f} takt./token (nizovi)""",
             f"{gd[(16, 128)][0] / 16 / pfp['per_token']:.1f}×", f"{pfp['err_o'] * 100:.2f} % vs float64"],
            ["""GEMM 256×1024×2048 iz xcc-a, 1 polje, oba niza""", f"{n0(R['xcc'][-1][2])} cyc · {pct(R['xcc'][-1][3])}",
             f"{n0(R['xcc'][0][2])} cyc · {pct(R['xcc'][0][3])}", f"{R['xcc'][-1][2] / R['xcc'][0][2]:.2f}×", """bit po bit isto"""]]
    s.append(tbl(rows, [5.4, 2.8, 2.8, 1.4, 4.6], ["l", "r", "r", "r", "l"], fs=7.0))
    s.append(P("""<b>Šta se promenilo, u po jednom redu.</b>""", body))
    s += B(["""<b>Protočni niz.</b> MX.MM oslobađa ulaz niza posle M taktova; uzastopni MX.MM više ne čekaju pražnjenje. MX.ST i novi MX.RSCALE koriste zaseban port akumulatora sa hardverskom blokadom po akumulatoru.""",
            """<b>Softmax u epilogu niza.</b> MX.ST računa online softmax (maksimum reda, exp, zbir reda, faktor preskaliranja) dok prazni; MX.RSCALE preskalira izlazni akumulator. Attention pri dekodiranju više ne dodiruje VPU.""",
            """<b>STU.GDN.</b> Jedna asinhrona instrukcija obrađuje T tokena Gated DeltaNet-a u jednom prolazu kroz redove stanja, čita i piše stanje jednom, sa 3 množenja-sabiranja po elementu i tokenu umesto 4 i dva prolaza za čitanje i upis.""",
            """<b>VPU sa 64 trake</b>, sa poređenjem, izborom, arg-max-om i spajanjem top-16 za MoE rutere; VSETVL postavlja dužinu vektora.""",
            """<b>Specificirano za RTL:</b> redosled memorije između polja i LPDDR-a, ponašanje pri trci, izuzeci, watchdog, NoC i memorijski kontroleri, semantika barijere, mapa registara BAR0, reset i pokretanje, memorija instrukcija, debug i brojači, pravila za NaN i subnormalne brojeve, skale po kanalu, prefill po delovima, parametar NTILES, scale_off i broj kod GATHER-a.""",
            """<b>Više čipova:</b> 40-bitne adrese sada dosežu polja i LPDDR do 8 čipova; udaljeni semafori i slanja prelaze vezu između čipova.""",
            f"""<b>Model usklađen sa ISA-om:</b> propusnost STU-a iz simulatora umesto TF/8, FP4 brzinom FP8, i varijante D-48 sada idu K1 putanjom modela. Duo sa STU širine 128 opslužuje {a031['8k']} agenata pri kontekstu 8k.""",
            f"""<b>0.3.1: prefill po delovima na nizovima.</b> Akumulatori adresirani u pločicama od 64 reda, MX.MMZ (množi i prepiši), trougaona maska u epilogu i BF16 operandi upola brzine FP8. Sa njima prefill Gated DeltaNet-a radi na oba niza sa {pfp['per_token']:.0f} taktova po tokenu i glavi, {pfp['err_o'] * 100:.2f} % od tačne rekurencije.""",
            """<b>0.3.2: izmereno i izgrađeno (dodatak B).</b> 32 semafora; izuzeci, watchdog, oporavak, DMA prozori i veze između čipova iz odeljaka 8 i 10 sada rade u simulatoru, sa modelom zagušenja NoC-a i LPDDR5X. Veze NoC-a i portovi kontrolera prošireni su na 192 bajta po taktu (odluka D-009). Ceo sloj Gated DeltaNet-a doveden iz LPDDR5X, prefill attention-a, ceo sloj Qwen3-Next, raspodela banaka i MLIR spuštanje; površine iz sinteze; RTL MX niza, bit po bit tačan prema simulatoru u FP8. Odluka D-010: ćelija niza ostaje FP8; BF16 i FP16 operandi idu kao FP8 visoki i niski deo u tri prolaza, tačnije od BF16 u ćeliji i bez njegove površine.""",
            """<b>0.3.3–0.3.5 (dodatak C).</b> FP8 hi/lo putanja (VQRES, rezidualni režim MX.ST, drugo učitavanje težina); GDN glava podeljena na dva polja koja dele njenu inverziju preko NOC.MCAST, sa kreditima za prijemne slotove (sloj −15 %); raspored banaka za sve kernele; FP4 × FP4 dvostrukom brzinom FP8 (D-011) i prilagodljivo ograničenje prefill-a (D-012). D-48 Duo sada u modelu opslužuje 208 / 88 / 384 agenata (8k / 64k / alati), ako FP4 aktivacije zadrže tačnost."""])
    s.append(P("""<b>Odluke</b> (odeljak 13, donete 11. decembra 2026): STU širine 128 MAC traka po polju; čip za više korisnika sa particijama i DMA prozorima po polju; poseban kontroler CVA6 upravlja čipom. Dve stavke čekaju spoljne podatke: SerDes IP na Samsung 14 nm i površina SerDes-a pored LPDDR5X. 0.3.2 dodaje D-009 (NoC 192 bajta po taktu) i D-010 (bez BF16 u ćeliji niza; 16-bitni operandi u tri FP8 prolaza, dodatak B.6). 0.3.4 dodaje D-011 (model površine zadržava ćeliju FP8 + FP4 × 2), a 0.3.5 D-012 (prilagodljivo ograničenje prefill-a), dodatak C.""", body))
    s.append(P("""<b>Kako čitati.</b> Odeljci 1–6 opisuju mašinu i instrukcije, 7 memoriju, 8 izuzetke i oporavak, 9 vezu sa domaćinom i upravljanje čipom, 10 više čipova, 11 primere, 12 model performansi, 13 odluke, 14 kompajler, 15 dnevnik odluka, 16 simulator, 17 dnevnik promena; dodatak A prefill po delovima, B merenja nacrta 0.3.2, C nacrte 0.3.3 do 0.3.5. Svaka tvrdnja o brzini kaže da li je izmerena u simulatoru, izračunata modelom ili procenjena.""", small))

    # ============================================================ 01 intro
    s += SEC("01", """Uvod""")
    s.append(P("""Ovaj nacrt definiše programski model familije čipova K1: šta softver vidi i kojim instrukcijama upravlja svakim delom čipa. Referentni čip je K1-22rD-48 (skraćeno D-48): familija K1, 22 nm, revizija D, 48 sistoličkih nizova. Nacrt 0.3 broj polja čini parametrom, NTILES, tako da isti ISA pokriva čip od 24 polja na 22 nm i čip od 32 polja planiran za 14 nm. Svako polje ima dva sistolička niza 64×64; na 0,9 GHz čip od 24 polja daje oko 354 TFLOPS u FP8.""", body))
    s.append(P("""ISA ima tri nivoa, svaki sa svojim čitaocem:""", body))
    s += N(["""<b>Red komandi domaćina.</b> Domaćin šalje opise posla preko PCIe 4.0 x16: pokretanja kernela, prenose, događaje. Koristi ga drajver.""",
            """<b>ISA jezgra polja.</b> Svako polje ima malo RISC-V upravljačko jezgro (RV32IMAF + Zicsr) sa proširenjem Xcry, preko kog jezgro izdaje naloge jedinicama akceleratora. Koristi ga kompajler.""",
            """<b>Mikroarhitekturne jedinice.</b> Sistolički nizovi (MXU), vektorska jedinica (VPU), jedinica stanja (STU) i DMA. Softver ih vidi samo kroz Xcry instrukcije i njihove statusne registre."""])
    s.append(P("""Tri principa određuju sve ostalo:""", body))
    s += B(["""<b>Eksplicitna memorija.</b> Nema keša podataka; scratchpad SRAM koji softver raspoređuje. Nema promašaja keša, vreme je predvidljivo.""",
            """<b>Asinhrono prepuštanje.</b> Jezgro izda nalog i ide dalje; čeka samo u eksplicitnoj tački sinhronizacije (obrazac jezgra PULP Snitch, planiranog kao osnova).""",
            """<b>Determinističan tok.</b> Isti program nad istim podacima daje isti redosled operacija i isti rezultat, bit po bit."""])
    s.append(P("""<b>Status.</b> Nacrt 0.3.5, proveren u simulatoru. isa/xcry.yaml je i dalje jedini izvor: asembler, simulator i referenca instrukcija generišu se iz njega. Osam primera programa (četiri iz nacrta 0.2 i njihove verzije 0.3), generisani operatori i 77 testova prolaze. Kodovi i kašnjenja su predlog; vremenski model je procena.""", body))
    s.append(P(f"""<b>Kompatibilnost sa nacrtom 0.2.</b> Svaki program nacrta 0.2 i dalje se asemblira i radi. Dve stvari se razlikuju: VPU sada ima 64 trake i posle reseta dužinu vektora 64, pa program pisan za 16 traka počinje sa {mn('VSETVL')} (primeru 9.2 trebaju dve instrukcije više); polje deskriptora scale_off sada ima 24 bita, sa znakom. Vremenski model nacrta 0.2 može se izabrati u simulatoru (timing mx_pipelined: false) i daje svaki broj nacrta 0.2.""", body))

    # ============================================================ 02 execution model
    s += SEC("02", """Model izvršavanja""")
    s.append(P("""D-48 je mreža od NTILES istih polja. Svako polje izvršava svoj program na svom RISC-V jezgru nad svojom memorijom, a polja razmenjuju podatke preko mreže na čipu (NoC). U nacrtu 0.3 nijedno polje nije posebno: komande domaćina čita kontroler čipa (odluka 3), a ne neko od polja.""", body))
    s += [Spacer(1, 3), D.ChipTile(("""Slika 1.""", """Čip i jedno polje. Jezgro samo izdaje naloge; jedinice računaju.""")), Spacer(1, 6)]
    s.append(P("""Šta radi svaka jedinica:""", body))
    s += B(["""<b>Sistolički nizovi (MX0, MX1).</b> Dva niza 64×64, svaki 7,37 TFLOPS u FP8 na 0,9 GHz. Projekcije, FFN, MoE eksperti i attention. Svaki niz ima ulaznu stranu (težine, aktivacije) i stranu pražnjenja (port akumulatora sa epilogom).""",
            """<b>Vektorska jedinica (VPU).</b> 64 FP32 trake u registrima od 2048 bita: norme, kvantizacija, rad po elementima, ruteri (top-k), maske. Softmax attention-a prešao je u epilog niza.""",
            """<b>Jedinica stanja (STU).</b> Ažurira stanje rekurentnih slojeva. STU.GDN je asinhrona i dovodi stanje iz SRAM-a; sinhrone instrukcije nacrta 0.2 ostaju za Mamba-2.""",
            """<b>DMA.</b> Prenosi pravougaone blokove između LPDDR5X, lokalnog SRAM-a, drugih polja i drugih čipova; sakuplja straničeni KV keš."""])
    s.append(P("""<b>Kako teče jedan nalog.</b> Jezgro upiše deskriptor tenzora i izda DMA nalog koji na kraju javlja semafor, recimo sem1. Zatim izda MX nalog sa w=1, koji počinje tek kada je sem1 veći od nule. Jezgro ide dalje i čeka samo gde mu rezultat zaista treba (SEM.WAIT).""", body))
    s += [Spacer(1, 3), D.Lifecycle(("""Slika 2.""", """Jedan nalog: DMA javlja sem1, MX0.MM ga čeka u svom redu, a jezgro ide dalje.""")), Spacer(1, 6)]
    s.append(P("""<b>Redovi u nacrtu 0.3.</b> Svako polje ima pet redova koji rade po redosledu: DMA, STU, i za svaki niz red računanja (MX.LDW, MX.SWAP, MX.MM, MX.ZERO) i red pražnjenja (MX.CFG, MX.ST, MX.RSCALE). Nalozi u jednom redu počinju redom izdavanja. Između reda računanja i reda pražnjenja jednog niza, tabela stanja po akumulatoru čuva redosled programa: MX.ST ili MX.RSCALE na acc<i>a</i> čeka svaki raniji MX.MM na acc<i>a</i>, a MX.MM ili MX.ZERO na acc<i>a</i> čeka svaki raniji MX.ST ili MX.RSCALE na acc<i>a</i>. MX.MM posle MX.MM na istom akumulatoru teče bez čekanja. Ništa drugo osim semafora ne uređuje različite redove.""", body))
    s.append(P("""Paralelizam ima tri nivoa: polja rade istovremeno; u polju se jedinice preklapaju; u nizu 4.096 ćelija množi u istom taktu. Kompajler deli model na polja; ISA mu daje alate da svaki nivo drži zauzetim.""", body))

    # ============================================================ 03 data types
    s += SEC("03", """Tipovi podataka i aritmetika""")
    s.append(P("""Nizovi množe FP8 i 4-bitne formate sa skalom po bloku i uvek sabiraju u FP32. VPU i STU računaju u FP32. Ostali formati se samo čitaju i pišu; VLD, VST, STU.GDN i MX epilog konvertuju usput. Svaki tip ima 4-bitni kod (polje dt deskriptora).""", body))
    rows = [["dt", """Tip""", """Bitovi""", """Raspored""", """Upotreba"""],
            ["0x0", "FP32", "32", "IEEE 754", "accumulators, VPU, STU, statistics"],
            ["0x1", "BF16", "16", "1-8-7", "activations, outputs"],
            ["0x2", "FP16", "16", "1-5-10", """rekurentno stanje u SRAM-u i LPDDR-u"""],
            ["0x3", "FP8 E4M3", "8", "1-4-3, max 448, no infinity", """težine i aktivacije u MXU, KV keš"""],
            ["0x4", "FP8 E5M2", "8", """1-5-2, maks. 57.344, ima beskonačnost""", """KV keš sa širim opsegom"""],
            ["0x5", "MXFP4", "4 + 8/32", "E2M1, block 32, scale E8M0", """težine (OCP MX)"""],
            ["0x6", "NVFP4", "4 + 8/16", "E2M1, block 16, scale E4M3", """težine i KV keš"""],
            ["0x7", "INT8", "8", "two's complement", """stariji kvantizovani modeli, sa skalom po kanalu (niže)"""],
            ["0x8", "U32", "32", "unsigned", """tabele pomeraja za GATHER i SCATTER"""],
            ["0x9–0xF", "reserved", "", "", ""]]
    s.append(tbl(rows, [1.2, 1.9, 1.5, 4.6, 7.8], fs=7.0))
    s += [D.FP4Block(("""Slika 3.""", """Četvorobitni formati: E2M1 elementi i jedna skala po bloku.""")), Spacer(1, 4)]
    s.append(P("""<b>16-bitni operandi u nizovima (0.3.2, odluka D-010).</b> MX.LDW i MX.MM prihvataju i BF16 i FP16, ali ćelija niza računa samo FP8. 16-bitni operand deli se na FP8 visoki deo i FP8 niski deo (ostatak zaokruživanja) sa skalama po tenzoru, a niz sabira hi·hi + hi·lo + lo·hi u FP32: tri prolaza, trećina brzine FP8. Na prefill-u po delovima ovo je tačnije od BF16 u ćeliji (0,30 % prema 0,55 %) i štedi oko 36 % površine PE (dodatak B.5, B.6). Nacrt 0.3.1 imao je BF16 u ćeliji u dva prolaza.""", body))
    s.append(P("""<b>Brzina FP4 (0.3.5, sledi D-011).</b> Niz raspakuje FP4 sa skalom bloka pri učitavanju. Ćelija drži dve FP4 težine: blok težina MXFP4 ili NVFP4 može biti 128 × 64 i učitava se u istih 64 takta. Kada su oba operanda MX.MM u FP4, K može biti 128 u istih M + 127 taktova, dvostruko brže od FP8. FP4 težine sa FP8 aktivacijama ostaju na K ≤ 64 i brzini FP8. Vremenski ključ mx_fp4_x2 (true); false daje pravilo nacrta 0.3 do 0.3.4 (dodatak C.4).""", body))
    s.append(P("""<b>Posebne vrednosti (novo u 0.3).</b> Pravila ispod su ono što RTL mora da ostvari i što simulator koristi:""", body))
    rows = [["""Slučaj""", """Pravilo"""],
            ["""Zaokruživanje""", """svuda na najbliže, kod izjednačenja na paran; xcry_fcsr.RM može izabrati zaokruživanje ka nuli samo za testove"""],
            ["""Prekoračenje pri konverziji u FP8, BF16, FP16, FP4""", """zasićenje na najveću konačnu vrednost (podrazumevano); xcry_fcsr.SAT=0 daje beskonačnost, ili NaN za E4M3"""],
            ["""NaN na ulazu""", """širi se: svaki NaN operand daje kanonski NaN u FP32; MX akumulatori zadržavaju NaN do MX.ZERO; NaN se konvertuje u NaN kod E4M3/E5M2/BF16/FP16; FP4 nema NaN, pa se njegova skala bloka postavlja na NaN"""],
            ["""Beskonačnost""", """dozvoljena u FP32; exp(−∞) = 0 (maskirane ocene attention-a); ∞ − ∞ = NaN; trajna zastavica u xcry_fcsr"""],
            ["""Subnormalni ulazi""", """poštuju se u svim formatima, uključujući FP8 i FP4 skalu E4M3; na ulazu se nikad ne poništavaju"""],
            ["""Subnormalni FP32 rezultati""", """zadržavaju se podrazumevano; xcry_fcsr.FTZ=1 poništava rezultate VPU-a, STU-a i akumulatora na nulu"""],
            ["""Zastavice""", """invalid, overflow i saturation su trajni bitovi u xcry_fcsr; nikad ne izazivaju izuzetak"""]]
    s.append(tbl(rows, [5.2, CW - 5.2], fs=6.9))
    s.append(P("""<b>Skale po kanalu i po tokenu (novo u 0.3).</b> INT8 i FP8 modelima treba skala po izlaznom kanalu, a često i po tokenu. Epilog niza sada primenjuje obe: MX.CFG bit 12 bira FP32 vektor 1×N (td u bitovima 15:13) koji množi svaku kolonu, a rowop = 3 (ROWSCALE) množi svaki red kolonom 2 deskriptora statistike redova. Redosled u epilogu: acc × skalar × skala kolone, + bias, operacija nad redom, aktivacija, konverzija.""", body))

    # ============================================================ 04 state
    s += SEC("04", """Arhitekturno stanje""")
    rows = [["""Grupa""", """Broj i širina""", """Čita i piše""", """Napomena"""],
            ["""Celobrojni registri x0–x31""", """32 × 32 bita""", "core", "RV32I; x0 is zero"],
            ["""Registri u pokretnom zarezu f0–f31""", """32 × 32 bita""", "core, VPU, STU", "scalars"],
            ["""Vektorski registri v0–v31""", """32 × 2048 bita (64 × FP32)""", "VPU", """0.3: bilo 512 bita; v0 je maska za VSEL"""],
            ["""Dužina vektora vl""", """7 bita""", "VSETVL", "0.3: 1–64, reset 64"],
            ["""Deskriptori tenzora td0–td7""", """8 × 128 bita""", """jezgro piše, jedinice čitaju""", """zahvataju se kada se nalog izda"""],
            ["""Akumulatori acc0, acc1 po nizu""", "2 × 2 × (256 × 64 × FP32)", "MX0, MX1", """po 64 KB, 256 KB po polju"""],
            ["""Težine niza, aktivne i u senci""", """2 × (64 × 64) po nizu""", "MX.LDW, MX.SWAP", """senka se puni dok niz računa"""],
            ["""Konfiguracija epiloga""", """po nizu""", "MX.CFG", """act, bias, skala, operacija nad redom, skala kolone"""],
            ["""Semafori sem0–sem15""", """16 × 8 bita""", """sve jedinice, NoC, jezgro""", """sem0 je nulti; prekoračenje iznad 255 izaziva izuzetak"""],
            ["CSRs", """vidi ispod""", "core", """standardni prostor Zicsr"""]]
    s.append(tbl(rows, [4.4, 4.0, 3.4, 5.2], fs=6.9))
    s.append(P("""<b>Deskriptor tenzora.</b> 128 bita; nacrt 0.3 koristi 8 rezervisanih bitova da proširi scale_off:""", body))
    s += [D.BitFields([("""Deskriptor tenzora""", [("scale_off (24, signed)", 24, True), ("lay", 4, False), ("dt", 4, True),
                                             ("stride", 24, False), ("cols", 16, False), ("rows", 16, False), ("""base (40 bita)""", 40, True)])], 128,
                      ("""Slika 4.""", """Deskriptor tenzora, 128 bita. Nacrt 0.3: scale_off ima 24 bita, sa znakom, u bajtovima.""")), Spacer(1, 4)]
    rows = [["""Polje""", """Bitovi""", """Značenje"""],
            ["base", "40", """početna adresa (odeljak 7)"""],
            ["rows, cols", "2 × 16", """oblik bloka u elementima"""],
            ["stride", "24", """bajtova između redova"""],
            ["dt", "4", """tip podataka"""],
            ["layout", "4", """bit 0 = T (element (r, c) na base + c·stride + r·size); bitovi 3:1 rezervisani"""],
            ["scale_off", "24", """0.3: pomeraj tabele skala blokova od baze u bajtovima, sa znakom (±8 MB); bilo 16 bita bez znaka. Tabela je gusta i po redovima: jedna skala po bloku od 16 (NVFP4) ili 32 (MXFP4) uzastopna elementa reda, rows × cols / blok bajtova, nezavisno od stride"""]]
    s.append(tbl(rows, [2.2, 1.4, CW - 3.6], fs=6.9))
    s.append(P("""<b>Parovi deskriptora za gather i scatter.</b> DMA.GATHER i DMA.SCATTER koriste tdN za jedan blok i tdN+1 za U32 tabelu pomeraja. <b>Broj stavki je n = rows × cols deskriptora tabele</b> (0.3 to kaže izričito), a odredište gather-a mora imati tačno n × redova bloka, inače nalog izaziva SHAPE. Za FP4 blokove svaki sakupljeni blok donosi svoju tabelu skala sa adrese baza bloka + scale_off i upisuje je gusto na dst.base + dst.scale_off.""", body))
    s.append(P("""<b>Upravljački i statusni registri.</b> U opsegu 0x7C0–0x7FF koji RISC-V ostavlja proširenjima:""", body))
    rows = [["CSR", """Adresa""", """Sadržaj"""],
            ["xcry_tileid", "0x7C0", """0.3: [4:0] polje, [7:5] čip, [15:8] NTILES; samo za čitanje"""],
            ["xcry_fcsr", "0x7C1", """zaokruživanje, zasićenje, FTZ, trajne zastavice"""],
            ["xcry_status", "0x7C2", """bitovi zauzetosti jedinica, bitovi greške po redu"""],
            ["xcry_ecc", "0x7C3", """brojevi ispravljenih i neispravljivih ECC grešaka, poslednja adresa"""],
            ["xcry_pwr", "0x7C4", """gašenje takta jedinica, nivo snage polja"""],
            ["xcry_trap", "0x7C5", """uzrok, jedinica i red poslednjeg izuzetka jedinice (odeljak 8)"""],
            ["xcry_mcast", "0x7C6", """maska polja za NOC.MCAST (NTILES bitova)"""],
            ["xcry_wdog", "0x7C7", """0.3: granica watchdog-a za svako čekanje, u jedinicama od 1.024 takta; 0 = isključeno"""],
            ["xcry_part", "0x7C8", """0.3: id particije, polje ga samo čita"""],
            ["xcry_epc", "0x7C9", """0.3: PC izdavanja naloga koji je izazvao poslednji izuzetak jedinice"""],
            ["xcry_cyc, xcry_mxbusy, xcry_dmabytes", "0x7D0–0x7D2", """taktovi, taktovi zauzetosti MX0, preneti bajtovi"""],
            ["xcry_hpm3 … xcry_hpm7", "0x7D3–0x7D7", """0.3: zauzetost MX1, STU, VPU, taktovi zastoja jezgra, taktovi sukoba banaka SRAM-a"""]]
    s.append(tbl(rows, [4.6, 2.2, CW - 6.8], fs=6.9))

    # ============================================================ 05 encoding
    s += SEC("05", """Format i kodiranje instrukcija""")
    s.append(P("""Sve Xcry instrukcije su široke 32 bita i nalaze se u prostorima opkodova custom-0, custom-1 i custom-2. Nacrt 0.3 otvara jednu novu klasu: custom-2 sa funct3 = 3, format A, za asinhroni STU.""", body))
    rows = [["""Prostor""", """Opkod [6:0]""", "funct3 = class"],
            ["custom-0", "0001011 (0x0B)", "0 descriptors · 1 DMA · 2 array MX0 · 3 array MX1"],
            ["custom-1", "0101011 (0x2B)", """0 VPU aritmetika i poređenje · 1 VPU memorija, redukcije, VSETVL, VTOPK"""],
            ["custom-2", "1011011 (0x5B)", """0 STU sinhrono · 1 sinhronizacija · 2 NoC · <b>3 STU asinhrono (novo)</b>"""],
            ["custom-3", "1111011 (0x7B)", "reserved"]]
    s.append(tbl(rows, [2.2, 3.0, CW - 5.2], fs=7.0))
    s += [D.BitFields([("""Format A (asinhroni)""", [("op", 3, True), ("w", 4, True), ("rs2", 5, False), ("rs1", 5, False),
                                                    ("funct3", 3, False), ("s", 5, True), ("opcode", 7, False)]),
                       ("""Format R (sinhroni)""", [("funct7", 7, False), ("rs2", 5, False), ("rs1", 5, False),
                                                   ("funct3", 3, False), ("rd", 5, False), ("opcode", 7, False)]),
                       ("""Format I (neposredni)""", [("sub", 4, False), ("arg", 8, False), ("rs1", 5, False),
                                                 ("funct3", 3, False), ("rd", 5, False), ("opcode", 7, False)])], 32,
                      ("""Slika 5.""", """Tri formata. Crveno: polja koja dodaje format A (operacija, semafor koji se čeka, semafor koji se javlja)."""), h=58), Spacer(1, 4)]
    s.append(P("""Format A: w je semafor koji nalog čeka (P pre početka; 0 = ne čeka), s semafor koji uvećava kad završi (0 = nijedan; za NOC.* je na odredišnom polju). Formati R i I su standardni. Svaki kod dolazi iz isa/xcry.yaml; test kodira i dekodira svaku instrukciju sa slučajnim poljima i proverava da su kodovi jedinstveni. Primer: MX0.MM acc0, td1, s=2, w=1 = 0x6200A10B. <b>0.3.2:</b> polje ima 32 semafora; w (4 bita) doseže sem0–sem15, s (5 bita) i SEM.* dosežu sem0–sem31. csrr / csrw pristupaju Xcry CSR registrima.""", body))

    # ============================================================ 06 instructions
    s += SEC("06", """Instrukcije po grupama""")
    s.append(P("""Xcry 0.3.5 ima 55 instrukcija u devet klasa: 14 asinhronih i 41 sinhronu; sa dve kopije svake instrukcije niza asembler zna 63 mnemonika. Nove ili izmenjene stavke označene su sa 0.3 ili 0.3.1. P(w) znači čekaj semafor w i umanji ga; V(s) znači uvećaj s. Ceo pseudokod je u isa/XCRY_REFERENCA.md.""", body))
    s.append(P("""6.1 Deskriptori (sinhrono, 1 takt)""", h3))
    s.append(tbl([["""Instrukcija""", """Operandi""", """Pseudokod"""],
                  ["TD.SET", "td (rd), x (rs1), field (arg)", """td[rd].polje = x[rs1]; 0.3: scale_off se proširuje znakom sa 24 bita"""],
                  ["TD.LD", "td (rd), x (rs1)", "td[rd] = SRAM[x[rs1] .. +16]"],
                  ["TD.ADV", "td (rd), x (rs1)", """td[rd].base += x[rs1] (40 bita)"""]], [2.4, 4.6, CW - 7.0], fs=6.9))
    s.append(P("""6.2 DMA (asinhrono, red DMA)""", h3))
    s.append(tbl([["""Instrukcija""", """Operandi""", """Pseudokod"""],
                  ["DMA.2D", "td_dst (rs2), td_src (rs1), s=, w=", "P(w); dst[r][c] = cvt(src[r][c]); V(s)"],
                  ["DMA.GATHER", "td_dst (rs2), td_src (rs1), s=, w=", """P(w); tab = td[rs1+1]; n = tab.rows × tab.cols; za i &lt; n: blok(src.base + tab[i]) → dst redovi [i·R, i·R+R); V(s)"""],
                  ["DMA.SCATTER", "td_dst (rs2), td_src (rs1), s=, w=", """P(w); tab = td[rs2+1]; n = tab.rows × tab.cols; za i &lt; n: src redovi [i·R, i·R+R) → blok(dst.base + tab[i]); V(s)"""]],
                 [2.4, 4.6, CW - 7.0], fs=6.9))
    s.append(P("""6.3 Sistolički nizovi (asinhrono; MX0.* i MX1.*)""", h3))
    s += [D.Systolic(("""Slika 7.""", """Niz sa stacionarnim težinama. Nacrt 0.3: ulaz se oslobađa posle M taktova; upisi koriste port akumulatora.""")), Spacer(1, 4)]
    s.append(tbl([["""Instrukcija""", """Red""", """Operandi""", """Pseudokod i vreme"""],
                  ["MXn.CFG", "drain", "x (rs1), f (rs2)", "epilogue = {act x[1:0], bias x[2] td x[5:3], scale x[6] f[rs2], 0.3: rowop x[8:7] "
                   "(0 none, 1 OSM, 2 NORM, 3 ROWSCALE), stat td x[11:9], column scale x[12] td x[15:13], 0.3.1: mask x[17:16]}"],
                  ["MXn.LDW", "compute", "td_w (rs1)", """senka = dekvant(td_w), dopunjeno nulama do 64×64 (FP4: do 128×64, dve težine po ćeliji, 0.3.5); 64 takta na portu težina"""],
                  ["MXn.SWAP", "compute", "—", """aktivne ↔ senka posle poslednjeg LDW; 0.3: zamena putuje sa talasom aktivacija, pa čeka samo da prethodni MX.MM uđe (M taktova), ne da završi"""],
                  ["MXn.MM", "compute", "acc (rs2), td_a (rs1)", """acc[0:M] += dekvant(A) @ aktivne (M ≤ 256, K ≤ 64; 0.3.5: K ≤ 128 kad su oba operanda FP4); 0.3: drži ulaz M taktova, rezultat posle M + 127"""],
                  ["MXn.ZERO", "compute", "acc (rs2)", """acc = 0; uređeno iza ranijih upisa tog akumulatora"""],
                  ["MXn.ST", "drain", "td_dst (rs1), acc (rs2)", """Y = acc·scale·colscale + bias; operacija nad redom; act; konverzija; M taktova na portu za pražnjenje (+8 sa operacijom nad redom); ne blokira niz"""],
                  ["MXn.RSCALE", "drain", "td_stat (rs1), acc (rs2)", """0.3, novo: acc[r, :] *= stat[r].alpha; M + 8 taktova"""],
                  ["MXn.MMZ", "compute", "acc (rs2), td_a (rs1)", """0.3.1, novo: kao MX.MM, ali prepisuje pločicu umesto da sabira; MX.ZERO nije potreban"""]],
                 [2.0, 1.4, 3.2, CW - 6.6], fs=6.7))
    s.append(P("""<b>Pločice akumulatora (0.3.1).</b> Operand akumulatora bira pločicu od 64 reda: acc<i>n</i> je akumulator <i>n</i> mod 2 od reda 64·⌊<i>n</i>/2⌋, pa acc0 i acc1 zadržavaju značenje iz 0.3, a acc2–acc7 imenuju niže pločice. Nalog koristi redove od svog prvog reda do prvi red + M; tabela stanja blokira samo naloge čiji se redovi preklapaju. Jedan niz tako može držati osam nezavisnih rezultata 64 × 64, ili rekurentno stanje 128 × 128 u dva akumulatora dok četiri pločice ostaju slobodne. MX.ZERO na acc<i>n</i> briše od njenog prvog reda do kraja.""", body))
    s.append(P("""<b>Trougaona maska (0.3.1).</b> MX.CFG bitovi 17:16 biraju masku koja se primenjuje posle skale, skale kolone i bias-a: 1 zadržava kolonu ≤ red, 2 zadržava kolonu &lt; red. Maskirani elementi postaju 0, ili −∞ kada je operacija nad redom online softmax, što daje kauzalni attention za blokove prefill-a bez prolaza kroz VPU.""", body))
    s.append(P("""<b>Online softmax u epilogu (rowop = OSM).</b> Deskriptor statistike drži jedan red od 16 bajtova po izlaznom redu: m (tekući maksimum), l (tekući zbir), alpha (poslednji faktor preskaliranja), rezervisano. Na MX.ST sa OSM, za svaki red r: Y = acc·scale, m' = max(m, max Y), P = exp(Y − m'), alpha = exp(m − m'), l' = l·alpha + ΣP; P se upisuje u odredišnom tipu, a (m', l', alpha) nazad u statistiku. Port za pražnjenje ima 64 exp jedinice, stablo maksimuma i stablo zbira po nizu, pa jedan red prolazi po taktu. NORM na kraju deli svaki red sa l.""", body))
    s.append(P("""6.4 Vektorska jedinica (sinhrono, 64 FP32 trake)""", h3))
    s.append(tbl([["""Instrukcija""", """Operandi""", """Pseudokod"""],
                  ["VADD, VSUB, VMUL, VFMA, VMAX, VMIN", "v, v, v", "element-wise; VFMA: v[rd] += v[rs1]·v[rs2]"],
                  ["VADD.F, VSUB.F, VMUL.F, VFMA.F", "v, v, f", """drugi operand je skalar"""],
                  ["VEXP, VRSQRT, VRCP, VSILU, VGELU", "v, v", """transcendentna, 4 takta za 64 trake"""],
                  ["VCMPLT, VCMPEQ", "v, v, v", """0.3: v[rd][i] = 1.0 ako je tačno, inače 0.0"""],
                  ["VSEL", "v, v, v", "0.3: v[rd][i] = v0[i] ≠ 0 ? v[rs1][i] : v[rs2][i]"],
                  ["VLD, VST", "v, td, x", """elementi x … x+vl−1 bloka; 128 bajtova po taktu"""],
                  ["VREDMAX, VREDSUM", "f, v", """preko vl traka, fiksan redosled stabla"""],
                  ["VREDARGMAX", "x, v", """0.3: indeks prvog maksimuma preko vl traka"""],
                  ["VTOPK", "v, v, x", """0.3: spaja (v[rs1][i], x[rs2]+i) u sortiranih top-16 u v[rd] (vrednosti) i v[rd+1] (indeksi); 4 takta"""],
                  ["VBCAST", "v, f", """svih 64 traka"""],
                  ["VQUANT.NV4", "v, td, x", """svakih 16 traka → jedan NVFP4 blok sa FP8 skalom"""],
                  ["VSETVL", "x, x", "0.3: vl = min(x[rs1], 64); x[rd] = vl"]], [5.3, 1.8, CW - 7.1], fs=6.8))
    s.append(P("""Ruter top-10 preko 512 eksperata traži 8 VLD + 8 VTOPK, oko 50 taktova po tokenu; test test_vtopk_router_top10_of_512 ga proverava prema NumPy-ju. Propusnost VPU-a sada je 128 FLOP po taktu po polju, 2,8 TFLOPS FP32 po čipu, odnos 128:1 prema nizovima umesto 512:1.""", body))
    s.append(P("""6.5 Jedinica stanja""", h3))
    s.append(tbl([["""Instrukcija""", """Format""", """Operandi""", """Pseudokod"""],
                  ["STU.GDN", "A, async", "td_n (rs1), td_g (rs2), s=, w=",
                   """0.3: S = td[n], K, V, Q = td[n+1..n+3] (T × d), O = td[n+4]; g = td[rs2] (T × 2: alpha, beta). Za t &lt; T: S = αS; u = S k; S += β (v − u) kᵀ; o = S q. Jedan prolaz kroz redove S; S se čita i piše jednom."""],
                  ["STU.LD, STU.ST, STU.SCALE, STU.RANK1, STU.DELTA, STU.QRY", "R, sync", """kao u 0.2""", """zadržano za Mamba-2 i za testove"""]],
                 [3.6, 1.6, 3.4, CW - 8.6], fs=6.8))
    s.append(P(f"""<b>Zašto radi jedan prolaz.</b> Red i novog stanja zavisi samo od reda i starog stanja: u<sub>i</sub> = S<sub>i</sub>·k, S'<sub>i</sub> = α S<sub>i</sub> + β (v<sub>i</sub> − α u<sub>i</sub>) kᵀ, o<sub>i</sub> = S'<sub>i</sub>·q. STU dovodi redove iz SRAM-a, primeni svih T tokena na red dok je u jedinici i vrati ga. Skaliranje α čuva se kao tekući faktor reda i primenjuje jednom pri upisu, pa token košta 3 množenja-sabiranja po elementu stanja (S·k, S·q, ažuriranje ranga 1) umesto 4, a stanje prelazi port SRAM-a jednom po instrukciji, ne dvaput po tokenu. Širina STU-a W je broj FP32 traka za množenje-sabiranje po polju (odluka 1: W = 128); vreme po instrukciji = T · ⌈3·d<sub>k</sub>·d<sub>v</sub> / W⌉ + 16 taktova.""", body))
    rows = [["""Tokena T po instrukciji""", """W (MAC trake)""", """Niz iz nacrta 0.2 (LD, SCALE, DELTA, QRY, ST)""", """Nacrt 0.3 STU.GDN""", """Ubrzanje"""]]
    for t in (1, 4, 16):
        for w in (64, 128, 256):
            a, b = gd[(t, w)]
            rows.append([str(t), str(w), f"""{n0(a)} takt. ({n0(round(a / t))} po tokenu)""", f"""{n0(b)} takt. ({n0(round(b / t))} po tokenu)""", f"{a / b:.2f}×"])
    s.append(tbl(rows, [3.0, 2.0, 5.4, 4.4, 2.2], ["l", "r", "r", "r", "r"], fs=6.8, hl=(5,)))
    s.append(P("""Izmereno u xcrysim-u, glava 128 × 128, FP16 stanje. Isti broj množača na obe strane, pa dobitak nije više hardvera: to su uklonjeni prolazi učitavanja i upisa (dekodiranje, T = 1: 2×) i četvrto množenje (T = 16: 1,4×). T = 4 je korak dekodiranja sa tri spekulativna tokena (MTP), slučaj koji koristi model agenata.""", small))
    s.append(P("6.6 Synchronisation (synchronous)", h3))
    s.append(tbl([["""Instrukcija""", """Operandi""", """Pseudokod"""],
                  ["SEM.WAIT", "sem (arg)", """P(sem): čekaj dok je sem = 0, zatim umanji; važi watchdog"""],
                  ["SEM.SIGNAL", "sem (arg)", "V(sem) locally"],
                  ["SEM.SIGNAL.R", "sem (arg), x (rs1)", """V(sem) na polju x[rs1][4:0] čipa x[rs1][7:5] ako je x[rs1][8] = 1, inače na ovom čipu; 0.3: oslobađanje svih završenih naloga i upisa jezgra (odeljak 7)"""],
                  ["BAR", "x (rs1)", """barijera preko polja iz maske x[rs1]; semantika u odeljku 7"""],
                  ["FENCE.ACC", "—", """čekaj dok svaki red polja ne bude prazan i svaki nalog završen"""]], [2.6, 3.2, CW - 5.8], fs=6.9))
    s.append(P("""6.7 Mreža na čipu (asinhrono, red DMA)""", h3))
    s.append(tbl([["""Instrukcija""", """Operandi""", """Pseudokod"""],
                  ["NOC.SEND", "td_dst (rs2), td_src (rs1), s=, w=", """P(w); kopija u drugo polje (ovog ili drugog čipa, sa adrese iz td_dst); V(s) na odredišnom polju"""],
                  ["NOC.MCAST", "td_dst (rs2), td_src (rs1), s=, w=", """P(w); kopija na istu lokalnu adresu u svako polje iz xcry_mcast (ovaj čip); V(s) na svakom"""]],
                 [2.4, 4.6, CW - 7.0], fs=6.9))

    # ============================================================ 07 memory
    s += SEC("07", """Memorijski model""")
    s.append(P("""Softver vidi jedan 40-bitni adresni prostor. Nacrt 0.3 dodaje prozore za polja i LPDDR5X drugih čipova (odeljak 10). Polja nemaju keš podataka, pa nema problema koherentnosti; redosled određuju semafori, barijere i ograde.""", body))
    rows = [["""Oblast""", """Adrese""", """Veličina""", """Pristupa"""],
            ["""Lokalni SRAM""", "0x00_0000_0000 – 0x00_0027_FFFF", "2.5 MB", """jezgro (load/store) i sve jedinice polja"""],
            ["""Polja ovog čipa""", """0x01_0000_0000 + polje × 0x0100_0000""", "NTILES × 16 MB window", "DMA, NOC.*, semaphores"],
            ["""Polja drugih čipova""", """0x02_0000_0000 + čip × 0x2000_0000 + polje × 0x0100_0000""", """8 čipova × 32 polja""", """DMA, NOC.SEND preko veze između čipova"""],
            ["""Lokalni LPDDR5X""", "0x80_0000_0000 – 0x8F_FFFF_FFFF", "64 GB", """samo DMA"""],
            ["""LPDDR5X drugih čipova""", """0x90_0000_0000 + čip × 0x10_0000_0000""", "up to 7 × 64 GB", """samo DMA, preko veze između čipova"""],
            ["""Memorija instrukcija""", """nije u prostoru podataka""", """64 KB po polju""", """učitava je KERNEL_LAUNCH (odeljak 9)"""]]
    s.append(tbl(rows, [3.0, 6.0, 3.2, 4.8], fs=6.8))
    s += [D.AddressMap(("""Slika 9.""", """Adresni prostor u nacrtu 0.3: jezgro doseže samo lokalni SRAM; sve ostalo ide preko DMA.""")), Spacer(1, 6)]
    s.append(P("""<b>Banke SRAM-a.</b> 32 banke od 80 KB, prepletene na 64 bajta. Kompajler raspoređuje banke (odluka 8 nacrta 0.2: oko 0,97 iskorišćenja polja sa raspodelom i dvostrukim baferima, 0,52–0,74 bez njih).""", body))
    s.append(P("""7.1 Pravila redosleda""", h3))
    s.append(P("""Nacrt 0.2 je uređivao naloge unutar jednog polja. Nacrt 0.3 dodaje šta se dešava između polja, čipova i memorijskih kontrolera. Model je release/acquire na semaforima, ista ideja kao RISC-V RVWMO sa ogradama, ali su semafori jedini objekti sinhronizacije:""", body))
    s += N(["""Nalozi jednog reda počinju redom izdavanja. Unutar niza, tabela stanja akumulatora čuva redosled programa između reda računanja i reda pražnjenja (odeljak 2).""",
            """Nalog čita ulaze kada počne i piše izlaze pre nego što završi. <b>Nalog je završen tek kada su svi njegovi upisi izvršeni</b>: potvrdio ih je lokalni SRAM, odredišno polje ili LPDDR5X kontroler koji poseduje adresu (upise bez čekanja potvrđuje kontroler, ne DRAM čip). Tek tada uvećava s.""",
            """<b>Release.</b> Uvećanje semafora (V iz naloga, SEM.SIGNAL, SEM.SIGNAL.R) oslobađa svaki upis svakog naloga istog polja koji je završen pre njega i svaki upis jezgra pre njega u redosledu programa.""",
            """<b>Acquire.</b> Uzimanje semafora (P iz naloga, SEM.WAIT) pribavlja: sve što je oslobodio odgovarajući V vidljivo je nalogu ili instrukciji koja ga je uzela, u bilo kom polju i bilo kojoj oblasti memorije, uključujući LPDDR5X koji je pisalo drugo polje.""",
            """Nalozi različitih redova nisu uređeni osim preko semafora. Dva naloga bez semafora između njih mogu se završiti bilo kojim redom, čak i ako pišu isti LPDDR5X kanal.""",
            """Sinhrona instrukcija jezgra vidi upise svakog naloga završenog pre nje.""",
            """FENCE.ACC čeka dok se svaki nalog polja ne završi; to je release za SEM.SIGNAL.R posle nje.""",
            """NoC upisi u drugo polje postaju tamo vidljivi kada se uveća ciljni semafor (pravilo 3 primenjeno na NOC.SEND).""",
            """Upisi preko veze između čipova slede ista pravila; njihovo završavanje uključuje potvrdu veze."""])
    s.append(P(f"""<b>Primer: DMA upis u LPDDR koji vidi drugo polje.</b> Polje 3 upisuje blok u LPDDR5X sa DMA.2D s=1, zatim {mn('SEM.WAIT sem1')} i {mn('SEM.SIGNAL.R sem4, t0')} sa t0 = 7. Polje 7 izdaje DMA.2D sa w=4 koji čita istu adresu. Po pravilima 2–4 čita nove podatke, koji god memorijski kontroler ih drži.""", body))
    s.append(P("""7.2 Trke u hardveru""", h3))
    s.append(P("""Trka je greška programa: dok je nalog u toku, niko ne sme da piše ono što on čita niti da dira ono što on piše. Hardver ne otkriva trke. Nacrt 0.3 ograničava šta trka može da uradi, da bi RTL i verifikacija mogli to da testiraju:""", body))
    s += B(["""Pogrešnu vrednost mogu imati samo bajtovi koje obe strane diraju. Svaki takt od 64 bajta upisuje se atomski, pa čitanje u trci vidi, po taktu, staru ili novu vrednost; nikad mešavinu unutar takta, nikad drugu adresu.""",
            """Trka nikad ne kvari registre, deskriptore, semafore, redove ni stanje drugog polja, i nikad ne zaglavljuje jedinicu.""",
            """ECC se računa nad onim što je upisano, pa trka ne izaziva ECC greške.""",
            """FPGA prototip može imati opcioni detektor trka napravljen po istim pravilima kao detektor u simulatoru; proizvodni čip ga nema."""])
    s.append(P("""7.3 Semantika barijere (BAR)""", h3))
    s += B(["""Barijeru imenuje njena maska. Polje koje izvrši BAR sa maskom m čeka dok svako polje iz m ne izvrši BAR sa istim m u istoj generaciji; tada sva nastavljaju i generacija m se pomera.""",
            """Barijere se ponovo koriste: brzo polje može ući u generaciju g+1 maske m dok spora polja još izlaze iz generacije g; brojač generacija ih razdvaja (simulator to modeluje i test to proverava).""",
            """Različite maske su nezavisne barijere. Jedinica barijera prati najmanje 8 aktivnih maski po particiji; deveta čeka slobodno mesto. Polja u dve maske koje se preklapaju moraju do njih stići istim redom u svakom programu; inače watchdog hvata zaglavljivanje.""",
            """Maska mora sadržati polje koje izvršava i samo polja njegove particije; inače BAR izaziva ILLEGAL.""",
            """BAR je pun release i acquire za sva polja iz maske (kao SEM.SIGNAL.R + SEM.WAIT prema svakom članu).""",
            """BAR ne prelazi čipove. Barijere na nivou čipova koriste semafore preko veze između čipova ili kontroler."""])
    s.append(P("""7.4 NoC i memorijski kontroleri""", h3))
    rows = [["""Stavka""", """Specifikacija"""],
            ["""Topologija""", """2D mreža, 6 × 4 za 24 polja, 8 × 4 za 32 polja; jedan ruter po polju; kontroleri, PCIe i veze između čipova na ivicama"""],
            ["""Rutiranje""", """XY po dimenzijama, determinističko, bez zaglavljivanja na mreži"""],
            ["""Virtuelni kanali""", """tri virtuelne mreže: zahtevi, odgovori, upravljanje (semafori, barijera, prekidi). Zahtevi nikad ne mogu blokirati odgovore i upravljanje, čime nestaje zaglavljivanje protokola"""],
            ["""Širina veze""", """0.3.2 (D-009): 192 bajta po taktu u svakom smeru, isto i port svakog memorijskog kontrolera (bilo 64: do polja je stizalo samo oko 41 % propusnog opsega LPDDR5X, dodatak B.4); kašnjenje skoka 4 takta"""],
            ["LPDDR5X", """interfejs od 1.024 bita = 64 × 16-bitna kanala, grupisana u 8 kontrolera od 128 bita, 4 na severnoj i 4 na južnoj ivici"""],
            ["""Preplitanje adresa""", """fizička LPDDR adresa heširana preko 8 kontrolera u zrnima od 256 bajtova: kontroler = a[10:8] XOR a[13:11] XOR a[16:14]; DMA u nizu se ravnomerno raspoređuje"""],
            ["""Udeo po polju""", """oko 50 bajtova po taktu u proseku (vrednost iz simulatora); bez rezervacije po polju"""],
            ["""Redosled u NoC-u""", """nema ga između paketa različitih naloga; paketi jednog naloga mogu stići bilo kojim redom (pravilo 5)"""],
            ["""Kvalitet usluge""", """dva prioriteta po virtuelnoj mreži, kontroler ih bira po redu (dekodiranje ispred prefill-a)"""]]
    s.append(tbl(rows, [3.0, CW - 3.0], fs=6.8))
    s.append(P("""7.5 Straničeni KV keš i ECC""", h3))
    s.append(P("""KV keš u stranicama od 16 tokena, sakuplja ga DMA.GATHER preko tabele stranica u lokalnom SRAM-u (slika 10). SRAM i LPDDR5X imaju SECDED ECC; neispravljiva greška izaziva ECC_UE (odeljak 8).""", body))
    s += [D.PagedKV(("""Slika 10.""", """Straničeni KV keš: tabela pomeraja vodi DMA.GATHER do rasutih stranica.""")), Spacer(1, 6)]
    s.append(P("""7.6 Zaštita memorije""", h3))
    s.append(P("""Nacrt 0.2 nije imao zaštitu: svaki DMA je mogao da dosegne svih 64 GB. Po odluci 2 (odeljak 13) čip ima <b>particije sa DMA prozorima</b>. Kontroler dodeljuje svako polje particiji (xcry_part) i učitava do 8 prozora (baza, granica, čitanje/pisanje) po polju. Svaki DMA, NOC nalog i nalog udaljenog semafora proverava se pri izdavanju prema prozorima, preko raspona deskriptora koji jedinica ionako računa; promašaj izaziva PROT. Polja u različitim particijama ne mogu javljati semafore jedna drugima niti ulaziti u tuđe barijere. Nema tabele stranica, pa kašnjenje ostaje fiksno.""", body))

    # ============================================================ 08 exceptions
    s += SEC("08", """Izuzeci, watchdog i oporavak""")
    s.append(P("""Nacrt 0.2 je ostavio otvorenim precizne naspram nepreciznih izuzetaka. Nacrt 0.3 odlučuje: <b>sinhrone instrukcije izazivaju precizne izuzetke; asinhroni nalozi neprecizne, označene PC-jem izdavanja</b>. Tako rade GPU-ovi, a košta jedan PC registar po mestu u redu.""", body))
    rows = [["""Kod""", """Ime""", """Izaziva ga""", """Vrsta""", """Posledica"""],
            ["0x01", "ILLEGAL", """rezervisano kodiranje, indeks td van opsega, STU.GDN n > 3, loša maska BAR""", "precise", """standardni izuzetak nedozvoljene instrukcije"""],
            ["0x02", "RANGE", """raspon deskriptora van svake oblasti, pristup jezgra van lokalnog SRAM-a""", "precise (core) / imprecise (unit)", """nalog nije počeo"""],
            ["0x03", "PROT", """raspon van DMA prozora polja, semafor ili barijera van particije""", "imprecise", """nalog nije počeo"""],
            ["0x04", "ALIGN", """FP4 blok sa neparnim brojem kolona, VQUANT van granice od 16 elemenata, vl nije umnožak od 16""", "precise / imprecise", """nalog nije počeo"""],
            ["0x05", "SHAPE", """MX.MM M > 256 ili K > 64 (128 za FP4 × FP4), LDW > 64 × 64 (128 × 64 za FP4), broj kod GATHER × redovi ≠ dst.rows""", "imprecise", """nalog nije počeo"""],
            ["0x06", "ECC_UE", """neispravljiva greška u SRAM-u, akumulatoru ili LPDDR5X""", "imprecise", """polje staje; javlja se kontroleru i domaćinu"""],
            ["0x07", "SEM_OVF", """semafor uvećan iznad 255""", "imprecise", """semafor se zasićuje, red staje"""],
            ["0x08", "WDOG", """svako čekanje duže od xcry_wdog""", "precise (core)", """izuzetak jezgra; redovi zadržavaju stanje"""],
            ["0x09", "NOC_ERR", """odredišno polje zaustavljeno, u resetu ili u drugoj particiji""", "imprecise", """nalog se završava greškom, bez upisa"""],
            ["0x0A", "LINK_ERR", """veza između čipova je pala ili je isteklo vreme""", "imprecise", """kao NOC_ERR"""]]
    s.append(tbl(rows, [1.0, 1.7, 6.6, 2.6, CW - 11.9], fs=6.5))
    s.append(P("""<b>Neprecizni izuzeci jedinica.</b> Kada nalog ne uspe, njegov red staje: nalog koji nije uspeo i svaki kasniji nalog u tom redu ne počinju. Nalozi koji već rade završavaju se. Jedinica upisuje uzrok, jedinicu i red u xcry_trap, a PC izdavanja u xcry_epc, postavlja bit greške u xcry_status i podiže lokalni prekid 16 + jedinica na jezgru. Ostali redovi nastavljaju dok jezgro ne prihvati prekid. Rukovalac može da čita stanje, upiše poruku za domaćina i izvrši WFI; zaustavljeni red ne može ponovo da pokrene. Zastavice pokretnog zareza nikad ne izazivaju izuzetak.""", body))
    s.append(P("""<b>Watchdog.</b> xcry_wdog postavlja granicu, u jedinicama od 1.024 takta, za svako čekanje: SEM.WAIT, BAR, FENCE.ACC, pun red i čelo reda koje čeka svoj semafor w. Iznad granice jezgro dobija WDOG, sa PC-jem čekanja u mepc. Kontroler vodi drugi nivo: ako polje ne javi završetak ili izuzetak u vremenskoj granici kernela zadatoj pri pokretanju, kontroler proglašava kernel zaglavljenim.""", body))
    s.append(P("""<b>Oporavak je po kernelu, ne po polju.</b> Zaglavljeno polje ili polje sa greškom obično ostavlja partnere da čekaju njegove semafore, pa kontroler rešava ceo kernel: zaustavlja svako polje iz maske kernela (TILE_HALT), prazni ili odbacuje njihove redove, briše semafore, stanje barijera i akumulatore, resetuje polja (TILE_RESET), upisuje zapis o grešci i podiže MSI-X. NoC paketi na putu ka polju u resetu se odbacuju i broje. Ostale particije nastavljaju da rade. Reset jednog polja dostupan je i preko BAR0, za pokretanje i testove.""", body))
    s.append(P("""<b>Simulirano (0.3.2).</b> Chip(traps=True) izaziva RANGE, SHAPE, PROT, SEM_OVF, WDOG, NOC_ERR, LINK_ERR i ILLEGAL kao gore; Chip.recover(mask) i Chip.restart() modeluju kontroler. Testovi proveravaju zaustavljanje reda, xcry_epc, PC watchdog-a i da druga particija nastavlja da radi dok se kernel oporavlja.""", small))

    # ============================================================ 09 host
    s += SEC("09", """Veza sa domaćinom, upravljanje čipom i pokretanje""")
    s.append(P("""Domaćin ne upravlja poljima instrukciju po instrukciju. Puni kružni bafer komandi od 64 bajta u svojoj memoriji i zvoni doorbell u PCIe prozoru BAR0. Po odluci 3, komande čita kontroler čipa (jezgro CVA6 RV64 sa sopstvenim SRAM-om); sva polja ostaju ista.""", body))
    s += [D.HostRing(("""Slika 11.""", """Red komandi domaćina: jedan upis u doorbell pokreće dohvatanje celog niza komandi.""")), Spacer(1, 4)]
    rows = [["""Komanda""", """Polja""", """Dejstvo"""],
            ["KERNEL_LAUNCH", """adresa programa, maska polja, adresa argumenata, semafor završetka, vremenska granica""",
             """učitava program u memoriju instrukcija polja iz maske (multicast), postavlja registre iz argumenata, pokreće jezgra"""],
            ["DMA_H2D / DMA_D2H", """adresa domaćina, adresa čipa, dužina""", """prenos između memorije domaćina i LPDDR5X"""],
            ["WAIT_EVENT", "event, value", """sledeća komanda čeka događaj"""],
            ["SIGNAL_EVENT", "event", """označava događaj kada je svaka ranija komanda gotova"""],
            ["QUERY", """adresa odgovora""", """upisuje status polja, brojače i ECC u memoriju domaćina"""],
            ["PARTITION", """id particije, maska polja, DMA prozori, id-ovi redova""", """0.3: podešava particiju; samo iz privilegovanog reda 0"""]]
    s.append(tbl(rows, [2.8, 5.6, CW - 8.4], fs=6.8))
    s.append(P("""9.1 Mapa registara BAR0 (novo u 0.3)""", h3))
    rows = [["""Pomeraj""", """Registar""", """Pristup""", """Sadržaj"""],
            ["0x0000", "ID", "R", """proizvođač, familija K1, revizija, verzija ISA 0.3"""],
            ["0x0008", "CAPS", "R", """NTILES, nizova po polju, širina STU W, id čipa, portovi veza između čipova, veličina LPDDR-a"""],
            ["0x0010", "CHIP_STATUS", "R", """stanje pokretanja (RESET, ROM, FW, MEM_INIT, READY, ERROR), poslednja greška"""],
            ["0x0018", "CHIP_CTRL", "RW", """meki reset čipa, zaustavljanje kontrolera, uključenje debug-a"""],
            ["0x0020", "TILE_RESET", "W1S", """bit po polju: drži u resetu; upis 0 oslobađa"""],
            ["0x0028", "TILE_HALT", "W1S", """bit po polju: zaustavi jezgro i ne pokreći nove naloge"""],
            ["0x0030", "TILE_STATUS", "R", """2 bita po polju: miruje, radi, izuzetak, zaustavljeno"""],
            ["0x0100–0x01FF", "DOORBELL[16]", "W", """16 bajtova po redu: novi indeks repa"""],
            ["0x0200–0x03FF", "QUEUE_CFG[16]", "RW", """baza prstena, veličina, adresa za povratni upis glave, particija, prioritet"""],
            ["0x0400–0x04FF", "MSIX_MAP", "RW", """klasa događaja → MSI-X vektor"""],
            ["0x0800", "IRQ_STATUS / IRQ_MASK", "RW1C / RW", """kernel gotov, greška, ECC, watchdog, veza"""],
            ["0x1000", "WDOG_CFG", "RW", """podrazumevani watchdog polja, vremenska granica kernela u kontroleru"""],
            ["0x1100–0x17FF", "PARTITION[8]", "R", """trenutne particije (upisuje kontroler)"""],
            ["0x2000–0x20FF", "LINK[3]", "R", """stanje veze između čipova, greške, trake"""],
            ["0x3000–0x3FFF", "PERF", "R", """snimak brojača po polju"""],
            ["0x4000–0x40FF", "DMI", "RW", """most ka RISC-V Debug Module Interface"""],
            ["0x8000–0xFFFF", "MAILBOX", "RW", """poruke između drajvera i firmvera kontrolera"""]]
    s.append(tbl(rows, [2.6, 3.4, 1.6, CW - 7.6], fs=6.7))
    s.append(P("""BAR2 je prozor od 256 MB u LPDDR5X sa pomerljivom bazom, za debug i male prenose; veliki podaci idu DMA komandama.""", small))
    s.append(P("""9.2 Reset, pokretanje i inicijalizacija (novo u 0.3)""", h3))
    s += N(["""<b>RESET.</b> Uključenje napajanja ili PERST#. Polja se drže u resetu; kontroler kreće iz ROM-a na čipu.""",
            """<b>ROM.</b> ROM podiže taktove, čita sliku firmvera iz SPI flash-a i proverava njen potpis (opciono bezbedno pokretanje).""",
            """<b>FW.</b> Firmver trenira LPDDR5X PHY i podiže PCIe vezu. Konfiguracioni prostor PCIe-a mora odgovoriti u granici PCIe specifikacije, pa treniranje veze radi iz ROM-a paralelno sa treniranjem LPDDR-a.""",
            """<b>MEM_INIT.</b> Svaki SRAM, akumulator i memorija instrukcija upisuju se nulama preko DMA, da bi ECC bio ispravan (2,5 MB po polju sa 64 bajta po taktu, oko 45 µs, sva polja paralelno). Veze između čipova se treniraju.""",
            """<b>READY.</b> CHIP_STATUS javlja READY; drajver podešava redove i particije. Polja izlaze iz reseta samo za KERNEL_LAUNCH."""])
    s.append(P("""<b>Stanje polja posle reseta.</b> pc = početak memorije instrukcija; x, f, v, td = 0; vl = 64; semafori 0; redovi prazni; akumulatori 0; epilog = nijedan; xcry_fcsr = RNE, zasićenje, FTZ isključen; xcry_wdog = vrednost iz WDOG_CFG.""", body))
    s.append(P("""9.3 Memorija instrukcija (odlučeno u 0.3)""", h3))
    s.append(P("""Nacrt 0.2 je na jednom mestu pominjao keš instrukcija, a na drugom učitavanje u njega. Nacrt 0.3 odlučuje: svako polje ima <b>SRAM instrukcija od 64 KB</b>, ne keš. KERNEL_LAUNCH ga puni multicast-om pre nego što jezgro krene. Nema promašaja instrukcija, pa vreme ostaje predvidljivo; kernel veći od 64 KB koristi preklapanja koja DMA učitava u neaktivnu polovinu. Cena: 1,5 MB SRAM-a po čipu, oko 2,4 mm² na 22 nm (procena sa 1,6 mm² po MB iz modela).""", body))
    s.append(P("""9.4 Debug i brojači performansi""", h3))
    s += B(["""<b>Debug.</b> RISC-V Debug Specification 1.0: jedan Debug Module po čipu, dostupan domaćinu preko DMI mosta u BAR0 i preko JTAG-a. Zaustavljanje, nastavak, korak po korak, apstraktni pristup registrima i pristup SRAM-u i LPDDR5X preko sistemske magistrale.""",
            """<b>Brojači.</b> Osam po polju (xcry_cyc, xcry_mxbusy, xcry_dmabytes, xcry_hpm3–7), jezgro ih čita, a snimak ide u BAR0 PERF.""",
            """<b>Trag naloga.</b> Opcioni prsten od 1 KB po polju koji beleži (takt početka, takt kraja, jedinica, opkod, PC izdavanja) za svaki nalog, isti zapis kao trag simulatora, pa se tragovi sa FPGA i silicijuma mogu porediti sa xcrysim-om red po red."""])

    # ============================================================ 10 multi-chip
    s += SEC("10", """Više čipova: Duo i Quad""")
    s.append(P("""Plan proizvoda (P-005) i studija međuveza koriste veze između čipova: tri x8 porta na 32 Gb/s po čipu. Nacrt 0.2 nije imao način da adresira drugi čip. Nacrt 0.3 to dodaje bez novih instrukcija:""", body))
    s += B(["""<b>Adresiranje.</b> Polja čipa c na 0x02_0000_0000 + c × 0x2000_0000 + polje × 16 MB; LPDDR5X čipa c na 0x90_0000_0000 + c × 64 GB (odeljak 7). Do 8 čipova. xcry_tileid javlja id čipa.""",
            """<b>Podaci.</b> DMA.2D, DMA.GATHER, DMA.SCATTER i NOC.SEND prihvataju udaljene adrese. DMA mašina ih usmerava ka portu veze između čipova najkraćim putem; prijemni čip ih uvodi u svoj NoC.""",
            """<b>Semafori.</b> NOC.SEND sa s javlja semafor na udaljenom polju; SEM.SIGNAL.R koristi x[rs1][8] = 1 i x[rs1][7:5] = čip. Release i acquire rade tačno kao na jednom čipu; završetak uključuje potvrdu veze.""",
            """<b>Nije predviđeno:</b> NOC.MCAST između čipova, BAR između čipova, udaljeni load/store iz jezgra.""",
            """<b>Simulirano (0.3.2):</b> Chip(chips = n) sa propusnim opsegom veze (3 × x8 porta, po 31 bajt po taktu) i kašnjenjem (450 taktova, procena); veza označena kao pala izaziva LINK_ERR.""",
            """<b>Zaštita.</b> Udaljeni prozori su deo DMA prozora polja; particija može obuhvatiti više čipova samo ako se kontroleri slože."""])
    s.append(P("""<b>Još otvoreno, traži spoljne podatke</b> (TASKS 7, 8 i 37):""", body))
    s += B(["""<b>SerDes IP za Samsung 14 nm.</b> SerDes od 32 Gb/s proveren je samo za 22FDX. Potrebna je ponuda partnera za dizajn (DSP).""",
            """<b>Površina SerDes-a pored LPDDR5X (Q-022).</b> Oba traže istu ivicu čipa; površina i dužina ivice traže floorplan i sintezu sa pravim bibliotekama."""])
    imb = load_csv(os.path.join(REPO, "..", "step7", "results", "expert_imbalance.csv"))
    def eff(C, tok, sig, kind, key):
        for r in imb:
            if int(r["chips"]) == C and int(r["tokens_per_step"]) == tok and float(r["sigma"]) == sig and r["placement"] == kind:
                return float(r[key])
    s.append(P("""<b>Neravnoteža eksperata između čipova (Q-023), sada modelovana.</b> Model je pretpostavljao faktor 0,9 za Duo. step7/expert_imbalance.py uzorkuje ruter modela Qwen3-Next (512 eksperata, top-10, 48 slojeva) sa rasipanjem popularnosti σ i meri, po sloju, odnos srednjeg i najvećeg broja bajtova težina i tokena koje dobija svaki čip. Rezultati:""", body))
    rows = [["""Kartica""", """Tokena po koraku""", """Efikasnost bajtova težina (σ 0,5)""", """Efikasnost tokena (σ 0,5, uravnoteženo)""", """Efikasnost tokena (σ 1,0, uravnoteženo)"""]]
    for C in (2, 4):
        for tok in (4, 128, 512):
            rows.append(["""Duo""" if C == 2 else """Quad""", str(tok), f"{eff(C, tok, 0.5, 'balanced', 'eff_weight_bytes'):.2f}",
                         f"{eff(C, tok, 0.5, 'balanced', 'eff_tokens'):.2f}", f"{eff(C, tok, 1.0, 'balanced', 'eff_tokens'):.2f}"])
    s.append(tbl(rows, [1.6, 2.6, 4.2, 4.2, 4.4], ["l", "r", "r", "r", "r"], fs=6.9))
    s.append(P("""U radnoj tački modela agenata (oko 120 agenata × 4 tokena ≈ 500 tokena po koraku) Duo zadržava 0,98–1,00 svog propusnog opsega za težine i 0,97–0,99 računanja, pa je 0,9 konzervativno za Duo. Quad sa rasporedom eksperata uravnoteženim po profilu zadržava 0,94–0,97; sa naivnim rasporedom i iskrivljenim ruterom pada na 0,89. Jedan agent (4 tokena) vidi 0,9 na Duo-u i 0,77 na Quad-u: trpi kašnjenje jednog agenta, ne propusnost. Faktor u modelu ostaje 0,9 i sada pokriva i vezu.""", body))

    # ============================================================ 11 examples
    s += SEC("11", """Primeri""")
    s.append(P("""Svi programi su pravi Xcry asembler u isa/examples, pokrenuti u xcrysim-u i upoređeni sa NumPy-jem. Programi nacrta 0.2 rade na vremenskom modelu nacrta 0.2; programi nacrta 0.3 na novom.""", body))
    s.append(P("""11.1 Množenje matrica sa dva akumulatora (matmul_v03.s)""", h3))
    s.append(P("""Petlja po k je ista kao u nacrtu 0.2: dva bafera težina, četiri semafora. Promena je u spoljnoj petlji: blokovi kolona naizmenično koriste acc0 i acc1, pa se MX0.ST bloka n prazni dok blok n+1 već računa.""", body))
    s.append(code("""nloop:
    MX0.ZERO acc0                 # waits only for the previous store from acc0
    ... k-loop: DMA.2D / MX0.LDW / MX0.SWAP / MX0.MM acc0, td0  (as in draft 0.2)
    MX0.ST td4, acc0              # drain port; the array goes on
    MX0.ZERO acc1
    ... k-loop with acc1
    MX0.ST td7, acc1
    blt s2, t6, nloop"""))
    s += [KeepTogether([F["tl02"], Spacer(1, 2), F["tl03"]]), Spacer(1, 6)]
    rows = [["""Oblik M×K · K×N""", """Nacrt 0.2""", """Samo protočni niz (program 0.2)""", """Program nacrta 0.3"""]]
    for shp, c02, u02, cpo, upo, c03, u03 in R["mm_sweep"]:
        rows.append([shp, f"{n0(c02)} · {pct(u02)}", f"{n0(cpo)} · {pct(upo)}", f"{n0(c03)} · {pct(u03)}"])
    s.append(tbl(rows, [4.2, 3.6, 4.8, 4.4], ["l", "r", "r", "r"], fs=7.0))
    s.append(P("""Taktovi i iskorišćenje niza u xcrysim-u. Preostali gubitak na 256×256 je početak (prve težine posle ~200 taktova) i poslednji upis; na većim oblicima niz je napunjen 91–97 % vremena. Prethodno merenje u pregledu: 3.856 → 2.850 taktova sa jednostavnijim modelom; ovaj nacrt meri 2.718.""", small))
    s.append(P("""11.2 Attention pri dekodiranju sa spojenim softmax-om (attn_decode_v03.s)""", h3))
    s.append(code("""chunk:
    DMA.GATHER td5, td1, s=1, w=6   # K pages -> BUFK, once the previous LDW released it
    DMA.GATHER td6, td3, s=2, w=7   # V pages -> BUFV
    MX0.LDW td5, s=6, w=1           # weights = K^T
    MX0.SWAP
    MX0.ZERO acc0
    MX0.MM acc0, td0                # scores = Q K^T
    li t0, 64 + 128 + 1024          # epilogue: scale f1, rowop OSM, statistics in td2
    MX0.CFG t0, f1
    MX0.ST td7, acc0, s=3, w=8      # P = exp(S - m') in FP8; m, l, alpha updated
    MX0.RSCALE td2, acc1, s=5, w=3  # acc1 *= alpha
    MX0.LDW td6, s=7, w=2           # weights = V
    MX0.SWAP
    MX0.MM acc1, td7, s=8, w=5      # acc1 += P V
    blt s2, t2, chunk
    MX0.CFG (rowop NORM) ; MX0.ST out, acc1   # O / l in BF16"""))
    s += [F["tl_at"], Spacer(1, 6)]
    s.append(P(f"""Rezultat je bit po bit isti kao referenca koja prati isti postupak; prema tačnom float64 attention-u razlika je {at03['err_exact'] * 100:.1f} %, od zaokruživanja P na FP8, kao u nacrtu 0.2. Jedan agent i dalje daje samo 8 redova, pa je niz zauzet {pct(at03['mx_util'])} vremena; vreme po koraku palo je sa {n0(at02['cycles'])} na {n0(at03['cycles'])} taktova jer softmax 8 × 64 više ne ide po 16 traka na VPU-u.""", body))
    s.append(P("11.3 Gated DeltaNet (gdn_v03.s)", h3))
    s.append(code("""    STU.GDN td0, td5, s=1    # td0..td4 = S, K, V, Q, O; td5 = (alpha, beta) per token
    SEM.WAIT sem1            # the core is free while the STU works"""))
    s.append(P(f"""16 tokena: {n0(gd[(16, 128)][0])} → {n0(gd[(16, 128)][1])} taktova na W = 128, ista greška izlaza (1,2·10<super>−7</super>) i greška stanja posle FP16 (2,5·10<super>−4</super>) kao u nacrtu 0.2. Tabela u 6.5.""", body))
    s.append(P("""11.4 MoE na tri polja i greška iz nacrta 0.1""", h3))
    s.append(P(f"""Primer 9.4 je nepromenjen ({n0(R['moe']['cycles'])} taktova). Greška iz nacrta 0.1 (jedan bafer, bez semafora za slobodno mesto) i dalje se hvata: simulator staje na taktu 94 i imenuje oba naloga. Novo u 0.3: detektor trka proverava tačne segmente redova blokova sa korakom, pa se dva upisa u susedne blokove kolona jedne matrice više ne prijavljuju kao trka (to treba kompajleru iz odeljka 14).""", body))

    # ============================================================ 12 model
    s += SEC("12", """Model performansi usklađen sa ISA-om""")
    s.append(P("""Pregled je pokazao da model agenata i ISA opisuju različite čipove. Nacrt 0.3 ispravlja tri stvari u step2/ i ponovo pokreće model:""", body))
    s += N(["""<b>Propusnost STU-a.</b> revd_22nm.py je rekurentnoj jedinici davao TF/8 = 44 TFLOPS po čipu. STU iz ISA-e je daleko manji. Model sada uzima 8·W/3 FLOP po taktu po polju iz STU.GDN (W = MAC trake), kako je izmereno u simulatoru.""",
            """<b>Brzina FP4.</b> Nacrti 0.3 do 0.3.4 radili su FP4 brzinom FP8, a model je imao k1_fp4x2 = False. Od 0.3.5 ISA ima FP4 × FP4 dvostrukom brzinom (odeljak 3), a k1_fp4x2 je True, ista pretpostavka kao za GPU (dodatak C.5).""",
            """<b>D-48 je išao GPU putanjom modela.</b> Model primenjuje K1 efikasnosti samo na varijante čije ime počinje sa K1; revd_22nm ih je zvao REVD_… Varijante se sada zovu K1_REVD_…""",
            """<b>Stanje u SRAM-u.</b> Nacrt 0.2 je kazao da rekurentno stanje ostaje u SRAM-u između tokena. Za Qwen3-Next to je 37,7 MB po agentu u FP16, prema 60 MB SRAM-a po čipu, pa stanje dolazi iz LPDDR5X; model je već brojao jedno čitanje i jedan upis po koraku. Nacrt 0.3 to kaže: DMA postavlja stanje u SRAM, a STU.GDN ga odatle dovodi.""",
            f"""<b>Rekurentni prefill (0.3.1).</b> Model je prefill-u po delovima naplaćivao 3× rad dekodiranja na 0,3 vrha niza, faktor 10 na rekurentne FLOP-ove. Simulirani operator (dodatak A) meri {pfp['model_factor']:.1f} na K1; model to sada koristi za K1 (k1_rec_pf) i zadržava 10 za GPU."""])
    rows = [["""Konfiguracija (D-48 Duo, 2 čipa, 256 GB)""", """STU TF/čip""", """kontekst 8k""", """kontekst 64k""", """Alati, 512 novih tokena"""]]
    order = ["model as in repo (vec = TF/8, FP4 2x)", "model, FP4 1x (vec = TF/8)", "ISA v0.2 STU 64", "ISA v0.2 STU 128",
             "ISA v0.2 STU 256", "ISA v0.3 STU.GDN W=64", "ISA v0.3 STU.GDN W=128", "ISA v0.3 STU.GDN W=256"]
    names = {"model as in repo (vec = TF/8, FP4 2x)": """Model pre 0.3 (rekurencija na TF/8, FP4 2×)""",
             "model, FP4 1x (vec = TF/8)": """… sa FP4 brzinom FP8""",
             "ISA v0.2 STU 64": """ISA 0.2 STU, 64 trake (kako je nacrtano)""", "ISA v0.2 STU 128": """ISA 0.2 STU, 128 traka""",
             "ISA v0.2 STU 256": """ISA 0.2 STU, 256 traka""", "ISA v0.3 STU.GDN W=64": "ISA 0.3 STU.GDN, W = 64",
             "ISA v0.3 STU.GDN W=128": "ISA 0.3 STU.GDN, W = 128 (decided)", "ISA v0.3 STU.GDN W=256": "ISA 0.3 STU.GDN, W = 256"}
    for k in order:
        a = ag[k]
        rows.append([names[k], f"{a['vec_tflops']:.1f}", str(a["8k"]), str(a["64k"]), str(a["alati 512"])])
    rows.append(["""ISA 0.3.1, W = 128, izmeren rekurentni prefill""", f"{ag['ISA v0.3 STU.GDN W=128']['vec_tflops']:.1f}",
                 str(a031["8k"]), str(a031["64k"]), str(a031["alati 512"])])
    s.append(tbl(rows, [6.6, 2.2, 2.4, 2.4, 3.4], ["l", "r", "r", "r", "r"], fs=6.9, hl=(9,)))
    s.append(P("""Najveći broj agenata sa 95. percentilom celog kruga ispod 10 s (swarm_sim, osnovni softver v3: FP8 KV, zajednički prefiks, MTP sa 3 nacrta, spojeni prefill). Svi redovi osim prvog koriste K1 putanju modela i FP4 brzinom FP8. Raniji fajl rezultata u repozitorijumu pokazuje 136 / 56 / 448 za D-48 Duo zbog problema sa imenima iz tačke 3.""", small))
    s.append(P(f"""<b>Šta su brojevi kazali u 0.3.1</b> (tabela za 0.3.5 je u dodatku C.5). Ranijih 216 agenata pri 8k pretpostavljalo je rekurentnu jedinicu 18 puta jaču od one u ISA-i i FP4 dvostrukom brzinom FP8. Sa ISA-om kakav jeste, rekurencija Gated DeltaNet-a je usko grlo za agente koji mnogo koriste alate: sa W = 128 i izmerenim prefill-om Duo opslužuje {a031['8k']} / {a031['64k']} / {a031['alati 512']} agenata. Iskorišćenje niza (odeljak 11) malo menja ove brojeve, jer je dekodiranje ograničeno memorijom i STU-om, ne nizovima; ono skraćuje prefill, pa broj pri 8k raste za osam.""", body))

    # ============================================================ 13 decisions
    s += SEC("13", """Odluke o ceni i obimu""")
    s.append(P("""Nacrt 0.3 je ostavio tri izbora otvorena, svaki sa opcijama, brojevima i preporukom. Cryodyne je 11. decembra 2026 u sva tri uzeo preporučenu opciju. Opcije ostaju ovde kao zapis o razlozima.""", body))
    s += [Decision(1, """Širina STU-a W: 64, 128 ili 256 FP32 traka za množenje-sabiranje po polju""",
                   """W = 128, sa STU.GDN (spojeno, jedan prolaz kroz stanje)"""), Spacer(1, 4)]
    rows = [["""Opcija""", """Traka po čipu""", """Površina (procena)""", """GDN taktova po tokenu (T = 4)""", """Agenata 8k / 64k / alati 512""", """Komentar"""]]
    area_lane = 0.0045
    for W, comm in ((64, """najmanja; agente sa alatima ograničava STU"""), (128, """preporučeno: +43 % agenata sa alatima za 7 mm² više"""),
                    (256, """+30 % više agenata sa alatima, 14 mm² više; 8k i 64k se jedva pomeraju""")):
        a = ag[f"ISA v0.3 STU.GDN W={W}"]
        rows.append([f"W = {W}", n0(W * 24), f"""{W * 24 * area_lane:.0f} mm² ({W * 24 * area_lane / 384 * 100:.1f} % od 384 mm²)""",
                     n0(round(gd[(4, W)][1] / 4)), f"{a['8k']} / {a['64k']} / {a['alati 512']}", comm])
    s.append(tbl(rows, [1.6, 1.9, 3.4, 2.6, 3.2, CW - 12.7], ["l", "r", "l", "r", "r", "l"], fs=6.7, hl=(2,)))
    s.append(P("""Površina: 15 kGE po FP32 množenju-sabiranju na oko 0,2 µm² po kolu na 22 nm, ×1,5 za registre, bafere redova i upravljanje, ≈ 0,0045 mm² po traci. Ovo je procena koju će zameniti sinteza. Agenti iz odeljka 12. Spojeni STU.GDN preporučen je za svaku širinu: na isti broj traka 1,4–2,0× je brži od niza iz nacrta 0.2.""", small))
    s += [HBars([(f"W = {W}", [ag[f'ISA v0.3 STU.GDN W={W}']['8k'], ag[f'ISA v0.3 STU.GDN W={W}']['alati 512']]) for W in (64, 128, 256)]
                + [("""ISA 0.2, 64 trake""", [ag["ISA v0.2 STU 64"]["8k"], ag["ISA v0.2 STU 64"]["alati 512"]])],
                ["""kontekst 8k""", """alati, 512 novih tokena"""], ("""Slika 12.""", """Agenata po D-48 Duo prema širini STU-a (model, odeljak 12)."""), accent=(1,)), Spacer(1, 8)]
    s += [Decision(2, """Čip za jednog ili više korisnika: koja zaštita memorije treba""",
                   """particije sa DMA prozorima po polju (opcija B)"""), Spacer(1, 4)]
    rows = [["""Opcija""", """Šta daje""", """Hardver (procena)""", """Cena u kašnjenju""", """Odgovara za"""],
            ["""A. Jedan korisnik, bez zaštite""", """jedan kupac ili jedan model po kartici; greška može prepisati bilo šta od 64 GB""",
             """nema""", """nema""", """radna stanica sa jednim korisnikom"""],
            ["""B. Particije + DMA prozori (preporučeno)""", """do 8 particija po čipu, svaka sa svojim poljima, redovima i LPDDR prozorima; izolacija od grešaka i od drugih korisnika na nivou particije""",
             """8 prozora × 2 × 40-bitna komparatora po polju, ~3 kGE, ~0,01 mm² po polju, ~0,2 mm² po čipu""", """nema: provera pri izdavanju iz raspona deskriptora""",
             """više vlasnika agenata na jednoj kartici; delovi u oblaku"""],
            ["""C. Pun IOMMU sa tabelama stranica""", """zaštita po stranici i virtuelna memorija za svakog korisnika, kao na GPU-u""",
             """TLB od 64 stavke + šetač tabela po polju, ~0,05–0,1 mm² po polju, 1,2–2,4 mm² po čipu""", """promašaj TLB-a košta šetnju tabelom u LPDDR5X (stotine taktova); kvari fiksno vreme""", """javni oblak sa nepoverljivim korisnicima"""]]
    s.append(tbl(rows, [3.0, 4.8, 3.8, 2.8, CW - 14.4], fs=6.5, hl=(2,)))
    s.append(P("""B ne košta skoro ništa i čuva fiksno vreme; A se dobija iz B podešavanjem jedne particije. C se može dodati u kasnijoj reviziji ako ga kupac u oblaku traži. Izolacija na strani domaćina (SR-IOV) je van ovog ISA-a.""", small))
    s += [Decision(3, """Ko upravlja čipom: upravljačko polje ili poseban kontroler CVA6""",
                   """poseban kontroler CVA6 (opcija B); sva polja ista"""), Spacer(1, 4)]
    rows = [["""Opcija""", """Kako radi""", """Površina (procena)""", """Uticaj na polja i kompajler""", """Druge dužnosti koje može da preuzme"""],
            ["""A. Upravljačko polje (nacrt 0.2)""", """jedno od 24 jezgra polja čita komande domaćina pored svog posla""",
             "0", """upravljačko polje je sporije i manje predvidljivo; kompajler mora drugačije da ga tretira; ~0,3 % jednog jezgra pri 6.000 pokretanja u sekundi""",
             """nijedna dobro: pokretanje, ECC i upravljanje vezama tražili bi firmver na računskom polju"""],
            ["B. CVA6 controller (recommended)", """RV64 jezgro CVA6 sa 64 KB SRAM-a čita komande, pokreće kernele, podešava particije""",
             """~0,5 mm² sa SRAM-om; već uračunato u 45 mm² za ostalo u modelu""", """sva polja ista; ne gubi se računanje""",
             """pokretanje (odeljak 9.2), RAS, drugi nivo watchdog-a, particije, veze između čipova, ažuriranje firmvera, Linux po potrebi"""],
            ["""C. Malo RV32 upravljačko jezgro""", """jezgro klase Snitch samo za komande""", "~0.05 mm²", """sva polja ista""",
             """samo komande; pokretanje i RAS tražili bi drugi kontroler"""]]
    s.append(tbl(rows, [2.8, 4.0, 2.8, 4.0, CW - 13.6], fs=6.5, hl=(2,)))
    s.append(P("""CVA6 je već u planu dosijea i u modelu površine, a specifikacije pokretanja, watchdog-a, oporavka i particija iz odeljaka 7–9 ionako traže kontroler. Samo putanja komandi odlazi sa polja.""", small))
    s.append(P("""13.1 Stavke koje čekaju spoljne podatke""", h3))
    s.append(tbl([["""Stavka""", """Šta treba""", """Od koga""", """Do tada"""],
                  ["22. SerDes IP for Samsung 14 nm", """SerDes od 32 Gb/s za tri x8 porta veze između čipova; dostupnost, PPA i licenca""",
                   """ponuda partnera za dizajn (DSP)""", """vrednosti za 22FDX iz studije međuveza"""],
                  ["""23. Površina SerDes-a pored LPDDR5X (Q-022)""", """dužina ivice i površina SerDes-a i LPDDR5X PHY na istoj ivici čipa""",
                   """floorplan i sinteza sa pravim bibliotekama""", """procena u BOM modelu (ostalo 45 mm²)"""]],
                 [4.0, 5.0, 3.6, CW - 12.6], fs=6.8))

    # ============================================================ 14 compiler
    s += SEC("14", """Kompajler: prvi korak""")
    s.append(P("""Pregled je ocenio kompajler kao najveći rizik posle samog čipa: 24 programa, semafori, banke, kao kod Tenstorrent-a. Nacrt 0.3 počinje kompajler uporedo sa specifikacijom, pa svaku promenu ISA-e proverava generisani kod, a ne samo ručno pisani primeri.""", body))
    s.append(P("""isa/xcc je generator koda za jedan operator, C = act(A × W), sa A u SRAM-u polja i W u LPDDR5X. Deli izlazne kolone na P polja, koristi oba niza u svakom polju (blokovi kolona 2p na MX0 i 2p+1 na MX1), dvostruko baferuje težine svakog niza sa njegova četiri semafora, smenjuje akumulatore između prolaza i završava barijerom preko polja. Izbacuje običan Xcry asembler; simulator ga izvršava, a rezultat se poredi sa NumPy-jem.""", body))
    rows = [["""Polja""", """Oblik""", """Taktovi""", """Iskorišćenje nizova (oba niza)""", """Rezultat"""]]
    for P_, N_, cyc, u, e in R["xcc"]:
        rows.append([str(P_), f"256×1024 · 1024×{N_}", n0(cyc), pct(u), """bit po bit isto""" if e == 0 else f"{e:.1e}"])
    s.append(tbl(rows, [3.0, 4.2, 2.6, 4.4, CW - 14.2], ["l", "l", "r", "r", "l"], fs=7.0))
    s.append(P("""Sa podrazumevanim vremenskim modelom svako polje dobija fiksni udeo propusnog opsega LPDDR5X (50 bajtova po taktu); model mreže iz 0.3.2 (dodatak B.4) dodaje zagušenje. 0.3.2 dodaje operatore za attention i GDN, raspodelu banaka i spuštanje iz MLIR-a (linalg); vidi dodatak B.3. Stavka 31 u isa/TASKS.md razlaže ceo kompajler od PyTorch-a do Xcry-a.""", small))

    # ============================================================ 15 decisions log
    s += SEC("15", """Odluke i zašto je ISA ovakav""")
    s.append(P("""Odluke 1–22 nacrta 0.2 važe, osim gde ih red ispod zamenjuje. Nove odluke:""", body))
    rows = [["#", """Odluka""", """Zašto""", """Odbačeno""", """Osnova"""],
            ["23", """MX.MM oslobađa niz posle M taktova; upisi se prazne kroz zaseban port akumulatora""", """53 % → 75 % na primeru 9.1, do 97 % na većim oblicima""",
             """upis koji blokira; treći akumulator""", """izmereno u xcrysim-u"""],
            ["24", """Tabela stanja po akumulatoru između reda računanja i reda pražnjenja""", """čuva redosled programa bez semafora koje bi kompajler morao da postavlja""", """softverski semafori""", """izmereno; testovi"""],
            ["25", """Online softmax i preskaliranje redova u epilogu niza""", """attention pri dekodiranju 4,9× brži; VPU slobodan""", """samo širi VPU""", """izmereno u xcrysim-u"""],
            ["26", """STU.GDN: spojen, asinhron, jedan prolaz kroz stanje""", """2× dekodiranje, 1,4–1,5× sa MTP pri istom broju traka; jezgro slobodno""", """niz od pet instrukcija iz nacrta 0.2""", """izmereno u xcrysim-u"""],
            ["27", """VPU sa 64 trake, poređenjem, izborom, arg-max-om, top-16""", """ruteri i maske; 128:1 prema nizovima""", """16 traka""", """procena; test rutera"""],
            ["28", """Skale po kanalu i po tokenu u epilogu""", """INT8/FP8 modeli bez prolaza kroz VPU""", """skale u softveru""", "test"],
            ["29", """Parametar NTILES, maske do 32 bita""", """jedan ISA za 22 nm (24) i 14 nm (32)""", "fixed 24", """test sa 32 polja"""],
            ["30", """scale_off 24 bita sa znakom; broj kod GATHER-a = redovi × kolone tabele""", """veliki tenzori težina, izričito pravilo""", """16-bitni pomeraj""", "test"],
            ["31", """Redosled release/acquire na semaforima; završetak uključuje potvrdu upisa""", """vidljivost između polja i u LPDDR-u je definisana""", """ograde po oblasti""", "specification"],
            ["32", """Trke ograničene po taktu od 64 bajta, nikad se ne otkrivaju u silicijumu""", """RTL ponašanje koje se može testirati, bez površine za detektor""", """hardversko otkrivanje trka""", "specification"],
            ["33", """Precizni izuzeci za sinhrone, neprecizni sa PC-jem izdavanja za asinhrone""", """jeftino, dovoljno za nalaženje grešaka""", """potpuno precizne jedinice""", "specification"],
            ["34", """Watchdog po polju plus vremenska granica kernela; oporavak po kernelu""", """zaglavljeno polje ionako blokira partnere""", """ponovno pokretanje po polju""", "specification"],
            ["35", """SRAM instrukcija od 64 KB po polju, puni se multicast-om""", """nema promašaja instrukcija""", """keš instrukcija""", """procena"""],
            ["36", """Između čipova kroz 40-bitni adresni prostor""", """bez novih instrukcija; ista pravila redosleda""", """instrukcije za poruke""", "specification"],
            ["37", """Širina STU-a W = 128; particije sa DMA prozorima; kontroler CVA6""", """odlučio Cryodyne, 11. dec. 2026""", """W = 64 / 256; bez zaštite ili IOMMU; upravljačko polje""", "section 13"],
            ["38", """0.3.1: pločice akumulatora od 64 reda i MX.MMZ""", """8 rezultata po nizu; stanje ostaje u FP32 dok pločice ostaju slobodne""", """više akumulatora""", """izmereno: prefill 112 → 66 taktova/token"""],
            ["39", """0.3.1: BF16 i FP16 u nizovima upola brzine. <b>Zamenjeno odlukom 42</b>""", """greška prefill-a po delovima 0,4 % umesto 50 %""", """samo FP8; FP32 operandi""", """NumPy model, simulator"""],
            ["40", """0.3.1: trougaona maska u epilogu""", """kauzalne maske bez prolaza kroz VPU""", """maskiranje na VPU-u""", "simulator"],
            ["41", """0.3.2 (D-009): veze NoC-a i portovi kontrolera 192 bajta po taktu""", """64 bajta nose oko 41 % LPDDR5X, 192 nose 95 % (B.4)""", """veze od 64 bajta; samo više portova kontrolera""", """NoC model, B.4"""],
            ["42", """0.3.2 (D-010): bez BF16 u ćeliji; 16-bitni operandi kao FP8 hi/lo u 3 prolaza""", """greška 0,30 % prema 0,55 % za BF16; štedi BF16 površinu PE""", """BF16 u svim nizovima; BF16 samo u MX1""", """NumPy model, sinteza, B.5–B.6"""]]
    s.append(tbl(rows, [0.7, 5.0, 4.6, 3.2, CW - 13.5], fs=6.4))
    s.append(P("""<b>Šta nacrt 0.3 još ne dokazuje.</b> Sva vremena su iz procenjenog modela; RTL ne postoji za STU.GDN putanju podataka ni za jedinicu barijera, a port za pražnjenje nema epilog u RTL-u (TASKS 20). Sledeći dokaz je RTL jednog polja na FPGA prototipu, sa tragom simulatora kao referencom (odeljak 9.4).""", body))

    # ============================================================ 16 simulator
    s += SEC("16", """Simulator i provera""")
    rows = [["""Deo""", """Šta modeluje (promene iz 0.3 podebljane)"""],
            ["""Jezgro""", """podskup RV32IMF, jedna instrukcija po taktu"""],
            ["""DMA i NoC""", """red; 8 + bajtovi / propusni opseg + 4 po skoku; <b>širina mreže iz NTILES</b>"""],
            ["MX0, MX1", """<b>redovi računanja i pražnjenja, ulaz niza zadržan M taktova, rezultati na M + 127, tabela stanja akumulatora, epilog online softmax / NORM / ROWSCALE, skala kolone, MX.RSCALE</b>"""],
            ["VPU", """<b>64 trake, vl, VCMP, VSEL, VREDARGMAX, VTOPK</b>; VLD/VST sa 128 bajtova po taktu"""],
            ["STU", """sinhrone instrukcije iz 0.2; <b>STU.GDN asinhrono, T·⌈3·dk·dv/W⌉ + 16 taktova</b>"""],
            ["""Semafori, BAR, FENCE.ACC""", """kao u odeljku 7; BAR sa brojačem generacija"""],
            ["""Detektor trka""", """<b>tačni segmenti redova za blokove sa korakom</b>; javlja oba izvorna reda"""],
            ["""Detektor zaglavljivanja""", """ispisuje ko šta čeka"""],
            ["""Akumulatori""", """<b>0.3.1: pločice od 64 reda acc0–acc7, MX.MMZ, trougaona maska; 0.3.2: tri prolaza za BF16/FP16 (D-010); 0.3.5: FP4 × FP4 sa K ≤ 128</b>"""],
            ["""Prekidač vremena""", """timing mx_pipelined: false daje model nacrta 0.2; ponavlja se svaki broj nacrta 0.2"""],
            ["""Izuzeci, oporavak""", """<b>0.3.2: odeljak 8 sa Chip(traps=True); watchdog; Chip.recover / restart</b>"""],
            ["""Čipovi i NoC""", """<b>0.3.2: više čipova i veze između njih; noc_model: mesh rezerviše veze, portove kontrolera i kontrolere; 0.3.3: sukobi banaka SRAM-a (bank_model)</b>"""]]
    s.append(tbl(rows, [3.6, CW - 3.6], fs=6.9))
    s.append(P("""Pokretanje: python3 isa/examples/run_examples.py (8 primera + 2 provere), python3 -m pytest -q isa/tests (77 testova), python3 isa/pdf/results_v032.py (dodatak B), python3 isa/pdf/build_v035_sr.py (ovaj dokument). Ograničenja: osnovne instrukcije jezgra se ne kodiraju; vreme je procena; model mreže rezerviše propusni opseg po prenosu, ne po paketu.""", body))

    # ============================================================ appendix A
    s += SEC("A", """Prefill rekurentnih slojeva po delovima (simulirano)""")
    s.append(P("""STU.GDN obrađuje dekodiranje i kratke nizove tokena. Za prefill od hiljada tokena rekurencija token po token je spora na svakoj širini STU-a, pa je nacrt 0.3.1 izvršava na nizovima u obliku po delovima (WY) koji kerneli za Gated DeltaNet koriste na GPU-ovima. isa/xcc/gdn_prefill.py generiše Xcry program za jednu glavu (d<sub>k</sub> = d<sub>v</sub> = 128, delovi od C = 64 tokena), xcrysim ga izvršava, a rezultat se poredi sa tačnom rekurencijom token po token u float64.""", body))
    s.append(P("""A.1 Algoritam""", h3))
    s.append(P("""Sa stanjem S koje ulazi u deo, G = cumsum(log α), γ = exp(G), a β su jačine upisa:""", body))
    s += N(["""A = strogo donji deo (γK)(K/γ)ᵀ i L = diag(β) A. Niz računa K Kᵀ; epilog primenjuje skalu reda βγ, skalu kolone 1/γ i strogu masku.""",
            """(I + L)<super>−1</super> = (I − L)(I + L²)(I + L⁴)(I + L⁸)(I + L¹⁶)(I + L³²), tačno jer je L<super>64</super> = 0: pet kvadriranja i šest proizvoda, sve na nizu, bez trougaonog rešavanja na VPU-u.""",
            """U = (I + L)<super>−1</super> diag(β) V i W = (I + L)<super>−1</super> diag(βγ) K; obe dijagonale su skale kolona u epilogu.""",
            """E = U − W Sᵀ, O = γ ⊙ (Q Sᵀ) + (donji deo (γQ)(K/γ)ᵀ) E.""",
            """S ← γ<sub>C</sub> S + (diag(γ<sub>C</sub>/γ) E)ᵀ K, akumulirano u FP32 u redovima 0–127 oba akumulatora MX1 za ceo niz."""])
    s.append(P("A.2 Raspored", h3))
    s.append(P("""MX1 drži stanje i invertuje (I + L) dela c + 2 u svojim slobodnim pločicama (acc4, acc5) dok MX0 računa U, W, E i O dela c i K Kᵀ dela c + 2. Jezgro sabira 64 log-kapije; VPU pravi γ tabele. Petnaest semafora nosi signale „spremno“ i „slobodno“ između nizova; baferi koji prelaze između nizova su dvostruki. Generator spaja dva toka naloga tako da nijedan red ne blokira jezgro.""", body))
    rows = [["""Raspored""", """Tokeni""", """Taktovi""", """Taktova po tokenu""", """Faktor prema 8·d<sub>k</sub>·d<sub>v</sub> FLOP""", """Greška izlaza""", """Greška stanja"""]]
    for (T_, b), r in sorted(R["pf"].items(), key=lambda x: (not x[0][1], x[0][0])):
        rows.append(["""samo ISA 0.3 (dva akumulatora)""" if b else """0.3.1 (pločice, MMZ, protočno)""", str(T_), n0(r["cycles"]),
                     f"{r['per_token']:.0f}", f"{r['model_factor']:.1f}", f"{r['err_o'] * 100:.2f} %", f"{r['err_s'] * 100:.2f} %"])
    s.append(tbl(rows, [4.4, 1.4, 1.8, 2.2, 3.0, 2.0, 2.2], ["l", "r", "r", "r", "r", "r", "r"], fs=6.8, hl=(6,)))
    s.append(P("""Jedna glava na jednom polju, BF16 operandi sa vremenom iz 0.3.1 (dva prolaza; brojevi za 0.3.2 u dodatku B.1), FP32 akumulacija, izmereno u xcrysim-u. Faktor je taktova po tokenu × 16.384 FLOP po taktu (dva niza, vrh FP8) / 131.072 rekurentnih FLOP po tokenu i glavi; model agenata je pretpostavljao 10. Greške su relativne prema najvećoj vrednosti float64 rekurencije.""", small))
    rows = [["""Preciznost operanada (NumPy model istog postupka, 256 tokena)""", """Greška izlaza""", """Greška stanja"""],
            ["FP32", "5.8·10<super>−7</super>", "2.0·10<super>−7</super>"],
            ["BF16 (0.3.1)", "0.43 %", "0.50 %"],
            ["""FP8 E4M3 bez skaliranja (sa skalom po tenzoru: oko 10 %, B.6)""", "50 %", "12 %"]]
    s.append(tbl(rows, [8.0, 3.0, 3.0], ["l", "r", "r"], fs=6.9, hl=(2,)))
    s.append(P(f"""<b>Rezultat.</b> Glava od 512 tokena traje {n0(pfp['cycles'])} taktova, {pfp['per_token']:.0f} po tokenu, prema {gd[(16, 128)][0] / 16:.0f} po tokenu token po token na STU-u (W = 128, 16 tokena po instrukciji): {gd[(16, 128)][0] / 16 / pfp['per_token']:.1f}× brže, a STU ostaje slobodan za dekodiranje. Oba niza su zauzeta oko pola vremena; ostatak je kašnjenje lanca kvadriranja. Dve inverzije isprepletane na MX1 (dve pločice više) trebalo bi da dovedu blizu 45 taktova po tokenu; to je sledeći korak kompajlera.""", body))
    s.append(P("""<b>Ograničenja.</b> Ulazi su u SRAM-u polja; učitavanje K, V, Q i kapija iz LPDDR5X (3 × 16 KB po delu) preklapa se sa računanjem u pravom kernelu, ali ovde nije modelovano. Jedna glava po polju; Qwen3-Next ima 32 glave vrednosti po sloju, pa 24 polja rade u dva kruga.""", small))

    # ============================================================ 17 changelog
    s += SEC("17", """Dnevnik promena""")
    s.append(P("17.00 Drafts 0.3.2 → 0.3.5 (11 December 2026)", h3))
    rows = [["""Promena""", """Nacrt""", """Gde"""],
            ["""VQRES i rezidualni režim MX.ST: FP8 niski deo 16-bitne vrednosti; 16-bitni blok težina se učitava dvaput""", "0.3.3", "C.1"],
            ["""Budžet čipa sa ruterima i memorijom akumulatora; grupisanje prefill-a; GQA sa K/V iz LPDDR-a; model banaka u simulatoru""", "0.3.3", "C.1"],
            ["""GDN glava podeljena na dva polja; deljena inverzija preko NOC.MCAST (sloj −15 %); D-011""", "0.3.3–0.3.4", "C.2"],
            ["""Raspored banaka za GDN prefill (0.3.4) i za attention, GQA i pola glave (0.3.5)""", "0.3.4–0.3.5", "C.3"],
            ["""Krediti za prijemne slotove deljene inverzije""", "0.3.5", "C.2"],
            ["""FP4 × FP4 dvostrukom brzinom FP8 (mx_fp4_x2)""", "0.3.5", "3, C.4"],
            ["""Prilagodljivo ograničenje prefill-a (D-012); faktor rekurentnog prefill-a 8,75; FP4 × 2 u modelu agenata; tabela varijanti""", "0.3.5", "12, C.5"],
            ["""Testovi: 13 novih (ukupno 77)""", "0.3.3–0.3.5", "16"]]
    s.append(tbl(rows, [CW - 5.2, 2.2, 3.0], fs=6.6))
    s.append(P("17.0 Draft 0.3.1 → 0.3.2 (11 December 2026)", h3))
    rows = [["""Promena""", """Gde"""],
            ["""32 semafora po polju; csrr / csrw""", "5"],
            ["""Veze NoC-a i portovi kontrolera 192 bajta po taktu (odluka D-009)""", "7.4, B.4"],
            ["""Simulirani izuzeci, watchdog, oporavak, DMA prozori, veze između čipova; model zagušenja NoC / LPDDR5X""", "8, 10, 16, B.4"],
            ["""Prefill: dve isprepletane inverzije na MX1, raspored vođen profilom""", "B.1"],
            ["""Ceo GDN sloj iz LPDDR5X, 32 glave na 24 polja""", "B.2"],
            ["""Prefill attention-a, ceo sloj Qwen3-Next, raspodela banaka, MLIR spuštanje""", "B.3"],
            ["""Površine iz sinteze (Yosys, ASAP7)""", "B.5"],
            ["""Bez BF16 u ćeliji niza; 16-bitni operandi kao FP8 hi/lo u tri prolaza (odluka D-010)""", "3, 15, B.6"],
            ["""RTL MX niza (PE, port za pražnjenje, pločice akumulatora), kosimuliran""", "B.7"],
            ["""Testovi: 17 novih (ukupno 64)""", "16"]]
    s.append(tbl(rows, [CW - 3.0, 3.0], fs=6.6))
    s.append(P("17.1 Draft 0.3 → 0.3.1 (11 December 2026)", h3))
    rows = [["""Promena""", """Gde"""],
            ["""Odluke 1–3 donete: širina STU-a 128, particije sa DMA prozorima, kontroler CVA6; podrazumevano W = 128 u simulatoru""", "13, 6.5"],
            ["""Pločice akumulatora acc0–acc7 (64 reda) sa blokadom po redovima""", "6.3"],
            ["""MX.MMZ: množi i prepiši (op 7)""", "6.3"],
            ["""Trougaona maska u MX epilogu (MX.CFG bitovi 17:16)""", "6.3"],
            ["""BF16 i FP16 operandi u nizovima upola brzine FP8""", "3"],
            ["""Prefill Gated DeltaNet-a po delovima generisan, simuliran i proveren (stavka 18)""", "A, 14"],
            ["""Model: izmeren faktor rekurentnog prefill-a za K1""", "12"],
            ["""Testovi: 7 novih (ukupno 47)""", "16"]]
    s.append(tbl(rows, [CW - 3.0, 3.0], fs=6.6))
    s.append(P("17.2 Draft 0.2 → 0.3 (10 December 2026)", h3))
    rows = [["""Stavka""", """Promena""", """Gde"""]]
    for it, ch, wh in CHANGES:
        rows.append([it, ch, wh])
    s.append(tbl(rows, [1.0, CW - 4.0, 3.0], fs=6.6))
    s.append(P("""Stavke 1–25 odnose se na listu pregleda od 10. decembra 2026. Nacrt 0.3 je u github.com/urosn/cryodyne-arch od pull request-a 1; nacrt 0.3.1 je došao sa pull request-om 2, nacrt 0.3.2 sa pull request-ovima 3 do 5, nacrti 0.3.3 do 0.3.5 sa pull request-ovima 6, 7 i 9.""", small))
    s += appendix_b()
    s += appendix_c()
    doc.build(s)
    return R


CHANGES = [
    ("1", """STU.GDN (spojen, jedan prolaz, asinhron); širina W = 128 (odluka 1)""", "6.5, 13"),
    ("2", """Protočni MX.MM, zaseban red i port za pražnjenje, tabela stanja akumulatora, primer sa dva akumulatora""", "2, 6.3, 11.1"),
    ("3", """VPU sa 64 trake, VCMPLT/VCMPEQ/VSEL/VREDARGMAX/VTOPK/VSETVL; softmax u MX epilogu, MX.RSCALE""", "6.3, 6.4, 11.2"),
    ("4", """Model: STU iz simulatora, FP4 brzinom FP8, K1 putanja za D-48, stanje iz LPDDR5X""", "12"),
    ("5", """Redosled između polja, čipova i memorijskih kontrolera (release/acquire)""", "7.1"),
    ("6", """Ograničeno ponašanje trka u hardveru""", "7.2"),
    ("7", """Lista izuzetaka; precizni naspram nepreciznih; zaustavljanje reda i oporavak""", "8"),
    ("8", """Watchdog po polju i po kernelu; reset polja""", "8"),
    ("9", """Zaštita memorije: particije sa DMA prozorima (odluka 2)""", "7.6, 13"),
    ("10", """Topologija NoC-a, rutiranje, virtuelne mreže; memorijski kontroleri i heširanje adresa""", "7.4"),
    ("11", """Semantika BAR: generacije, ponovna upotreba, više maski, particije""", "7.3"),
    ("12", """Mapa registara BAR0""", "9.1"),
    ("13", """Reset, pokretanje i inicijalizacija; stanje polja posle reseta""", "9.2"),
    ("14", """Upravljanje: kontroler CVA6 (odluka 3)""", "9, 13"),
    ("15", """SRAM instrukcija od 64 KB po polju""", "9.3"),
    ("16", """Debug modul, brojači, trag naloga""", "4, 9.4"),
    ("17", """NaN, beskonačnost, subnormalni brojevi, zastavice; skale po kanalu i po tokenu""", "3"),
    ("18", """Prefill rekurentnih slojeva po delovima: specificiran u 0.3, simuliran i izmeren u 0.3.1""", """Dodatak A"""),
    ("19", """Parametar NTILES (24 ili 32), maske do 32 bita, mreža 6 × 4 ili 8 × 4""", "1, 4, 7.4"),
    ("20", """scale_off 24 bita sa znakom i gustim tabelama skala; broj kod GATHER-a n = rows × cols""", "4"),
    ("21", """Adresiranje i semafori između čipova""", "7, 10"),
    ("22", """SerDes IP za Samsung 14 nm: otvoreno, traži ponudu DSP-a""", "10, 13.1"),
    ("23", """Površina SerDes-a pored LPDDR5X: otvoreno, traži floorplan i sintezu""", "10, 13.1"),
    ("24", """Neravnoteža eksperata modelovana; 0,9 potvrđeno kao konzervativno za Duo""", "10"),
    ("25", """Kompajler započet: isa/xcc generator GEMM-a, oba niza, do 24 polja""", "14"),
    ("—", """Simulator: tačno otkrivanje trka za blokove sa korakom; buđenje pri oslobađanju resursa (ispravka greške)""", "16"),
]


def load_csv(path):
    import csv
    with open(path) as f:
        return list(csv.DictReader(f))


def appendix(story):
    pass


def appendix_b():
    """Appendix B: measurements of draft 0.3.2, read from results_v032.json (python3 results_v032.py)."""
    R = load_json(os.path.join(HERE, "results_v032.json"))
    s = []
    s += SEC("B", """Merenja nacrta 0.3.2""")
    s.append(P("""Svaki broj u ovom dodatku dolazi iz isa/pdf/results_v032.py: xcrysim pokretanja generisanih programa, kosimulacija RTL-a u Icarus Verilog-u, Yosys sinteza na ASAP7 i NumPy model preciznosti. Vreme uključuje odluku D-010: BF16 i FP16 operandi idu kroz niz u tri FP8 prolaza (odeljak B.6).""", body))
    # B.1 prefill
    s.append(P("""B.1 Rekurentni prefill, jedna glava""", h3))
    rows = [["""Tokeni""", """Raspored 0.3.1""", """Podešeno (0.3.2)""", """Taktova po tokenu""", "MX0 / MX1 busy", """Greška izlaza""", """Greška stanja"""]]
    for T_, r in sorted(R["pf"].items(), key=lambda x: int(x[0])):
        b = r["mx_busy"]
        rows.append([T_, n0(r["base"]), n0(r["tuned"]), f"{r['tuned'] / int(T_):.1f}",
                     f"{b[0] / r['tuned'] * 100:.0f} % / {b[1] / r['tuned'] * 100:.0f} %",
                     f"{r['err_o'] * 100:.2f} %", f"{r['err_s'] * 100:.2f} %"])
    s.append(tbl(rows, [1.4, 2.4, 2.4, 2.4, 3.0, 2.6, 2.8], ["r"] * 7, fs=6.8))
    s.append(P("""MX1 invertuje dva dela odjednom u četiri slobodne pločice; tune_prefill preuređuje dva toka instrukcija na osnovu traga prethodnog pokretanja (spajanje vođeno profilom). Sa tri prolaza za 16-bitne operande MX0 ograničava raspored: cilj od 45 taktova po tokenu iz dodatka A nije dostignut.""", small))
    # B.2 layer
    s.append(P("""B.2 Ceo sloj Gated DeltaNet-a iz LPDDR5X""", h3))
    rows = [["""Tokeni""", """Jedna glava (taktovi)""", """32 glave na 24 polja (taktovi)""", """Po tokenu""", "Saobraćaj LPDDR5X", """Najveća greška"""]]
    for T_, r in sorted(R["layer"].items(), key=lambda x: int(x[0])):
        rows.append([T_, n0(r["head"]), n0(r["layer"]), f"{r['layer'] / int(T_):.0f}", f"{r['dma'] / 2 ** 20:.1f} MiB",
                     f"{r['err'] * 100:.2f} %"])
    s.append(tbl(rows, [1.4, 3.0, 4.2, 2.0, 3.0, 3.4], ["r"] * 6, fs=6.8))
    s.append(P("""Ulazi dolaze iz LPDDR5X sa dva dela unapred; izlazi se upisuju dva dela iza. Semafori sem16–sem18 (novi u 0.3.2) nose DMA signale. Osam polja uzima po dve glave.""", small))
    # B.3 operators
    s.append(P("""B.3 Attention, ceo sloj Qwen3-Next, banke i MLIR""", h3))
    rows = [["""Kauzalni prefill attention-a, jedna glava""", """Taktovi""", """Nizovi zauzeti""", """Greška"""]]
    for k, r in R["attn"].items():
        T_, d = k.split("x")
        rows.append([f"""{T_} tokena, d = {d}""", n0(r["cycles"]), f"{sum(r['busy']) / 2 / r['cycles'] * 100:.0f} %",
                     f"{r['err'] * 100:.2f} %"])
    s.append(tbl(rows, [7.0, 3.0, 3.0, 3.0], ["l", "r", "r", "r"], fs=6.8))
    rows = [["""Sloj""", """Deo (512 tokena)""", """Taktovi""", """Kako"""]]
    for r in R["qwen"]["rows"]:
        rows.append([r["layer"], r["part"], n0(r["cycles"]), r["how"]])
    s.append(tbl(rows, [1.2, 7.4, 2.2, 6.2], ["l", "l", "r", "l"], fs=6.4))
    q = R["qwen"]["summary"]
    s.append(P(f"""<b>Qwen3-Next (48 slojeva: 36 GDN, 12 attention), prefill od 512 tokena na jednom čipu:</b> {n0(q['model_cycles'])} taktova = {q['model_ms']:.0f} ms, {n0(int(q['tok_per_s']))} tokena u sekundi. MoE uzima {q['moe_share'] * 100:.0f} %: svaki ekspert vidi oko 10 tokena, pa se njegove težine (1,6 GB po sloju) čitaju jednom za malo posla. Poluga je grupisanje prefill-a više agenata (zadatak 16).""", body))
    s.append(P(f"""<b>Banke.</b> Prolaz kompajlera isa/xcc/banks.py raspoređuje bafere u 32 banke SRAM-a od 80 KB (preplitanje na 64 bajta). Za primer attention-a smanjuje prebrojane sukobe banaka sa {n0(R['banks']['before'])} na {n0(R['banks']['after'])}. <b>MLIR.</b> isa/xcc/mlir_lower.py spušta linalg.matmul i operacije po elementima (MLIR Python veze iz IREE) na xcc; MLP blok radi za {n0(R['mlir']['cycles'])} taktova, {R['mlir']['err'] * 100:.2f} % od NumPy-ja.""", body))
    # B.4 NoC
    s.append(P("""B.4 Propusni opseg NoC-a i LPDDR5X (odluka D-009)""", h3))
    rows = [["""Model (svako polje čita 64 KiB iz LPDDR5X)""", """1 polje (B/takt)""", """24 polja (B/takt)""", """Udeo od 1.213"""]]
    for r in R["noc"]:
        rows.append([r["name"], f"{r['one']:.0f}", f"{r['all24']:.0f}", f"{r['all24'] / 1213 * 100:.0f} %"])
    s.append(tbl(rows, [8.4, 2.6, 3.0, 3.0], ["l", "r", "r", "r"], fs=6.8, hl=(4,)))
    nc = R["noc"]
    s.append(P(f"""noc_model: mesh rezerviše svaku vezu XY putanje, port kontrolera i kontroler za trajanje prenosa. Sa vezama od 64 bajta iz 0.3.1, 24 polja dobijaju {nc[1]['all24'] / 1213 * 100:.0f} % LPDDR5X; D-009 širi veze i portove na 192 bajta po taktu i dobija {nc[3]['all24'] / 1213 * 100:.0f} %. Idealni model simulatora iz 0.3.1 uopšte nije imao zagušenje.""", small))
    # B.5 area
    s.append(P("""B.5 Površine iz sinteze""", h3))
    rows = [["""Blok""", """Ćelije""", "ASAP7 (µm²)", "22 nm (µm², × 6 / 0.7)"]]
    for r in R["area"]:
        rows.append([r["block"], r["cells"], f"{float(r['um2_asap7']):.1f}", f"{float(r['um2_22nm']):.0f}"])
    s.append(tbl(rows, [8.0, 2.0, 3.0, 4.0], ["l", "r", "r", "r"], fs=6.8))
    pe8 = float(R["area"][0]["um2_22nm"]); pe16 = float(R["area"][1]["um2_22nm"])
    s.append(P(f"""Yosys sa standardnim ćelijama ASAP7, preračunato na 22 nm odnosom površina (procena). BF16 u ćeliji dodaje {(pe16 / pe8 - 1) * 100:.0f} % jednom PE: {(pe16 - pe8) * 48 * 4096 / 1e6:.0f} mm² na 48 nizova 64 × 64. Još nije uračunato: memorija akumulatora (6 MB po čipu) i širi NoC iz D-009 (oboje u C.1).""", small))
    # B.6 precision
    s.append(CondPageBreak(60 * mm))
    s.append(P("""B.6 BF16 u nizu (odluka D-010)""", h3))
    rows = [["""Operandi prefill-a po delovima (NumPy model, 256 tokena, skala po tenzoru)""", """Greška izlaza""", """Greška stanja"""]]
    hl = ()
    for i, (k, v) in enumerate(R["precision"].items()):
        f = (lambda x: f"{x * 100:.3f} %") if v[0] > 1e-5 else (lambda x: f"{x:.0e}")
        rows.append([k, f(v[0]), f(v[1])])
        if k.startswith("C."):
            hl = (i + 1,)
    s.append(tbl(rows, [11.0, 3.0, 3.0], ["l", "r", "r"], fs=6.8, hl=hl))
    s.append(P("""<b>Odluka D-010 (11. decembar 2026).</b> Ćelija niza računa samo FP8 (i FP4). BF16 ili FP16 operand deli se na FP8 visoki deo i FP8 niski deo (ostatak zaokruživanja), svaki sa skalom po tenzoru; niz sabira hi·hi + hi·lo + lo·hi u FP32. To je tačnije od BF16 u ćeliji (opcija A) i štedi BF16 površinu iz B.5. Greška od 50 % koju je nacrt 0.3.1 navodio za FP8 važi samo bez skaliranja; sa skalom po tenzoru običan FP8 i dalje greši oko 10 %, pa rekurenciji treba podela.""", body))
    s.append(P("""<b>Cena.</b> Simulator naplaćuje tri prolaza za 16-bitne operande (mx_16bit_passes: 3, bilo 2): rekurentni prefill traje oko 35 % više taktova po glavi, a prefill attention-a oko 30 % više, ali su oba mala prema MoE, pa je prefill celog modela oko 2 % sporiji. Rezidualni režim MX.ST, podela BF16 ulaza na VPU-u i drugo učitavanje težina urađeni su u 0.3.3 (dodatak C.1).""", body))
    # B.7 RTL
    s.append(P("""B.7 RTL MX niza""", h3))
    rows = [["""Slučaj""", """RTL prema xcrysim-u""", """RTL prema tačnom""", """Kašnjenje RTL-a (taktovi)""", """xcrysim MM (taktovi)"""]]
    for c in R["cosim"]:
        rows.append([f"M = {c['M']}, {'BF16 (2 prolaza, ćelija 0.3.1)' if c['bf16'] else 'FP8'}",
                     """bit po bit tačno""" if c["rtl_vs_sim"] == 0 else f"{c['rtl_vs_sim']:.1e}", "exact" if c["rtl_vs_exact"] == 0 else f"{c['rtl_vs_exact']:.1e}",
                     str(c["rtl_latency"]), str(c["sim_mm_cycles"])])
    s.append(tbl(rows, [5.6, 2.8, 2.6, 3.0, 3.0], ["l", "r", "r", "r", "r"], fs=6.8))
    s.append(P("""isa/rtl: PE (FP8 množenje, tačne celobrojne delimične sume), niz 64 × 64 sa dvostrukim baferom težina, port za pražnjenje i pločice akumulatora, u Verilog-u; cosim.py ga pokreće u Icarus Verilog-u i poredi sa xcrysim-om. U BF16 slučaju RTL radi dva prolaza (ćelija iz 0.3.1), a xcrysim tri (D-010). BF16 režim ostaje u RTL-u kao referenca za D-010 i biće zamenjen hi/lo nizom. Još nije u RTL-u: epilog pražnjenja (OSM, NORM, skala), DMA i SRAM (zadatak 20, razložen na 20a–20m).""", small))
    return s



def appendix_c():
    """Appendix C: drafts 0.3.3 to 0.3.5, from the result files of isa/pdf (v034.json, banks_v035.json, agents035*.json)
    and step2/results/revd_22nm.csv. The CHANGES_v0.3.x.md files say how each was measured."""
    V = load_json(os.path.join(HERE, "v034.json"))
    BK = load_json(os.path.join(HERE, "banks_v035.json"))
    AG = load_json(os.path.join(HERE, "agents035b.json"))
    s = []
    s += SEC("C", """Nacrti 0.3.3 do 0.3.5""")
    s.append(P("""Tri kratka nacrta usledila su posle 0.3.2 istog dana. Svaki je zatvorio stavke iz isa/TASKS.md; detalji i komande su u isa/CHANGES_v0.3.3.md, CHANGES_v0.3.4.md i CHANGES_v0.3.5.md. Svi brojevi ispod su pokretanja xcrysim-a ili modela agenata, kako kaže svaka tabela.""", body))
    # C.1
    s.append(P("""C.1 FP8 hi/lo putanja i ostale stavke iz 0.3.3""", h3))
    rows = [["""BF16 GEMM 256 × 64 × 64 na FP8 nizu (xcrysim)""", """Greška, relativna prema maksimumu"""],
            ["""3 prolaza, FP32 izlaz""", "7.2 · 10<super>−4</super>"], ["""3 prolaza, izlaz upisan kao FP8 hi + lo""", "1.5 · 10<super>−3</super>"],
            ["""3 prolaza, izlaz upisan kao BF16""", "2.7 · 10<super>−3</super>"], ["1 FP8 pass", "4.7 · 10<super>−2</super>"]]
    s.append(tbl(rows, [CW - 4.5, 4.5], ["l", "r"], fs=6.8))
    s += B(["""<b>VQRES vd, vs</b> daje v − fp8(v), FP8 niski deo, na VPU-u. <b>MX.CFG bit 18 (resid)</b> tera MX.ST da upiše ostatak zaokruživanja Y − cvt(Y) umesto Y, pa pražnjenje daje niski deo. BF16 ili FP16 blok težina učitava se kao dva FP8 bloka (mx_16bit_ldw_loads: 2).""",
            """<b>Budžet čipa, D-48, 22 nm:</b> 379 mm² središnje (373–426) sa NoC ruterima (3,3–5,2 mm²) i memorijom akumulatora (19–36 mm², traži ponudu za memorijski kompajler). D-011 zadržava ćeliju FP8 + FP4 × 2 u modelu: oko 415 mm².""",
            """<b>Grupisanje prefill-a:</b> 92,7 ms za jednog agenta, 16,2 ms po agentu od 16 agenata po prolazu (MoE težine se čitaju jednom).""",
            """<b>GQA sa K/V iz LPDDR5X:</b> 512 novih tokena na 24 polja traje 1,09 ms pri kontekstu 8.192 i 4,25 ms pri 32.768.""",
            """<b>Banke SRAM-a u simulatoru:</b> 32 banke, preplitanje na 64 bajta, sukobi se naplaćuju i broje u xcry_hpm7 (bank_model: true)."""])
    # C.2
    s.append(P("""C.2 GDN glava na dva polja sa deljenom inverzijom""", h3))
    a, b = V["512"], V["1024"]
    rows = [["""Taktovi""", """512 tokena""", """1.024 tokena"""],
            ["""Glava na jednom polju (u SRAM-u, podešeno)""", n0(a["head_skew"]), n0(b["head_skew"])],
            ["""Pola glave, inverzija ponovljena (0.3.3)""", n0(a["half_dup"]), n0(b["half_dup"])],
            ["""Pola glave, inverzija deljena (0.3.4)""", n0(a["half_share"]), n0(b["half_share"])],
            ["""GDN sloj, 32 glave na 24 polja, bez podele""", n0(a["layer"]), n0(b["layer"])],
            ["""Sloj, podeljene glave (0.3.3)""", n0(a["layer_split"]), n0(b["layer_split"])],
            ["""Sloj, podeljene glave, deljena inverzija (0.3.4)""", f"{n0(a['layer_share'])} ({(a['layer_share'] / a['layer'] - 1) * 100:.0f} %)",
             f"{n0(b['layer_share'])} ({(b['layer_share'] / b['layer'] - 1) * 100:.0f} %)"],
            ["""Isto sa kreditima za slotove i rasporedom banaka (0.3.5)""", "82,938", "—"]]
    s.append(tbl(rows, [CW - 6.0, 3.0, 3.0], ["l", "r", "r"], fs=6.8, hl=(6,)))
    s.append(P("""Redovi stanja jedne glave su nezavisni, pa dva polja uzimaju po pola dimenzije vrednosti (dv = 64). Inverzija (I + A)<super>−1</super> jednog dela zavisi samo od K i kapija, pa je svako polje računa za naizmenične delove i šalje [Tb | Tbg] multicast-om u prijemni slot RX[c mod 8] na oba polja (NOC.MCAST, maska u CSR xcry_mcast).""", body))
    s.append(P("""<b>Krediti za slotove (0.3.5).</b> Prijemnik javlja sem16 kada pročita deo partnera, a kasnije u istom delu šalje NOC.SEND od 64 bajta čiji s podiže sem12 kod partnera. Pošiljalac počinje sa 4 kredita i čeka sem12 pre nego što pošalje deo c ≥ 8. sem12 se oslobodio jer se Wn i E strogo smenjuju u toku MX0 i sada dele jedan semafor; polje w formata A doseže samo sem0–sem15. Cena: +0,07 % na pola glave.""", body))
    # C.3
    s.append(P("""C.3 Raspored banaka""", h3))
    rows = [["""512 tokena""", """Taktovi sukoba pre → posle""", """Taktovi pre → posle"""],
            ["""GDN prefill, jedna glava (0.3.4, BANK_SKEW)""", f"{n0(a['conf_no_skew'])} → {n0(a['conf_skew'])}", f"{n0(a['head_no_skew'])} → {n0(a['head_skew'])}"],
            ["""Prefill attention-a, d = 256 (0.3.5)""", "1,252 → 1,056", "43,215 → 43,169"],
            ["""GQA, kontekst 2.048, 2 polja (0.3.5)""", "158,136 → 133,780", "1,457,237 → 1,456,390"],
            ["""Pola glave sa deljenom inverzijom (0.3.5)""", "2,670 → 1,332", "31,905 → 31,763"]]
    s.append(tbl(rows, [CW - 8.4, 4.6, 3.8], ["l", "r", "r"], fs=6.8))
    s.append(P(f"""xcc/banks.tune_skew za svaki bafer redom zadržava pomeraj (0 do 1.024 bajta ispred njega) koji najviše smanjuje taktove sukoba iz xcry_hpm7, a zatim taktove. Podešeno na 256 tokena ({len(BK['half']['skew'])} pomerenih bafera kod pola glave), provereno na 512. Sukobi se preklapaju sa drugim poslom, pa se taktovi menjaju za manje od 0,5 %, osim u GDN prefill-u. GQA zadržava oko 9 % taktova sukoba; njegovom K/V prstenu treba dopuna koraka redova (zadatak 34).""", small))
    # C.4
    s.append(P("""C.4 FP4 × FP4 dvostrukom brzinom FP8""", h3))
    s += B(["""MX.LDW sa MXFP4 ili NVFP4 deskriptorom: blok težina do 128 × 64 (dve težine po ćeliji), 64 takta.""",
            """MX.MM / MX.MMZ sa oba operanda u FP4: K ≤ 128 za M + 127 taktova, 2 × 4.096 MAC po taktu i nizu.""",
            """FP4 težine sa FP8 aktivacijama (W4A8): K ≤ 64, brzina FP8 (zadatak 33).""",
            """Testovi: rezultat prema NumPy-ju, broj MAC-ova, taktovi zauzetosti jednaki FP8 bloku sa K = 64, granice (test_v035.py)."""])
    # C.5
    s.append(P("""C.5 Model agenata i tabela varijanti""", h3))
    rows = [["""Agenti, 8k / 64k / alati 512""", "D-48 Duo", "D-64 Duo"]]
    for lab, k in (("""Faktor 10,3 (D-010), FP8, prilagodljivo ograničenje""", "rec 10.3, FP8"), ("""Faktor 8,75 (deljena inverzija), FP8""", "rec 8.75, FP8"),
                   ("""Faktor 8,75, FP4 × 2 (osnova 0.3.5)""", "rec 8.75, FP4 x2")):
        rows.append([lab] + ["{} / {} / {}".format(*[AG[f"D-{n} Duo, {k}"][x] for x in ("8k", "64k", "alati 512")]) for n in (48, 64)])
    s.append(tbl(rows, [CW - 7.0, 3.5, 3.5], ["l", "r", "r"], fs=6.8, hl=(3,)))
    s.append(P("""<b>Prilagodljivo ograničenje prefill-a (D-012).</b> Spojeni prolaz prefill-a ograničava se na 2.048 tokena samo kada je prefill kruga dug ili je poslednji korak generisanja trajao duže od 50 ms; hladni start se ne računa. Zadržava dobitak fiksnog ograničenja pri 8k (152 umesto 136 agenata pri faktoru 10,3) bez njegovog gubitka sa alatima (320 umesto 264). <b>Faktor 8,75</b> = 10,3 × 83.062 / 97.738: sloj iz 0.3.4 prema sloju iz 0.3.3 (zadatak 35: izmeriti ga direktno).""", body))
    rows = [["""Kartica (step2/revd_22nm.py, osnova 0.3.5)""", """Snaga""", """Cena""", """Agenti 8k / 64k / alati""", "vs. GPU 2029"]]
    for r in load_csv(os.path.join(os.path.dirname(REPO), "step2", "results", "revd_22nm.csv")):
        if r["varijanta"].endswith("64 GB"):
            continue
        name = "GPU 2029 (assumed)" if r["varijanta"].startswith("GPU") else r["varijanta"]
        rows.append([name, r["snaga_w"] + " W", "$" + n0(int(float(r["cena_usd"]))),
                     " / ".join(n0(int(r[x])) for x in ("agenata_8k", "agenata_64k", "agenata_alati 512")),
                     f"{float(r['odnos_8k']):.2f} / {float(r['odnos_64k']):.2f} / {float(r['odnos_alati 512']):.2f}"])
    s.append(tbl(rows, [5.2, 1.8, 2.2, 4.0, 3.8], ["l", "r", "r", "r", "r"], fs=6.8))
    s.append(P("""Prilagodljivo ograničenje važi i za GPU (ranije 352 / 168 / 832). Najveći deo dobitka K1 dolazi od FP4 × 2; važi samo ako se aktivacije GEMM-ova u Qwen3-Next kvantizuju u FP4 bez stvarnog gubitka kvaliteta (zadatak 32). Bez toga D-48 Duo opslužuje 160 / 72 / 320.""", small))
    return s


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.5_SR.pdf")
    build(out)
    print("written", out)
