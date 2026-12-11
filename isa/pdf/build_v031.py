"""PDF: CRYODYNE K1 - Xcry instruction set, draft 0.3.1 (English, Swiss style).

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
import drawings_en as D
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


def tbl(rows, widths, align=None, fs=7.0, hl=()):
    rows = [[fix(c) for c in r] for r in rows]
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
        self.p = Paragraph(f"<b>{self.title}</b><br/>Decided on 11 December 2026: {self.default}", S("dx", size=8.4, lead=11.5))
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
            r = run_prefill(T_, basic=b)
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
             ("MX0 · weights", lambda t, u, o: o.endswith(".LDW"), INK),
             ("MX0 · array", lambda t, u, o: u == "MX0" and o.endswith(".MM"), mx_col),
             ("MX0 · drain port", lambda t, u, o: u == "MX0" and o.endswith((".ST", ".RSCALE")), INK)]
    tot = R["mm02"]["cycles"]
    F = {}
    F["tl02"] = D.Timeline(R["mm02"]["chip"].log, lanes[:3], tot, None,
                           title=f"Example 9.1, draft 0.2 timing and program: {n0(tot)} cycles")
    F["tl03"] = D.Timeline(R["mm03"]["chip"].log, lanes, tot,
                           ("Figure 6.", f"Example 9.1 in xcrysim, same scale. Red MX0.MM, black MX0.ST. Draft 0.3: {n0(R['mm03']['cycles'])} cycles; the store drains while the next block computes."),
                           title=f"Example 9.1, draft 0.3 (pipelined array, two accumulators): {n0(R['mm03']['cycles'])} cycles")
    lanes_at = [("DMA (gather)", lambda t, u, o: u == "DMA", G2),
                ("MX0 · weights", lambda t, u, o: o.endswith(".LDW"), INK),
                ("MX0 · array", lambda t, u, o: u == "MX0" and o.endswith(".MM"), mx_col),
                ("MX0 · drain (softmax)", lambda t, u, o: u == "MX0" and o.endswith((".ST", ".RSCALE")), INK)]
    F["tl_at"] = D.Timeline(R["at03"]["chip"].log, lanes_at, R["at03"]["cycles"],
                            ("Figure 8.", f"Example 9.2, draft 0.3: {n0(R['at03']['cycles'])} cycles (draft 0.2: {n0(R['at02']['cycles'])}). Softmax runs in the drain port; the VPU is idle."),
                            title="Example 9.2 decode attention step with fused online softmax")
    return F


# ----------------------------------------------------------------- document
def build(out):
    R = measure()
    F = timelines(R)
    ag = load_json(os.path.join(REPO, "results", "agents_stu.json"))
    doc = SW.Doc(out, "K1 · Xcry", "Instruction set, draft 0.3.1", date="11 December 2026",
                 version="Draft 0.3.1", conf="Confidential")
    pfp, pfb = R["pf"][(512, False)], R["pf"][(512, True)]
    a031 = load_json(os.path.join(REPO, "results", "agents_031.json"))["measured 8.3"]
    cw = doc.cw
    s = []
    mm02, mm03, at02, at03 = R["mm02"], R["mm03"], R["at02"], R["at03"]
    gd = {(t, w): (a, b) for t, w, a, b in R["gdn_sweep"]}

    # ============================================================ cover
    s += [Spacer(1, 26 * mm), Rule(space=(0, 10)),
          P("Xcry", S("cv1", font="InD", size=64, lead=66, color=RED)),
          P("Instruction set of the K1 chip family", S("cv2", font="InD", size=25, lead=30)),
          P("Draft 0.3.1 · execution model, encoding, memory model, exceptions, host interface, multi-chip, "
            "examples and measurements", S("cv3", font="InDM", size=12.5, lead=17, color=G1, spaceAfter=16)),
          Figures([("55", "instructions\n(46 in draft 0.2)"), (f"{mm03['mx_util'] * 100:.0f} %", "array utilisation, ex. 9.1\n(53 % in draft 0.2)"),
                   (f"{at02['cycles'] / at03['cycles']:.1f}×", "faster decode attention\nstep, ex. 9.2"),
                   (f"{gd[(16, 128)][0] / 16 / pfp['per_token']:.1f}×", "faster recurrent prefill\non the arrays, appendix A")], accent=(0,), size=27),
          Spacer(1, 20 * mm)]
    meta = [["Document", "Draft 0.3.1 · 11 December 2026 · supersedes draft 0.3 of 10 December 2026 and draft 0.2 of 9 December 2026"],
            ["Chip", "K1-22rD-48 (D-48): K1 family, 22 nm, revision D, 48 systolic arrays in 24 tiles. "
                     "The tile count is now a parameter NTILES; the 14 nm variant uses 32 tiles."],
            ["Source of truth", "isa/xcry.yaml (version 0.3.1) in github.com/urosn/cryodyne-arch"],
            ["Verification", "xcrysim simulator, 47 tests, 8 example programs and two generated operators (GEMM, chunked Gated DeltaNet prefill), all compared with NumPy"],
            ["Status", "Architecture proposal. Cycle counts come from the simulator's estimated timing model, "
                       "not from RTL or silicon. Areas are estimates until synthesis."]]
    s.append(T([["", ""]] + meta, [3.0, CW - 3.0], header=False))
    s.append(PageBreak())

    # ============================================================ 00 summary
    s += SEC("00", "Summary", need=80 * mm)
    s.append(P("Draft 0.3 closes the gaps found in the review of draft 0.2. It changes the instruction set where "
               "the simulator showed lost performance, specifies everything an RTL team needs that draft 0.2 left "
               "open, adds chip-to-chip addressing, and aligns the performance model with the ISA. Three choices that "
               "change cost or product scope were decided on 11 December 2026. Draft 0.3.1 adds the chunked prefill of "
               "recurrent layers, simulated end to end, and the four small array features it needed.", SW.lead))
    rows = [["Example (xcrysim)", "Draft 0.2", "Draft 0.3.1", "Change", "Result vs. reference"],
            ["9.1 matrix multiply 256×256 · 256×128", f"{n0(mm02['cycles'])} cyc · {pct(mm02['mx_util'])}",
             f"{n0(mm03['cycles'])} cyc · {pct(mm03['mx_util'])}", f"{mm02['cycles'] / mm03['cycles']:.2f}×", "bit-identical to NumPy"],
            ["9.1 at 256×1024 · 1024×512", f"{n0(R['mm_sweep'][2][1])} cyc · {pct(R['mm_sweep'][2][2])}",
             f"{n0(R['mm_sweep'][2][5])} cyc · {pct(R['mm_sweep'][2][6])}", f"{R['mm_sweep'][2][1] / R['mm_sweep'][2][5]:.2f}×", "bit-identical"],
            ["9.2 decode attention step, context 256", f"{n0(at02['cycles'])} cyc", f"{n0(at03['cycles'])} cyc",
             f"{at02['cycles'] / at03['cycles']:.1f}×", "bit-identical to same-procedure reference"],
            ["9.3 Gated DeltaNet, 1 token (decode), W = 128", f"{n0(gd[(1, 128)][0])} cyc", f"{n0(gd[(1, 128)][1])} cyc",
             f"{gd[(1, 128)][0] / gd[(1, 128)][1]:.2f}×", "output 1.2·10<super>−7</super>"],
            ["9.3 Gated DeltaNet, 16 tokens, W = 128", f"{n0(gd[(16, 128)][0])} cyc", f"{n0(gd[(16, 128)][1])} cyc",
             f"{gd[(16, 128)][0] / gd[(16, 128)][1]:.2f}×", "state after FP16 2.5·10<super>−4</super>"],
            ["A. GDN prefill, 512 tokens, one head", f"{gd[(16, 128)][0] / 16:.0f} cyc/token (STU)", f"{pfp['per_token']:.0f} cyc/token (arrays)",
             f"{gd[(16, 128)][0] / 16 / pfp['per_token']:.1f}×", f"{pfp['err_o'] * 100:.2f} % vs float64"],
            ["GEMM 256×1024×2048 by xcc, 1 tile, both arrays", f"{n0(R['xcc'][-1][2])} cyc · {pct(R['xcc'][-1][3])}",
             f"{n0(R['xcc'][0][2])} cyc · {pct(R['xcc'][0][3])}", f"{R['xcc'][-1][2] / R['xcc'][0][2]:.2f}×", "bit-identical"]]
    s.append(tbl(rows, [5.4, 2.8, 2.8, 1.4, 4.6], ["l", "r", "r", "r", "l"], fs=7.0))
    s.append(P("<b>What changed, in one line each.</b>", body))
    s += B(["<b>Array pipelining.</b> MX.MM releases the array input after M cycles; back-to-back MX.MM no longer wait for the drain. "
            "MX.ST and the new MX.RSCALE use a separate accumulator port with a hardware interlock per accumulator.",
            "<b>Softmax in the array epilogue.</b> MX.ST computes the online softmax (row max, exp, row sum, rescale factor) while it "
            "drains; MX.RSCALE rescales the output accumulator. Decode attention no longer touches the VPU.",
            "<b>STU.GDN.</b> One asynchronous instruction does T Gated DeltaNet tokens in one pass over the state rows, reading "
            "and writing the state once, with 3 multiply-adds per element and token instead of 4 plus two load/store passes.",
            "<b>VPU 64 lanes</b> with compare, select, arg-max and a top-16 merge for MoE routers; VSETVL sets the vector length.",
            "<b>Specified for RTL:</b> memory ordering across tiles and LPDDR, race behaviour, exceptions, watchdog, NoC and memory "
            "controllers, barrier semantics, BAR0 register map, reset and boot, instruction memory, debug and counters, "
            "NaN and subnormal rules, per-channel scales, chunked prefill, NTILES parameter, scale_off and GATHER count.",
            "<b>Multi-chip:</b> 40-bit addresses now reach tiles and LPDDR of up to 8 chips; remote semaphores and sends cross the chip link.",
            "<b>Model aligned with the ISA:</b> STU throughput from the simulator instead of TF/8, FP4 at the FP8 rate, and the D-48 "
            "variants now take the K1 path of the model. A Duo with STU width 128 serves "
            f"{a031['8k']} agents at 8k context.",
            "<b>0.3.1: chunked prefill on the arrays.</b> Accumulators addressed in 64-row tiles, MX.MMZ (multiply and "
            "overwrite), a triangular mask in the epilogue, and BF16 operands at half the FP8 rate. With them the Gated "
            f"DeltaNet prefill runs on both arrays at {pfp['per_token']:.0f} cycles per token and head, {pfp['err_o'] * 100:.2f} % from the "
            "exact recurrence."])
    s.append(P("<b>Decisions</b> (section 13, taken on 11 December 2026): STU width 128 MAC lanes per tile; multi-tenant chip "
               "with partitions and per-tile DMA windows; a dedicated CVA6 controller runs the chip. "
               "Two items wait for outside input: SerDes IP on Samsung 14 nm and the SerDes area next to LPDDR5X.", body))
    s.append(P("<b>How to read.</b> Sections 1–6 describe the machine and the instructions, 7 memory, 8 exceptions and recovery, "
               "9 the host interface and chip control, 10 multi-chip, 11 examples, 12 the performance model, 13 decisions, "
               "14 the compiler, 15 the decision log, 16 the simulator, 17 the change log. Every speed claim says whether it was "
               "measured in the simulator, computed by a model, or estimated.", small))

    # ============================================================ 01 intro
    s += SEC("01", "Introduction")
    s.append(P("This draft defines the programming model of the K1 chip family: what software sees and which instructions "
               "control every part of the chip. The reference chip is K1-22rD-48 (short D-48): family K1, 22 nm, revision D, "
               "48 systolic arrays. Draft 0.3 makes the tile count a parameter, NTILES, so that the same ISA covers the "
               "24-tile chip on 22 nm and the 32-tile chip planned for 14 nm. Each tile has two 64×64 systolic arrays; "
               "at 0.9 GHz the 24-tile chip gives about 354 TFLOPS in FP8.", body))
    s.append(P("The ISA has three levels, each with its own reader:", body))
    s += N(["<b>Host command queue.</b> The host sends work descriptions over PCIe 4.0 x16: kernel launches, transfers, events. "
            "Used by the driver.",
            "<b>Tile core ISA.</b> Every tile has a small RISC-V control core (RV32IMAF + Zicsr) with the Xcry extension, through "
            "which the core issues orders to the accelerator units. Used by the compiler.",
            "<b>Micro-architectural units.</b> Systolic arrays (MXU), vector unit (VPU), state unit (STU) and DMA. Software sees "
            "them only through Xcry instructions and their status registers."])
    s.append(P("Three principles decide everything else:", body))
    s += B(["<b>Explicit memory.</b> No data cache; a scratchpad SRAM that software allocates. No cache misses, predictable time.",
            "<b>Asynchronous offload.</b> The core issues an order and moves on; it waits only at an explicit synchronisation point "
            "(the pattern of the PULP Snitch core planned as the base).",
            "<b>Deterministic flow.</b> The same program on the same data gives the same order of operations and the same result, bit for bit."])
    s.append(P("<b>Status.</b> Draft 0.3.1, checked in the simulator. isa/xcry.yaml is still the single source: the assembler, the "
               "simulator and the instruction reference are generated from it. Eight example programs (four from draft 0.2 and "
               "their 0.3 versions), two generated operators and 47 tests pass. Codes and latencies are a proposal; the timing model is an estimate.", body))
    s.append(P("<b>Compatibility with draft 0.2.</b> Every draft 0.2 program still assembles and runs. Two things differ: the VPU "
               "now has 64 lanes and resets to vector length 64, so a program written for 16 lanes starts with "
               f"{mn('VSETVL')} (example 9.2 needs two extra instructions); and the scale_off descriptor field is now 24 bits, signed. "
               "The draft 0.2 timing model can be selected in the simulator (timing mx_pipelined: false) and reproduces every draft 0.2 number.", body))

    # ============================================================ 02 execution model
    s += SEC("02", "Execution model")
    s.append(P("D-48 is a mesh of NTILES identical tiles. Each tile runs its own program on its RISC-V core over its own memory, "
               "and tiles exchange data over the network-on-chip (NoC). In draft 0.3 no tile is special: commands from the host "
               "are read by the chip controller (decision 3), not by one of the tiles.", body))
    s += [Spacer(1, 3), D.ChipTile(("Figure 1.", "The chip and one tile. The core only issues orders; the units compute.")), Spacer(1, 6)]
    s.append(P("What each unit does:", body))
    s += B(["<b>Systolic arrays (MX0, MX1).</b> Two 64×64 arrays, 7.37 TFLOPS each in FP8 at 0.9 GHz. Projections, FFN, MoE experts "
            "and attention. Each array has an input side (weights, activations) and a drain side (accumulator port with epilogue).",
            "<b>Vector unit (VPU).</b> 64 FP32 lanes in 2048-bit registers: norms, quantisation, element-wise work, routers (top-k), "
            "masks. Softmax of attention moved to the array epilogue.",
            "<b>State unit (STU).</b> Updates the state of recurrent layers. STU.GDN is asynchronous and streams the state from SRAM; "
            "the synchronous draft 0.2 instructions remain for Mamba-2.",
            "<b>DMA.</b> Moves rectangular blocks between LPDDR5X, local SRAM, other tiles and other chips; gathers paged KV cache."])
    s.append(P("<b>How one order flows.</b> The core writes a tensor descriptor and issues a DMA order that signals a semaphore, "
               "say sem1, when it ends. It then issues an MX order with w=1, which starts only when sem1 is above zero. "
               "The core moves on and waits only where it really needs a result (SEM.WAIT).", body))
    s += [Spacer(1, 3), D.Lifecycle(("Figure 2.", "One order: DMA signals sem1, MX0.MM waits for it in its queue, and the core goes on.")), Spacer(1, 6)]
    s.append(P("<b>Queues in draft 0.3.</b> Each tile has five in-order queues: DMA, STU, and for each array a compute queue "
               "(MX.LDW, MX.SWAP, MX.MM, MX.ZERO) and a drain queue (MX.CFG, MX.ST, MX.RSCALE). Orders in one queue start in issue "
               "order. Between the compute and drain queues of one array, a per-accumulator scoreboard keeps program order: "
               "an MX.ST or MX.RSCALE on acc<i>a</i> waits for every earlier MX.MM on acc<i>a</i>, and an MX.MM or MX.ZERO on "
               "acc<i>a</i> waits for every earlier MX.ST or MX.RSCALE on acc<i>a</i>. MX.MM after MX.MM on the same accumulator "
               "streams without waiting. Nothing else orders different queues except semaphores.", body))
    s.append(P("Parallelism has three levels: tiles run at the same time; in a tile the units overlap; in an array 4,096 cells "
               "multiply in the same cycle. The compiler splits the model over tiles; the ISA gives it the tools to keep every "
               "level busy.", body))

    # ============================================================ 03 data types
    s += SEC("03", "Data types and arithmetic")
    s.append(P("The arrays multiply FP8 and block-scaled 4-bit formats and always add in FP32. VPU and STU compute in FP32. "
               "Other formats are only read and written; VLD, VST, STU.GDN and the MX epilogue convert on the way. "
               "Each type has a 4-bit code (field dt of the descriptor).", body))
    rows = [["dt", "Type", "Bits", "Layout", "Use"],
            ["0x0", "FP32", "32", "IEEE 754", "accumulators, VPU, STU, statistics"],
            ["0x1", "BF16", "16", "1-8-7", "activations, outputs"],
            ["0x2", "FP16", "16", "1-5-10", "recurrent state in SRAM and LPDDR"],
            ["0x3", "FP8 E4M3", "8", "1-4-3, max 448, no infinity", "weights and activations in the MXU, KV cache"],
            ["0x4", "FP8 E5M2", "8", "1-5-2, max 57,344, has infinity", "KV cache with wider range"],
            ["0x5", "MXFP4", "4 + 8/32", "E2M1, block 32, scale E8M0", "weights (OCP MX)"],
            ["0x6", "NVFP4", "4 + 8/16", "E2M1, block 16, scale E4M3", "weights and KV cache"],
            ["0x7", "INT8", "8", "two's complement", "older quantised models, with per-channel scale (below)"],
            ["0x8", "U32", "32", "unsigned", "offset tables for GATHER and SCATTER"],
            ["0x9–0xF", "reserved", "", "", ""]]
    s.append(tbl(rows, [1.2, 1.9, 1.5, 4.6, 7.8], fs=7.0))
    s += [D.FP4Block(("Figure 3.", "Four-bit formats: E2M1 elements and one scale per block.")), Spacer(1, 4)]
    s.append(P("<b>16-bit operands in the arrays (0.3.1).</b> MX.LDW and MX.MM also accept BF16 and FP16. The array takes "
               "two passes for them, so they run at half the FP8 rate, the same ratio as current GPUs. The chunked prefill of "
               "recurrent layers needs it: in FP8 its error is about 50 %, in BF16 0.4 % (appendix A). Area cost is not yet "
               "known; it needs synthesis of one array cell.", body))
    s.append(P("<b>FP4 speed.</b> The array unpacks FP4 with its block scale on load and multiplies at the FP8 rate. FP4 halves "
               "memory and bandwidth for weights; it does not double FLOPS. The performance model now uses the same rule (section 12).", body))
    s.append(P("<b>Special values (new in 0.3).</b> The rules below are what the RTL must implement and what the simulator uses:", body))
    rows = [["Case", "Rule"],
            ["Rounding", "round-to-nearest-even everywhere; xcry_fcsr.RM can select round-toward-zero for tests only"],
            ["Overflow when converting to FP8, BF16, FP16, FP4", "saturate to the largest finite value (default); xcry_fcsr.SAT=0 gives infinity, or NaN for E4M3"],
            ["NaN inputs", "propagate: any NaN operand gives a canonical NaN in FP32; MX accumulators keep NaN until MX.ZERO; "
                           "NaN converts to the NaN code of E4M3/E5M2/BF16/FP16; FP4 has no NaN, so its block scale is set to NaN"],
            ["Infinity", "allowed in FP32; exp(−∞) = 0 (masked attention scores); ∞ − ∞ = NaN; sticky flag in xcry_fcsr"],
            ["Subnormal inputs", "honoured in all formats, including FP8 and FP4 scale E4M3; never flushed on input"],
            ["Subnormal FP32 results", "kept by default; xcry_fcsr.FTZ=1 flushes VPU, STU and accumulator results to zero"],
            ["Flags", "invalid, overflow, saturation are sticky bits in xcry_fcsr; they never trap"]]
    s.append(tbl(rows, [5.2, CW - 5.2], fs=6.9))
    s.append(P("<b>Per-channel and per-token scales (new in 0.3).</b> INT8 and FP8 models need a scale per output channel and often "
               "one per token. The array epilogue now applies both: MX.CFG bit 12 selects a 1×N FP32 vector (td in bits 15:13) "
               "that multiplies every column, and rowop = 3 (ROWSCALE) multiplies every row by column 2 of the row-statistics "
               "descriptor. Order in the epilogue: acc × scalar × column scale, + bias, row operation, activation, conversion.", body))

    # ============================================================ 04 state
    s += SEC("04", "Architectural state")
    rows = [["Group", "Count and width", "Read and written by", "Note"],
            ["Integer registers x0–x31", "32 × 32 bit", "core", "RV32I; x0 is zero"],
            ["Float registers f0–f31", "32 × 32 bit", "core, VPU, STU", "scalars"],
            ["Vector registers v0–v31", "32 × 2048 bit (64 × FP32)", "VPU", "0.3: was 512 bit; v0 is the mask for VSEL"],
            ["Vector length vl", "7 bit", "VSETVL", "0.3: 1–64, reset 64"],
            ["Tensor descriptors td0–td7", "8 × 128 bit", "core writes, units read", "captured when an order is issued"],
            ["Accumulators acc0, acc1 per array", "2 × 2 × (256 × 64 × FP32)", "MX0, MX1", "64 KB each, 256 KB per tile"],
            ["Array weights, active and shadow", "2 × (64 × 64) per array", "MX.LDW, MX.SWAP", "shadow fills while the array computes"],
            ["Epilogue configuration", "per array", "MX.CFG", "act, bias, scale, row op, column scale"],
            ["Semaphores sem0–sem15", "16 × 8 bit", "all units, NoC, core", "sem0 is null; overflow above 255 traps"],
            ["CSRs", "see below", "core", "standard Zicsr space"]]
    s.append(tbl(rows, [4.4, 4.0, 3.4, 5.2], fs=6.9))
    s.append(P("<b>Tensor descriptor.</b> 128 bits; draft 0.3 uses the 8 reserved bits to widen scale_off:", body))
    s += [D.BitFields([("Tensor descriptor", [("scale_off (24, signed)", 24, True), ("lay", 4, False), ("dt", 4, True),
                                             ("stride", 24, False), ("cols", 16, False), ("rows", 16, False), ("base (40 bit)", 40, True)])], 128,
                      ("Figure 4.", "Tensor descriptor, 128 bits. Draft 0.3: scale_off is 24 bits, signed, in bytes.")), Spacer(1, 4)]
    rows = [["Field", "Bits", "Meaning"],
            ["base", "40", "start address (section 7)"],
            ["rows, cols", "2 × 16", "block shape in elements"],
            ["stride", "24", "bytes between rows"],
            ["dt", "4", "data type"],
            ["layout", "4", "bit 0 = T (element (r, c) at base + c·stride + r·size); bits 3:1 reserved"],
            ["scale_off", "24", "0.3: signed byte offset of the block-scale table from base (±8 MB); was 16 bits unsigned. "
                                "The table is dense and row-major: one scale per block of 16 (NVFP4) or 32 (MXFP4) consecutive "
                                "elements of a row, rows × cols / block bytes, independent of stride"]]
    s.append(tbl(rows, [2.2, 1.4, CW - 3.6], fs=6.9))
    s.append(P("<b>Descriptor pairs for gather and scatter.</b> DMA.GATHER and DMA.SCATTER use tdN for one block and tdN+1 for "
               "the U32 offset table. <b>The entry count is n = rows × cols of the table descriptor</b> (0.3 makes this explicit), and "
               "the destination of a gather must have exactly n × block rows, or the order traps with SHAPE. For FP4 blocks each "
               "gathered block brings its own scale table from block base + scale_off and writes it densely at dst.base + dst.scale_off.", body))
    s.append(P("<b>Control and status registers.</b> In the 0x7C0–0x7FF range RISC-V leaves for extensions:", body))
    rows = [["CSR", "Address", "Content"],
            ["xcry_tileid", "0x7C0", "0.3: [4:0] tile, [7:5] chip, [15:8] NTILES; read-only"],
            ["xcry_fcsr", "0x7C1", "rounding, saturation, FTZ, sticky flags"],
            ["xcry_status", "0x7C2", "unit busy bits, error bits per queue"],
            ["xcry_ecc", "0x7C3", "corrected and uncorrectable ECC counts, last address"],
            ["xcry_pwr", "0x7C4", "unit clock gating, tile power level"],
            ["xcry_trap", "0x7C5", "cause, unit and queue of the last unit exception (section 8)"],
            ["xcry_mcast", "0x7C6", "tile mask for NOC.MCAST (NTILES bits)"],
            ["xcry_wdog", "0x7C7", "0.3: watchdog limit for any wait, in units of 1,024 cycles; 0 = off"],
            ["xcry_part", "0x7C8", "0.3: partition id, read-only for the tile"],
            ["xcry_epc", "0x7C9", "0.3: issue PC of the order that raised the last unit exception"],
            ["xcry_cyc, xcry_mxbusy, xcry_dmabytes", "0x7D0–0x7D2", "cycles, MX0 busy cycles, bytes moved"],
            ["xcry_hpm3 … xcry_hpm7", "0x7D3–0x7D7", "0.3: MX1 busy, STU busy, VPU busy, core stall cycles, SRAM bank-conflict cycles"]]
    s.append(tbl(rows, [4.6, 2.2, CW - 6.8], fs=6.9))

    # ============================================================ 05 encoding
    s += SEC("05", "Instruction format and encoding")
    s.append(P("All Xcry instructions are 32 bits wide and live in the custom-0, custom-1 and custom-2 opcode spaces. "
               "Draft 0.3 opens one new class: custom-2 with funct3 = 3, format A, for the asynchronous STU.", body))
    rows = [["Space", "Opcode [6:0]", "funct3 = class"],
            ["custom-0", "0001011 (0x0B)", "0 descriptors · 1 DMA · 2 array MX0 · 3 array MX1"],
            ["custom-1", "0101011 (0x2B)", "0 VPU arithmetic and compare · 1 VPU memory, reductions, VSETVL, VTOPK"],
            ["custom-2", "1011011 (0x5B)", "0 STU synchronous · 1 synchronisation · 2 NoC · <b>3 STU asynchronous (new)</b>"],
            ["custom-3", "1111011 (0x7B)", "reserved"]]
    s.append(tbl(rows, [2.2, 3.0, CW - 5.2], fs=7.0))
    s += [D.BitFields([("Format A (asynchronous)", [("op", 3, True), ("w", 4, True), ("rs2", 5, False), ("rs1", 5, False),
                                                    ("funct3", 3, False), ("s", 5, True), ("opcode", 7, False)]),
                       ("Format R (synchronous)", [("funct7", 7, False), ("rs2", 5, False), ("rs1", 5, False),
                                                   ("funct3", 3, False), ("rd", 5, False), ("opcode", 7, False)]),
                       ("Format I (immediate)", [("sub", 4, False), ("arg", 8, False), ("rs1", 5, False),
                                                 ("funct3", 3, False), ("rd", 5, False), ("opcode", 7, False)])], 32,
                      ("Figure 5.", "Three formats. Red: fields format A adds (operation, semaphore waited on, semaphore signalled)."), h=58), Spacer(1, 4)]
    s.append(P("Format A: w is the semaphore the order waits on (P before it starts; 0 = no wait), s the semaphore it "
               "increments when it completes (0 = none; for NOC.* it is on the destination tile). Format R and I are standard. "
               "Every code comes from isa/xcry.yaml; a test encodes and decodes every instruction with random fields and checks "
               "that codes are unique. Example: MX0.MM acc0, td1, s=2, w=1 = 0x6200A10B.", body))

    # ============================================================ 06 instructions
    s += SEC("06", "Instructions by group")
    s.append(P("Xcry 0.3.1 has 55 instructions in nine classes: 14 asynchronous and 41 synchronous; with two copies of every array "
               "instruction the assembler knows 63 mnemonics. New or changed entries are marked 0.3 or 0.3.1. P(w) means wait on "
               "semaphore w and decrement it; V(s) means increment s. The full pseudocode is in isa/XCRY_REFERENCA.md.", body))
    s.append(P("6.1 Descriptors (synchronous, 1 cycle)", h3))
    s.append(tbl([["Instruction", "Operands", "Pseudocode"],
                  ["TD.SET", "td (rd), x (rs1), field (arg)", "td[rd].field = x[rs1]; 0.3: scale_off is sign-extended from 24 bits"],
                  ["TD.LD", "td (rd), x (rs1)", "td[rd] = SRAM[x[rs1] .. +16]"],
                  ["TD.ADV", "td (rd), x (rs1)", "td[rd].base += x[rs1] (40-bit)"]], [2.4, 4.6, CW - 7.0], fs=6.9))
    s.append(P("6.2 DMA (asynchronous, DMA queue)", h3))
    s.append(tbl([["Instruction", "Operands", "Pseudocode"],
                  ["DMA.2D", "td_dst (rs2), td_src (rs1), s=, w=", "P(w); dst[r][c] = cvt(src[r][c]); V(s)"],
                  ["DMA.GATHER", "td_dst (rs2), td_src (rs1), s=, w=", "P(w); tab = td[rs1+1]; n = tab.rows × tab.cols; for i &lt; n: block(src.base + tab[i]) → dst rows [i·R, i·R+R); V(s)"],
                  ["DMA.SCATTER", "td_dst (rs2), td_src (rs1), s=, w=", "P(w); tab = td[rs2+1]; n = tab.rows × tab.cols; for i &lt; n: src rows [i·R, i·R+R) → block(dst.base + tab[i]); V(s)"]],
                 [2.4, 4.6, CW - 7.0], fs=6.9))
    s.append(P("6.3 Systolic arrays (asynchronous; MX0.* and MX1.*)", h3))
    s += [D.Systolic(("Figure 7.", "Weight-stationary array. Draft 0.3: the input is released after M cycles; stores use the accumulator port.")), Spacer(1, 4)]
    s.append(tbl([["Instruction", "Queue", "Operands", "Pseudocode and timing"],
                  ["MXn.CFG", "drain", "x (rs1), f (rs2)", "epilogue = {act x[1:0], bias x[2] td x[5:3], scale x[6] f[rs2], 0.3: rowop x[8:7] "
                   "(0 none, 1 OSM, 2 NORM, 3 ROWSCALE), stat td x[11:9], column scale x[12] td x[15:13], 0.3.1: mask x[17:16]}"],
                  ["MXn.LDW", "compute", "td_w (rs1)", "shadow = dequant(td_w), zero-padded to 64×64; 64 cycles on the weight port"],
                  ["MXn.SWAP", "compute", "—", "active ↔ shadow after the last LDW; 0.3: the swap travels with the activation wavefront, "
                   "so it waits only until the previous MX.MM has entered (M cycles), not until it ends"],
                  ["MXn.MM", "compute", "acc (rs2), td_a (rs1)", "acc[0:M] += dequant(A) @ active (M ≤ 256, K ≤ 64); 0.3: holds the input M "
                   "cycles, result after M + 127"],
                  ["MXn.ZERO", "compute", "acc (rs2)", "acc = 0; ordered behind earlier stores of that accumulator"],
                  ["MXn.ST", "drain", "td_dst (rs1), acc (rs2)", "Y = acc·scale·colscale + bias; row op; act; convert; M cycles on the drain port "
                   "(+8 with a row op); does not block the array"],
                  ["MXn.RSCALE", "drain", "td_stat (rs1), acc (rs2)", "0.3, new: acc[r, :] *= stat[r].alpha; M + 8 cycles"],
                  ["MXn.MMZ", "compute", "acc (rs2), td_a (rs1)", "0.3.1, new: as MX.MM, but overwrites the tile instead of adding; no MX.ZERO needed"]],
                 [2.0, 1.4, 3.2, CW - 6.6], fs=6.7))
    s.append(P("<b>Accumulator tiles (0.3.1).</b> The accumulator operand selects a 64-row tile: acc<i>n</i> is accumulator "
               "<i>n</i> mod 2 starting at row 64·⌊<i>n</i>/2⌋, so acc0 and acc1 keep their 0.3 meaning and acc2–acc7 name "
               "the lower tiles. An order uses rows from its first row to first row + M; the scoreboard interlocks only orders "
               "whose rows overlap. One array can thus hold eight independent 64 × 64 results, or the 128 × 128 recurrent state "
               "in two accumulators while four tiles stay free. MX.ZERO on acc<i>n</i> clears from its first row to the end.", body))
    s.append(P("<b>Triangular mask (0.3.1).</b> MX.CFG bits 17:16 select a mask applied after scale, column scale and bias: "
               "1 keeps column ≤ row, 2 keeps column &lt; row. Masked elements become 0, or −∞ when the row operation is the "
               "online softmax, which gives causal attention for prefill blocks without a VPU pass.", body))
    s.append(P("<b>Online softmax in the epilogue (rowop = OSM).</b> The statistics descriptor holds one 16-byte row per output row: "
               "m (running max), l (running sum), alpha (last rescale factor), reserved. On MX.ST with OSM, for each row r: "
               "Y = acc·scale, m' = max(m, max Y), P = exp(Y − m'), alpha = exp(m − m'), l' = l·alpha + ΣP; P is written in the "
               "destination type and (m', l', alpha) back to the statistics. The drain port has 64 exp units, a max tree and a sum "
               "tree per array, so one row passes per cycle. NORM divides every row by l at the end.", body))
    s.append(P("6.4 Vector unit (synchronous, 64 lanes FP32)", h3))
    s.append(tbl([["Instruction", "Operands", "Pseudocode"],
                  ["VADD, VSUB, VMUL, VFMA, VMAX, VMIN", "v, v, v", "element-wise; VFMA: v[rd] += v[rs1]·v[rs2]"],
                  ["VADD.F, VSUB.F, VMUL.F, VFMA.F", "v, v, f", "second operand is a scalar"],
                  ["VEXP, VRSQRT, VRCP, VSILU, VGELU", "v, v", "transcendental, 4 cycles for 64 lanes"],
                  ["VCMPLT, VCMPEQ", "v, v, v", "0.3: v[rd][i] = 1.0 if true else 0.0"],
                  ["VSEL", "v, v, v", "0.3: v[rd][i] = v0[i] ≠ 0 ? v[rs1][i] : v[rs2][i]"],
                  ["VLD, VST", "v, td, x", "elements x … x+vl−1 of the block; 128 bytes per cycle"],
                  ["VREDMAX, VREDSUM", "f, v", "over vl lanes, fixed tree order"],
                  ["VREDARGMAX", "x, v", "0.3: index of the first maximum over vl lanes"],
                  ["VTOPK", "v, v, x", "0.3: merges (v[rs1][i], x[rs2]+i) into the sorted top-16 in v[rd] (values) and v[rd+1] (indices); 4 cycles"],
                  ["VBCAST", "v, f", "all 64 lanes"],
                  ["VQUANT.NV4", "v, td, x", "each 16 lanes → one NVFP4 block with FP8 scale"],
                  ["VSETVL", "x, x", "0.3: vl = min(x[rs1], 64); x[rd] = vl"]], [5.3, 1.8, CW - 7.1], fs=6.8))
    s.append(P("A top-10 router over 512 experts takes 8 VLD + 8 VTOPK, about 50 cycles per token; the test "
               "test_vtopk_router_top10_of_512 checks it against NumPy. VPU throughput is now 128 FLOP per cycle per tile, "
               "2.8 TFLOPS FP32 per chip, a ratio of 128:1 to the arrays instead of 512:1.", body))
    s.append(P("6.5 State unit", h3))
    s.append(tbl([["Instruction", "Format", "Operands", "Pseudocode"],
                  ["STU.GDN", "A, async", "td_n (rs1), td_g (rs2), s=, w=",
                   "0.3: S = td[n], K, V, Q = td[n+1..n+3] (T × d), O = td[n+4]; g = td[rs2] (T × 2: alpha, beta). For t &lt; T: "
                   "S = αS; u = S k; S += β (v − u) kᵀ; o = S q. One pass over the rows of S; S read and written once."],
                  ["STU.LD, STU.ST, STU.SCALE, STU.RANK1, STU.DELTA, STU.QRY", "R, sync", "as in 0.2", "kept for Mamba-2 and for tests"]],
                 [3.6, 1.6, 3.4, CW - 8.6], fs=6.8))
    s.append(P("<b>Why one pass works.</b> Row i of the new state depends only on row i of the old state: u<sub>i</sub> = S<sub>i</sub>·k, "
               "S'<sub>i</sub> = α S<sub>i</sub> + β (v<sub>i</sub> − α u<sub>i</sub>) kᵀ, o<sub>i</sub> = S'<sub>i</sub>·q. The STU "
               "streams rows from SRAM, applies all T tokens to a row while it is in the unit, and writes it back. The α scaling "
               "is kept as a running row factor and applied once at write-back, so a token costs 3 multiply-adds per state "
               "element (S·k, S·q, rank-1 update) instead of 4, and the state crosses the SRAM port once per instruction, "
               "not twice per token. The STU width W is the number of FP32 multiply-add lanes per tile (decision 1: W = 128); "
               f"time per instruction = T · ⌈3·d<sub>k</sub>·d<sub>v</sub> / W⌉ + 16 cycles.", body))
    rows = [["Tokens T per instruction", "W (MAC lanes)", "Draft 0.2 sequence (LD, SCALE, DELTA, QRY, ST)", "Draft 0.3 STU.GDN", "Speed-up"]]
    for t in (1, 4, 16):
        for w in (64, 128, 256):
            a, b = gd[(t, w)]
            rows.append([str(t), str(w), f"{n0(a)} cyc ({n0(round(a / t))} per token)", f"{n0(b)} cyc ({n0(round(b / t))} per token)", f"{a / b:.2f}×"])
    s.append(tbl(rows, [3.0, 2.0, 5.4, 4.4, 2.2], ["l", "r", "r", "r", "r"], fs=6.8, hl=(5,)))
    s.append(P("Measured in xcrysim, head 128 × 128, FP16 state. Same number of multipliers on both sides, so the gain is not "
               "more hardware: it is the removed load/store passes (decode, T = 1: 2×) and the fourth multiply (T = 16: 1.4×). "
               "T = 4 is the decode step with three speculative tokens (MTP), the case the agent model uses.", small))
    s.append(P("6.6 Synchronisation (synchronous)", h3))
    s.append(tbl([["Instruction", "Operands", "Pseudocode"],
                  ["SEM.WAIT", "sem (arg)", "P(sem): wait while sem = 0, then decrement; watchdog applies"],
                  ["SEM.SIGNAL", "sem (arg)", "V(sem) locally"],
                  ["SEM.SIGNAL.R", "sem (arg), x (rs1)", "V(sem) on tile x[rs1][4:0] of chip x[rs1][7:5] if x[rs1][8] = 1, else this chip; "
                   "0.3: release of all completed orders and core stores (section 7)"],
                  ["BAR", "x (rs1)", "barrier over the tiles in mask x[rs1]; semantics in section 7"],
                  ["FENCE.ACC", "—", "wait until every queue of the tile is empty and every order complete"]], [2.6, 3.2, CW - 5.8], fs=6.9))
    s.append(P("6.7 Network-on-chip (asynchronous, DMA queue)", h3))
    s.append(tbl([["Instruction", "Operands", "Pseudocode"],
                  ["NOC.SEND", "td_dst (rs2), td_src (rs1), s=, w=", "P(w); copy into another tile (this or another chip, from the address in td_dst); V(s) on the destination tile"],
                  ["NOC.MCAST", "td_dst (rs2), td_src (rs1), s=, w=", "P(w); copy to the same local address in every tile of xcry_mcast (this chip); V(s) on each"]],
                 [2.4, 4.6, CW - 7.0], fs=6.9))

    # ============================================================ 07 memory
    s += SEC("07", "Memory model")
    s.append(P("Software sees one 40-bit address space. Draft 0.3 adds windows for tiles and LPDDR5X of other chips (section 10). "
               "Tiles have no data cache, so there is no coherence problem; order is set by semaphores, barriers and fences.", body))
    rows = [["Region", "Addresses", "Size", "Accessed by"],
            ["Local SRAM", "0x00_0000_0000 – 0x00_0027_FFFF", "2.5 MB", "core (load/store) and all units of the tile"],
            ["Tiles of this chip", "0x01_0000_0000 + tile × 0x0100_0000", "NTILES × 16 MB window", "DMA, NOC.*, semaphores"],
            ["Tiles of other chips", "0x02_0000_0000 + chip × 0x2000_0000 + tile × 0x0100_0000", "8 chips × 32 tiles", "DMA, NOC.SEND over the chip link"],
            ["Local LPDDR5X", "0x80_0000_0000 – 0x8F_FFFF_FFFF", "64 GB", "DMA only"],
            ["LPDDR5X of other chips", "0x90_0000_0000 + chip × 0x10_0000_0000", "up to 7 × 64 GB", "DMA only, over the chip link"],
            ["Instruction memory", "not in the data space", "64 KB per tile", "loaded by KERNEL_LAUNCH (section 9)"]]
    s.append(tbl(rows, [3.0, 6.0, 3.2, 4.8], fs=6.8))
    s += [D.AddressMap(("Figure 9.", "Address space in draft 0.3: the core reaches only local SRAM; everything else goes through DMA.")), Spacer(1, 6)]
    s.append(P("<b>SRAM banks.</b> 32 banks of 80 KB, interleaved on 64 bytes. The compiler assigns banks (decision 8 of draft 0.2: "
               "about 0.97 tile utilisation with assignment and double buffering, 0.52–0.74 without).", body))
    s.append(P("7.1 Ordering rules", h3))
    s.append(P("Draft 0.2 ordered orders within one tile. Draft 0.3 adds what happens across tiles, chips and memory "
               "controllers. The model is release/acquire on semaphores, the same idea as RISC-V RVWMO with fences, but with "
               "semaphores as the only synchronisation objects:", body))
    s += N(["Orders of one queue start in issue order. Within an array, the accumulator scoreboard keeps program order between the compute and drain queues (section 2).",
            "An order reads its inputs when it starts and writes its outputs before it completes. <b>An order completes only when "
            "all its writes are performed</b>: acknowledged by the local SRAM, by the destination tile, or by the LPDDR5X "
            "controller that owns the address (posted writes are acknowledged by the controller, not by the DRAM device). "
            "Only then does it increment s.",
            "<b>Release.</b> Incrementing a semaphore (V by an order, SEM.SIGNAL, SEM.SIGNAL.R) releases every write of every "
            "order of the same tile that completed before it and every core store before it in program order.",
            "<b>Acquire.</b> Taking a semaphore (P by an order, SEM.WAIT) acquires: everything released by the matching V is "
            "visible to the order or instruction that took it, in any tile and any memory region, including LPDDR5X written by "
            "another tile.",
            "Orders of different queues are not ordered except through semaphores. Two orders with no semaphore between them may "
            "complete in any order, even if they write the same LPDDR5X channel.",
            "A synchronous instruction of the core sees the writes of every order that completed before it.",
            "FENCE.ACC waits until every order of the tile has completed; it is a release for SEM.SIGNAL.R after it.",
            "NoC writes into another tile become visible there when the target semaphore is incremented (rule 3 applied to NOC.SEND).",
            "Writes over the chip link follow the same rules; their completion includes the link acknowledgement."])
    s.append(P("<b>Example: DMA write to LPDDR seen by another tile.</b> Tile 3 writes a block to LPDDR5X with DMA.2D s=1, then "
               f"{mn('SEM.WAIT sem1')} and {mn('SEM.SIGNAL.R sem4, t0')} with t0 = 7. Tile 7 issues DMA.2D with w=4 that reads the "
               "same address. By rules 2–4 it reads the new data, whichever memory controller holds it.", body))
    s.append(P("7.2 Races in hardware", h3))
    s.append(P("A race is a program error: while an order is in flight, nobody may write what it reads or touch what it writes. "
               "The hardware does not detect races. Draft 0.3 bounds what a race can do, so that RTL and verification can test it:", body))
    s += B(["Only the bytes that both sides touch can hold a wrong value. Each 64-byte beat is written atomically, so a racing "
            "read sees, per beat, either the old or the new value; never a mix inside a beat, never another address.",
            "A race never corrupts registers, descriptors, semaphores, queues or the state of another tile, and never hangs a unit.",
            "ECC is computed on what is written, so a race does not raise ECC errors.",
            "The FPGA prototype may include an optional race checker built from the same rules as the simulator's detector; "
            "the production chip does not."])
    s.append(P("7.3 Barrier semantics (BAR)", h3))
    s += B(["The barrier is named by its mask. A tile that executes BAR with mask m waits until every tile in m has executed "
            "BAR with the same m in the same generation; then all of them continue and the generation of m advances.",
            "Barriers are reusable: a fast tile may enter generation g+1 of m while slow tiles are still leaving generation g; "
            "the generation counter keeps them apart (the simulator models this and a test checks it).",
            "Different masks are independent barriers. The barrier unit tracks at least 8 active masks per partition; the 9th "
            "waits for a free slot. Tiles in two overlapping masks must reach them in the same order in every program; otherwise "
            "the watchdog catches the deadlock.",
            "The mask must contain the executing tile and only tiles of its partition; otherwise BAR traps with ILLEGAL.",
            "BAR is a full release and acquire for all tiles in the mask (as SEM.SIGNAL.R + SEM.WAIT to every member).",
            "BAR does not cross chips. Chip-level barriers use semaphores over the chip link or the controller."])
    s.append(P("7.4 NoC and memory controllers", h3))
    rows = [["Item", "Specification"],
            ["Topology", "2D mesh, 6 × 4 for 24 tiles, 8 × 4 for 32 tiles; one router per tile; controllers, PCIe and chip links on the edges"],
            ["Routing", "dimension-order XY, deterministic, deadlock-free on the mesh"],
            ["Virtual channels", "three virtual networks: requests, responses, control (semaphores, barrier, interrupts). Responses and "
                                 "control can never be blocked by requests, which removes protocol deadlock"],
            ["Link width", "64 bytes per cycle per direction; 4-cycle hop latency (simulator: 4 per hop, no congestion)"],
            ["LPDDR5X", "1,024-bit interface = 64 × 16-bit channels, grouped into 8 controllers of 128 bits, 4 on the north and 4 on the south edge"],
            ["Address interleave", "physical LPDDR address hashed over the 8 controllers on 256-byte granules: controller = "
                                   "a[10:8] XOR a[13:11] XOR a[16:14]; streaming DMA spreads evenly"],
            ["Per-tile share", "about 50 bytes per cycle on average (simulator value); no per-tile reservation"],
            ["Ordering in the NoC", "none between packets of different orders; packets of one order may arrive in any order (rule 5)"],
            ["Quality of service", "two priorities per virtual network, selected per queue by the controller (decode over prefill)"]]
    s.append(tbl(rows, [3.0, CW - 3.0], fs=6.8))
    s.append(P("7.5 Paged KV cache and ECC", h3))
    s.append(P("KV cache in pages of 16 tokens, gathered by DMA.GATHER through a page table in local SRAM (figure 10). SRAM and LPDDR5X "
               "have SECDED ECC; an uncorrectable error raises ECC_UE (section 8).", body))
    s += [D.PagedKV(("Figure 10.", "Paged KV cache: an offset table leads DMA.GATHER to scattered pages.")), Spacer(1, 6)]
    s.append(P("7.6 Memory protection", h3))
    s.append(P("Draft 0.2 had no protection: every DMA could reach all 64 GB. By decision 2 (section 13) the chip has "
               "<b>partitions with DMA windows</b>. The controller assigns each tile to a partition "
               "(xcry_part) and loads up to 8 windows (base, limit, read/write) per tile. Every DMA, NOC and remote-semaphore "
               "order is checked at issue against the windows, using the descriptor span that the unit already computes; a "
               "miss raises PROT. Tiles in different partitions cannot signal each other's semaphores or join each other's barriers. "
               "There is no page table, so latency stays fixed.", body))

    # ============================================================ 08 exceptions
    s += SEC("08", "Exceptions, watchdog and recovery")
    s.append(P("Draft 0.2 listed precise versus imprecise exceptions as open. Draft 0.3 decides: <b>synchronous instructions trap "
               "precisely; asynchronous orders trap imprecisely, tagged with the issue PC</b>. This is what GPUs do and costs one PC "
               "register per queue entry.", body))
    rows = [["Code", "Name", "Raised by", "Kind", "Effect"],
            ["0x01", "ILLEGAL", "reserved encoding, td index out of range, STU.GDN n > 3, bad BAR mask", "precise", "standard illegal-instruction trap"],
            ["0x02", "RANGE", "descriptor span outside any region, core access outside local SRAM", "precise (core) / imprecise (unit)", "order not started"],
            ["0x03", "PROT", "span outside the tile's DMA windows, semaphore or barrier outside the partition", "imprecise", "order not started"],
            ["0x04", "ALIGN", "FP4 block with odd columns, VQUANT not on a 16-element boundary, vl not a multiple of 16", "precise / imprecise", "order not started"],
            ["0x05", "SHAPE", "MX.MM M > 256 or K > 64, LDW > 64 × 64, GATHER count × rows ≠ dst.rows", "imprecise", "order not started"],
            ["0x06", "ECC_UE", "uncorrectable error in SRAM, accumulator or LPDDR5X", "imprecise", "tile halts; controller and host told"],
            ["0x07", "SEM_OVF", "semaphore incremented above 255", "imprecise", "semaphore saturates, queue halts"],
            ["0x08", "WDOG", "any wait longer than xcry_wdog", "precise (core)", "core trap; queues keep their state"],
            ["0x09", "NOC_ERR", "destination tile halted, in reset or in another partition", "imprecise", "order completes with error, no write"],
            ["0x0A", "LINK_ERR", "chip link down or timed out", "imprecise", "as NOC_ERR"]]
    s.append(tbl(rows, [1.0, 1.7, 6.6, 2.6, CW - 11.9], fs=6.5))
    s.append(P("<b>Imprecise unit exceptions.</b> When an order fails, its queue stops: the failing order and every later order "
               "in that queue are not started. Orders already running finish. The unit writes cause, unit and queue to xcry_trap "
               "and the issue PC to xcry_epc, sets the error bit in xcry_status and raises local interrupt 16 + unit at the core. "
               "Other queues continue until the core takes the interrupt. The handler may read state, write a message for the "
               "host and execute WFI; it cannot restart a stopped queue. Floating-point flags never trap.", body))
    s.append(P("<b>Watchdog.</b> xcry_wdog sets a limit, in units of 1,024 cycles, for any wait: SEM.WAIT, BAR, FENCE.ACC, a full "
               "queue, and the head of a queue waiting on its w semaphore. Above the limit the core takes WDOG with the waiting PC "
               "in mepc. The controller runs a second level: if a tile does not report completion or a trap within the kernel "
               "time limit given at launch, the controller declares the kernel hung.", body))
    s.append(P("<b>Recovery is per kernel, not per tile.</b> A stuck or failed tile usually leaves its partners waiting on its "
               "semaphores, so the controller handles the whole kernel: it halts every tile in the kernel's mask (TILE_HALT), "
               "drains or drops their queues, clears semaphores, barrier state and accumulators, resets the tiles (TILE_RESET), "
               "writes an error record and raises MSI-X. NoC packets in flight to a tile in reset are dropped and counted. Other "
               "partitions keep running. A single-tile reset is also available through BAR0 for bring-up and tests.", body))

    # ============================================================ 09 host
    s += SEC("09", "Host interface, chip control and boot")
    s.append(P("The host does not drive tiles one instruction at a time. It fills a ring buffer of 64-byte commands in its own "
               "memory and rings a doorbell in the PCIe BAR0 window. By decision 3, the chip controller "
               "(a CVA6 RV64 core with its own SRAM) reads the commands; all tiles stay identical.", body))
    s += [D.HostRing(("Figure 11.", "Host command queue: one doorbell write starts the fetch of a whole run of commands.")), Spacer(1, 4)]
    rows = [["Command", "Fields", "Effect"],
            ["KERNEL_LAUNCH", "program address, tile mask, argument address, completion semaphore, time limit",
             "loads the program into the instruction memory of the tiles in the mask (multicast), sets registers from the arguments, starts the cores"],
            ["DMA_H2D / DMA_D2H", "host address, chip address, length", "transfer between host memory and LPDDR5X"],
            ["WAIT_EVENT", "event, value", "the next command waits for the event"],
            ["SIGNAL_EVENT", "event", "marks the event when every earlier command is done"],
            ["QUERY", "reply address", "writes tile status, counters and ECC to host memory"],
            ["PARTITION", "partition id, tile mask, DMA windows, queue ids", "0.3: configures a partition; only from the privileged queue 0"]]
    s.append(tbl(rows, [2.8, 5.6, CW - 8.4], fs=6.8))
    s.append(P("9.1 BAR0 register map (new in 0.3)", h3))
    rows = [["Offset", "Register", "Access", "Content"],
            ["0x0000", "ID", "R", "vendor, family K1, revision, ISA version 0.3"],
            ["0x0008", "CAPS", "R", "NTILES, arrays per tile, STU width W, chip id, chip-link ports, LPDDR size"],
            ["0x0010", "CHIP_STATUS", "R", "boot state (RESET, ROM, FW, MEM_INIT, READY, ERROR), last error"],
            ["0x0018", "CHIP_CTRL", "RW", "soft reset of the chip, controller halt, debug enable"],
            ["0x0020", "TILE_RESET", "W1S", "bit per tile: hold in reset; write 0 to release"],
            ["0x0028", "TILE_HALT", "W1S", "bit per tile: halt core and stop starting new orders"],
            ["0x0030", "TILE_STATUS", "R", "2 bits per tile: idle, running, trapped, halted"],
            ["0x0100–0x01FF", "DOORBELL[16]", "W", "16 bytes per queue: new tail index"],
            ["0x0200–0x03FF", "QUEUE_CFG[16]", "RW", "ring base, size, head write-back address, partition, priority"],
            ["0x0400–0x04FF", "MSIX_MAP", "RW", "event class → MSI-X vector"],
            ["0x0800", "IRQ_STATUS / IRQ_MASK", "RW1C / RW", "kernel done, error, ECC, watchdog, link"],
            ["0x1000", "WDOG_CFG", "RW", "default tile watchdog, controller kernel time limit"],
            ["0x1100–0x17FF", "PARTITION[8]", "R", "current partitions (written by the controller)"],
            ["0x2000–0x20FF", "LINK[3]", "R", "chip-link state, errors, lanes"],
            ["0x3000–0x3FFF", "PERF", "R", "snapshot of per-tile counters"],
            ["0x4000–0x40FF", "DMI", "RW", "RISC-V Debug Module Interface bridge"],
            ["0x8000–0xFFFF", "MAILBOX", "RW", "messages between driver and controller firmware"]]
    s.append(tbl(rows, [2.6, 3.4, 1.6, CW - 7.6], fs=6.7))
    s.append(P("BAR2 is a 256 MB window into LPDDR5X with a movable base, for debugging and small transfers; bulk data moves by DMA commands.", small))
    s.append(P("9.2 Reset, boot and initialisation (new in 0.3)", h3))
    s += N(["<b>RESET.</b> Power-on or PERST#. Tiles are held in reset; the controller starts from on-chip ROM.",
            "<b>ROM.</b> The ROM brings up clocks, reads the firmware image from SPI flash and checks its signature (optional secure boot).",
            "<b>FW.</b> The firmware trains the LPDDR5X PHY and brings up the PCIe link. PCIe configuration space must answer "
            "within the limit of the PCIe specification, so link training runs from ROM in parallel with LPDDR training.",
            "<b>MEM_INIT.</b> Every SRAM, accumulator and instruction memory is written with zeros by DMA so that ECC is valid "
            "(2.5 MB per tile at 64 bytes per cycle, about 45 µs, all tiles in parallel). Chip links train.",
            "<b>READY.</b> CHIP_STATUS reports READY; the driver configures queues and partitions. Tiles leave reset only for KERNEL_LAUNCH."])
    s.append(P("<b>Tile reset state.</b> pc = start of instruction memory; x, f, v, td = 0; vl = 64; semaphores 0; queues empty; "
               "accumulators 0; epilogue = none; xcry_fcsr = RNE, saturate, FTZ off; xcry_wdog = value from WDOG_CFG.", body))
    s.append(P("9.3 Instruction memory (decided in 0.3)", h3))
    s.append(P("Draft 0.2 mentioned an instruction cache in one place and loading into it in another. Draft 0.3 decides: every tile "
               "has a <b>64 KB instruction SRAM</b>, not a cache. KERNEL_LAUNCH loads it by multicast before the core starts. There "
               "are no instruction misses, so timing stays predictable; a kernel larger than 64 KB uses overlays loaded by DMA into "
               "the inactive half. Cost: 1.5 MB of SRAM per chip, about 2.4 mm² at 22 nm (estimate with the model's 1.6 mm² per MB).", body))
    s.append(P("9.4 Debug and performance counters", h3))
    s += B(["<b>Debug.</b> RISC-V Debug Specification 1.0: one Debug Module per chip, reached from the host through the DMI bridge in "
            "BAR0 and from JTAG. Halt, resume, single-step, abstract register access, and system-bus access to SRAM and LPDDR5X.",
            "<b>Counters.</b> Eight per tile (xcry_cyc, xcry_mxbusy, xcry_dmabytes, xcry_hpm3–7), readable by the core and snapshotted to BAR0 PERF.",
            "<b>Order trace.</b> Optional 1 KB ring per tile that logs (start cycle, end cycle, unit, opcode, issue PC) for each order, "
            "the same record as the simulator trace, so traces from FPGA and silicon can be compared with xcrysim line by line."])

    # ============================================================ 10 multi-chip
    s += SEC("10", "Multi-chip: Duo and Quad")
    s.append(P("The product plan (P-005) and the interconnect study use chip-to-chip links: three x8 ports at 32 Gb/s per chip. "
               "Draft 0.2 had no way to address another chip. Draft 0.3 adds it without new instructions:", body))
    s += B(["<b>Addressing.</b> Tiles of chip c at 0x02_0000_0000 + c × 0x2000_0000 + tile × 16 MB; LPDDR5X of chip c at "
            "0x90_0000_0000 + c × 64 GB (section 7). Up to 8 chips. xcry_tileid reports the chip id.",
            "<b>Data.</b> DMA.2D, DMA.GATHER, DMA.SCATTER and NOC.SEND accept remote addresses. The DMA engine routes them to the "
            "chip-link port on the shortest path; the receiving chip enters them into its NoC.",
            "<b>Semaphores.</b> NOC.SEND with s signals the semaphore on the remote tile; SEM.SIGNAL.R uses x[rs1][8] = 1 and "
            "x[rs1][7:5] = chip. Release and acquire work exactly as on one chip; completion includes the link acknowledgement.",
            "<b>Not provided:</b> NOC.MCAST across chips, BAR across chips, remote load/store by the core.",
            "<b>Protection.</b> Remote windows are part of the tile's DMA windows; a partition may span chips only if the controllers agree."])
    s.append(P("<b>Still open, need outside input:</b>", body))
    s += B(["<b>SerDes IP for Samsung 14 nm.</b> The 32 Gb/s SerDes was checked only for 22FDX. A quote from the design service partner (DSP) is needed.",
            "<b>SerDes area next to LPDDR5X (Q-022).</b> Both want the same die edge; the area and beachfront need a floorplan and synthesis with real libraries."])
    imb = load_csv(os.path.join(REPO, "..", "step7", "results", "expert_imbalance.csv"))
    def eff(C, tok, sig, kind, key):
        for r in imb:
            if int(r["chips"]) == C and int(r["tokens_per_step"]) == tok and float(r["sigma"]) == sig and r["placement"] == kind:
                return float(r[key])
    s.append(P("<b>Expert imbalance between chips (Q-023), now modelled.</b> The model assumed a factor 0.9 for a Duo. "
               "step7/expert_imbalance.py samples the router of Qwen3-Next (512 experts, top-10, 48 layers) with popularity "
               "spread σ and measures, per layer, mean over max of the weight bytes and the tokens each chip gets. Results:", body))
    rows = [["Card", "Tokens per step", "Weight-bytes efficiency (σ 0.5)", "Token efficiency (σ 0.5, balanced)", "Token efficiency (σ 1.0, balanced)"]]
    for C in (2, 4):
        for tok in (4, 128, 512):
            rows.append(["Duo" if C == 2 else "Quad", str(tok), f"{eff(C, tok, 0.5, 'balanced', 'eff_weight_bytes'):.2f}",
                         f"{eff(C, tok, 0.5, 'balanced', 'eff_tokens'):.2f}", f"{eff(C, tok, 1.0, 'balanced', 'eff_tokens'):.2f}"])
    s.append(tbl(rows, [1.6, 2.6, 4.2, 4.2, 4.4], ["l", "r", "r", "r", "r"], fs=6.9))
    s.append(P("At the operating point of the agent model (about 120 agents × 4 tokens ≈ 500 tokens per step) a Duo keeps 0.98–1.00 "
               "of its weight bandwidth and 0.97–0.99 of its compute, so 0.9 is conservative for the Duo. A Quad with "
               "profile-balanced expert placement keeps 0.94–0.97; with naive placement and a skewed router it falls to 0.89. "
               "A single agent (4 tokens) sees 0.9 on a Duo and 0.77 on a Quad: latency of one agent, not throughput, suffers. "
               "The factor in the model stays 0.9 and now covers the link as well.", body))

    # ============================================================ 11 examples
    s += SEC("11", "Examples")
    s.append(P("All programs are real Xcry assembly in isa/examples, run in xcrysim and compared with NumPy. The draft 0.2 programs "
               "run on the draft 0.2 timing; the draft 0.3 programs on the new one.", body))
    s.append(P("11.1 Matrix multiply with two accumulators (matmul_v03.s)", h3))
    s.append(P("The k-loop is the one of draft 0.2: two weight buffers, four semaphores. The change is in the outer loop: "
               "column blocks alternate acc0 and acc1, so MX0.ST of block n drains while block n+1 already computes.", body))
    s.append(code("""nloop:
    MX0.ZERO acc0                 # waits only for the previous store from acc0
    ... k-loop: DMA.2D / MX0.LDW / MX0.SWAP / MX0.MM acc0, td0  (as in draft 0.2)
    MX0.ST td4, acc0              # drain port; the array goes on
    MX0.ZERO acc1
    ... k-loop with acc1
    MX0.ST td7, acc1
    blt s2, t6, nloop"""))
    s += [KeepTogether([F["tl02"], Spacer(1, 2), F["tl03"]]), Spacer(1, 6)]
    rows = [["Shape M×K · K×N", "Draft 0.2", "Pipelined array only (0.2 program)", "Draft 0.3 program"]]
    for shp, c02, u02, cpo, upo, c03, u03 in R["mm_sweep"]:
        rows.append([shp, f"{n0(c02)} · {pct(u02)}", f"{n0(cpo)} · {pct(upo)}", f"{n0(c03)} · {pct(u03)}"])
    s.append(tbl(rows, [4.2, 3.6, 4.8, 4.4], ["l", "r", "r", "r"], fs=7.0))
    s.append(P("Cycles and array utilisation in xcrysim. The remaining loss at 256×256 is the start (first weights after ~200 "
               "cycles) and the last store; on larger shapes the array is fed 91–97 % of the time. Previous measurement in the "
               "review: 3,856 → 2,850 cycles with a simpler model; this draft measures 2,718.", small))
    s.append(P("11.2 Decode attention with fused softmax (attn_decode_v03.s)", h3))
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
    s.append(P(f"The result is bit-identical to the reference that follows the same procedure; against exact float64 attention "
               f"the difference is {at03['err_exact'] * 100:.1f} %, from rounding P to FP8, as in draft 0.2. One agent still gives "
               f"only 8 rows, so the array is busy {pct(at03['mx_util'])} of the time; the time per step fell from "
               f"{n0(at02['cycles'])} to {n0(at03['cycles'])} cycles because the 8 × 64 softmax no longer runs 16 lanes at a time on the VPU.", body))
    s.append(P("11.3 Gated DeltaNet (gdn_v03.s)", h3))
    s.append(code("""    STU.GDN td0, td5, s=1    # td0..td4 = S, K, V, Q, O; td5 = (alpha, beta) per token
    SEM.WAIT sem1            # the core is free while the STU works"""))
    s.append(P(f"16 tokens: {n0(gd[(16, 128)][0])} → {n0(gd[(16, 128)][1])} cycles at W = 128, same output error "
               "(1.2·10<super>−7</super>) and state error after FP16 (2.5·10<super>−4</super>) as draft 0.2. Table in 6.5.", body))
    s.append(P("11.4 MoE on three tiles and the bug from draft 0.1", h3))
    s.append(P(f"Example 9.4 is unchanged ({n0(R['moe']['cycles'])} cycles). The draft 0.1 bug (one buffer, no free semaphore) is "
               "still caught: the simulator stops at cycle 94 and names both orders. New in 0.3: the race detector checks exact "
               "row segments of strided blocks, so two stores into neighbouring column blocks of one matrix are no longer "
               "reported as a race (the compiler in section 14 needs this).", body))

    # ============================================================ 12 model
    s += SEC("12", "Performance model aligned with the ISA")
    s.append(P("The review found that the agent model and the ISA described different chips. Draft 0.3 fixes three things in "
               "step2/ and re-runs the model:", body))
    s += N(["<b>STU throughput.</b> revd_22nm.py set the recurrent unit to TF/8 = 44 TFLOPS per chip. The ISA STU is far smaller. "
            "The model now takes 8·W/3 FLOP per cycle per tile from STU.GDN (W = MAC lanes), as measured in the simulator.",
            "<b>FP4 at the FP8 rate.</b> revc_sensitivity.py gave K1 a 2× FP4 GEMM; the ISA says FP4 runs at the FP8 rate. "
            "k1_fp4x2 is now False (the GPU keeps 2×, Blackwell has it).",
            "<b>D-48 took the GPU path of the model.</b> The model applies K1 efficiencies only to variants whose name starts "
            "with K1; revd_22nm named them REVD_… The variants are now K1_REVD_…",
            "<b>State in SRAM.</b> Draft 0.2 said the recurrent state stays in SRAM between tokens. For Qwen3-Next it is 37.7 MB "
            "per agent in FP16, against 60 MB of SRAM per chip, so the state streams from LPDDR5X; the model already counted "
            "one read and one write per step. Draft 0.3 says so: DMA stages state into SRAM and STU.GDN streams it from there.",
            "<b>Recurrent prefill (0.3.1).</b> The model charged the chunked prefill 3× the decode work at 0.3 of the array "
            "peak, a factor of 10 on the recurrent FLOPs. The simulated operator (appendix A) measures "
            f"{pfp['model_factor']:.1f} on K1; the model now uses that for K1 (k1_rec_pf) and keeps 10 for the GPU."])
    rows = [["Configuration (D-48 Duo, 2 chips, 256 GB)", "STU TF/chip", "8k context", "64k context", "Tools, 512 new tokens"]]
    order = ["model as in repo (vec = TF/8, FP4 2x)", "model, FP4 1x (vec = TF/8)", "ISA v0.2 STU 64", "ISA v0.2 STU 128",
             "ISA v0.2 STU 256", "ISA v0.3 STU.GDN W=64", "ISA v0.3 STU.GDN W=128", "ISA v0.3 STU.GDN W=256"]
    names = {"model as in repo (vec = TF/8, FP4 2x)": "Model before 0.3 (recurrence at TF/8, FP4 2×)",
             "model, FP4 1x (vec = TF/8)": "… with FP4 at the FP8 rate",
             "ISA v0.2 STU 64": "ISA 0.2 STU, 64 lanes (as drafted)", "ISA v0.2 STU 128": "ISA 0.2 STU, 128 lanes",
             "ISA v0.2 STU 256": "ISA 0.2 STU, 256 lanes", "ISA v0.3 STU.GDN W=64": "ISA 0.3 STU.GDN, W = 64",
             "ISA v0.3 STU.GDN W=128": "ISA 0.3 STU.GDN, W = 128 (decided)", "ISA v0.3 STU.GDN W=256": "ISA 0.3 STU.GDN, W = 256"}
    for k in order:
        a = ag[k]
        rows.append([names[k], f"{a['vec_tflops']:.1f}", str(a["8k"]), str(a["64k"]), str(a["alati 512"])])
    rows.append(["ISA 0.3.1, W = 128, measured recurrent prefill", f"{ag['ISA v0.3 STU.GDN W=128']['vec_tflops']:.1f}",
                 str(a031["8k"]), str(a031["64k"]), str(a031["alati 512"])])
    s.append(tbl(rows, [6.6, 2.2, 2.4, 2.4, 3.4], ["l", "r", "r", "r", "r"], fs=6.9, hl=(9,)))
    s.append(P("Largest number of agents with the 95th percentile of a full turn under 10 s (swarm_sim, baseline v3 software: FP8 KV, "
               "shared prefix, MTP 3 drafts, fused prefill). All rows use the K1 path of the model and FP4 at the FP8 rate except "
               "the first. The repository's earlier result file shows 136 / 56 / 448 for the D-48 Duo because of the naming "
               "problem in item 3.", small))
    s.append(P("<b>What the numbers say.</b> The earlier 216 agents at 8k assumed a recurrent unit 18 times stronger than the one in "
               "the ISA, and FP4 at twice the FP8 rate. With the ISA as it is, the recurrence of Gated DeltaNet is the bottleneck "
               f"for tool-heavy agents: with W = 128 and the measured prefill the Duo serves {a031['8k']} / {a031['64k']} / {a031['alati 512']} agents. "
               "Array utilisation (section 11) changes these counts little, because decode is bound by memory and the STU, "
               "not by the arrays; it shortens prefill, which is why the 8k count rises by eight.", body))

    # ============================================================ 13 decisions
    s += SEC("13", "Decisions on cost and scope")
    s.append(P("Draft 0.3 left three choices open, each with options, numbers and a recommendation. On 11 December 2026 "
               "Cryodyne took the recommended option in all three. The options stay here as the record of why.", body))
    s += [Decision(1, "STU width W: 64, 128 or 256 FP32 multiply-add lanes per tile",
                   "W = 128, with STU.GDN (fused, one pass over the state)"), Spacer(1, 4)]
    rows = [["Option", "Lanes per chip", "Area (estimate)", "GDN cycles per token (T = 4)", "Agents 8k / 64k / tools 512", "Comment"]]
    area_lane = 0.0045
    for W, comm in ((64, "smallest; tool-heavy agents limited by the STU"), (128, "recommended: +43 % tool agents for 7 mm² more"),
                    (256, "+30 % more tool agents, 14 mm² more; 8k and 64k barely move")):
        a = ag[f"ISA v0.3 STU.GDN W={W}"]
        rows.append([f"W = {W}", n0(W * 24), f"{W * 24 * area_lane:.0f} mm² ({W * 24 * area_lane / 384 * 100:.1f} % of 384 mm²)",
                     n0(round(gd[(4, W)][1] / 4)), f"{a['8k']} / {a['64k']} / {a['alati 512']}", comm])
    s.append(tbl(rows, [1.6, 1.9, 3.4, 2.6, 3.2, CW - 12.7], ["l", "r", "l", "r", "r", "l"], fs=6.7, hl=(2,)))
    s.append(P("Area: 15 kGE per FP32 multiply-add at about 0.2 µm² per gate on 22 nm, ×1.5 for registers, row buffers and control, "
               "≈ 0.0045 mm² per lane. This is an estimate to be replaced by synthesis. Agents from section 12. The fused STU.GDN is "
               "recommended for every width: at equal lanes it is 1.4–2.0× faster than the draft 0.2 sequence.", small))
    s += [HBars([(f"W = {W}", [ag[f'ISA v0.3 STU.GDN W={W}']['8k'], ag[f'ISA v0.3 STU.GDN W={W}']['alati 512']]) for W in (64, 128, 256)]
                + [("ISA 0.2, 64 lanes", [ag["ISA v0.2 STU 64"]["8k"], ag["ISA v0.2 STU 64"]["alati 512"]])],
                ["8k context", "tools, 512 new tokens"], ("Figure 12.", "Agents per D-48 Duo by STU width (model, section 12)."), accent=(1,)), Spacer(1, 8)]
    s += [Decision(2, "Single-tenant or multi-tenant chip: what memory protection is needed",
                   "partitions with per-tile DMA windows (option B)"), Spacer(1, 4)]
    rows = [["Option", "What it gives", "Hardware (estimate)", "Latency cost", "Fits"],
            ["A. Single tenant, no protection", "one customer or one model per card; a bug can overwrite any of the 64 GB",
             "none", "none", "workstation card with one user"],
            ["B. Partitions + DMA windows (recommended)", "up to 8 partitions per chip, each with its tiles, queues and LPDDR windows; "
             "isolation from bugs and from other tenants at partition granularity",
             "8 windows × 2 × 40-bit comparators per tile, ~3 kGE, ~0.01 mm² per tile, ~0.2 mm² per chip", "none: checked at issue from the descriptor span",
             "several agents' owners on one card; cloud slices"],
            ["C. Full IOMMU with page tables", "per-page protection and virtual memory for every tenant, like a GPU",
             "TLB of 64 entries + page walker per tile, ~0.05–0.1 mm² per tile, 1.2–2.4 mm² per chip", "a TLB miss costs a page walk "
             "in LPDDR5X (hundreds of cycles); breaks fixed timing", "public cloud with untrusted tenants"]]
    s.append(tbl(rows, [3.0, 4.8, 3.8, 2.8, CW - 14.4], fs=6.5, hl=(2,)))
    s.append(P("B costs almost nothing and keeps timing fixed; A can be had from B by configuring one partition. C can be added in a "
               "later revision if a cloud customer requires it. Host-side isolation (SR-IOV) is outside this ISA.", small))
    s += [Decision(3, "Who controls the chip: a control tile or a dedicated CVA6 controller",
                   "a dedicated CVA6 controller (option B); all tiles identical"), Spacer(1, 4)]
    rows = [["Option", "How it works", "Area (estimate)", "Effect on tiles and compiler", "Other duties it can take"],
            ["A. Control tile (draft 0.2)", "one of the 24 tile cores reads host commands besides its own work",
             "0", "the control tile is slower and less predictable; the compiler must treat it differently; ~0.3 % of one core at 6,000 launches per second",
             "none well: boot, ECC handling and link management would need firmware on a compute tile"],
            ["B. CVA6 controller (recommended)", "an RV64 CVA6 core with 64 KB SRAM reads commands, launches kernels, configures partitions",
             "~0.5 mm² with its SRAM; already in the model's 45 mm² for misc", "all tiles identical; no compute lost",
             "boot (section 9.2), RAS, watchdog second level, partitions, chip links, firmware updates, Linux if needed"],
            ["C. Small RV32 control core", "a Snitch-class core only for commands", "~0.05 mm²", "all tiles identical",
             "commands only; boot and RAS would need a second controller"]]
    s.append(tbl(rows, [2.8, 4.0, 2.8, 4.0, CW - 13.6], fs=6.5, hl=(2,)))
    s.append(P("The CVA6 is already in the dossier's plan and in the area model, and the boot, watchdog, recovery and partition "
               "specifications in sections 7–9 need a controller anyway. Only the command path moves off the tiles.", small))
    s.append(P("13.1 Items that wait for outside input", h3))
    s.append(tbl([["Item", "What is needed", "From whom", "Until then"],
                  ["22. SerDes IP for Samsung 14 nm", "a 32 Gb/s SerDes for three x8 chip-link ports; availability, PPA and licence",
                   "design service partner (DSP) quote", "22FDX values in the interconnect study"],
                  ["23. SerDes area next to LPDDR5X (Q-022)", "beachfront and area of SerDes and LPDDR5X PHY on the same die edge",
                   "floorplan and synthesis with real libraries", "estimate in the BOM model (misc 45 mm²)"]],
                 [4.0, 5.0, 3.6, CW - 12.6], fs=6.8))

    # ============================================================ 14 compiler
    s += SEC("14", "Compiler: first pass")
    s.append(P("The review rated the compiler as the largest risk after the chip itself: 24 programs, semaphores, banks, as with "
               "Tenstorrent. Draft 0.3 starts the compiler next to the specification, so every ISA change is tried by generated "
               "code, not only by hand-written examples.", body))
    s.append(P("isa/xcc is a code generator for one operator, C = act(A × W) with A in tile SRAM and W in LPDDR5X. It splits the "
               "output columns over P tiles, uses both arrays in every tile (column blocks 2p on MX0 and 2p+1 on MX1), double-"
               "buffers the weights of each array with its own four semaphores, alternates the accumulators between passes, and "
               "ends with a barrier over the tiles. It emits ordinary Xcry assembly; the simulator runs it and the result is "
               "compared with NumPy.", body))
    rows = [["Tiles", "Shape", "Cycles", "Array utilisation (both arrays)", "Result"]]
    for P_, N_, cyc, u, e in R["xcc"]:
        rows.append([str(P_), f"256×1024 · 1024×{N_}", n0(cyc), pct(u), "bit-identical" if e == 0 else f"{e:.1e}"])
    s.append(tbl(rows, [3.0, 4.2, 2.6, 4.4, CW - 14.2], ["l", "l", "r", "r", "l"], fs=7.0))
    s.append(P("Each tile gets a fixed share of LPDDR5X bandwidth (50 bytes per cycle) and the NoC has no congestion in the "
               "simulator, so the multi-tile numbers are upper bounds; the loss from 1 to 8 tiles is start-up and the barrier. "
               "Next steps: attention and GDN operators, bank assignment, a schedule search over buffer counts and block order, "
               "and lowering from MLIR (linalg) to this generator.", small))

    # ============================================================ 15 decisions log
    s += SEC("15", "Decisions and why the ISA is this way")
    s.append(P("Decisions 1–22 of draft 0.2 stand, except where a line below replaces one. New decisions:", body))
    rows = [["#", "Decision", "Why", "Rejected", "Basis"],
            ["23", "MX.MM releases the array after M cycles; stores drain through a separate accumulator port", "53 % → 75 % on example 9.1, up to 97 % on larger shapes",
             "blocking store; a third accumulator", "measured in xcrysim"],
            ["24", "Per-accumulator scoreboard between compute and drain queues", "keeps program order without semaphores the compiler must place", "software semaphores", "measured; tests"],
            ["25", "Online softmax and row rescale in the array epilogue", "decode attention 4.9× faster; VPU free", "wider VPU only", "measured in xcrysim"],
            ["26", "STU.GDN: fused, asynchronous, one pass over the state", "2× decode, 1.4–1.5× with MTP at equal lanes; core free", "draft 0.2 sequence of five instructions", "measured in xcrysim"],
            ["27", "VPU 64 lanes with compare, select, arg-max, top-16", "routers and masks; 128:1 to the arrays", "16 lanes", "estimate; router test"],
            ["28", "Per-channel and per-token scales in the epilogue", "INT8/FP8 models without a VPU pass", "scales in software", "test"],
            ["29", "NTILES parameter, masks up to 32 bits", "one ISA for 22 nm (24) and 14 nm (32)", "fixed 24", "test with 32 tiles"],
            ["30", "scale_off 24-bit signed; GATHER count = table rows × cols", "large weight tensors, explicit rule", "16-bit offset", "test"],
            ["31", "Release/acquire ordering on semaphores; completion includes the write acknowledgement", "cross-tile and LPDDR visibility is defined", "fences per region", "specification"],
            ["32", "Races bounded per 64-byte beat, never detected in silicon", "testable RTL behaviour without detector area", "hardware race detection", "specification"],
            ["33", "Precise traps for synchronous, imprecise with issue PC for asynchronous", "cheap, enough to find bugs", "fully precise units", "specification"],
            ["34", "Watchdog per tile plus kernel time limit; recovery per kernel", "a stuck tile blocks its partners anyway", "per-tile restart", "specification"],
            ["35", "64 KB instruction SRAM per tile, loaded by multicast", "no instruction misses", "instruction cache", "estimate"],
            ["36", "Chip-to-chip through the 40-bit address space", "no new instructions; same ordering rules", "message instructions", "specification"],
            ["37", "STU width W = 128; partitions with DMA windows; CVA6 controller", "decided by Cryodyne, 11 Dec 2026", "W = 64 / 256; no protection or IOMMU; control tile", "section 13"],
            ["38", "0.3.1: accumulator tiles of 64 rows and MX.MMZ", "8 results per array; the state stays in FP32 while tiles stay free", "more accumulators", "measured: prefill 112 → 66 cycles/token"],
            ["39", "0.3.1: BF16 and FP16 in the arrays at half rate", "chunked prefill error 0.4 % instead of 50 %", "FP8 only; FP32 operands", "NumPy model, simulator"],
            ["40", "0.3.1: triangular mask in the epilogue", "causal masks without a VPU pass", "VPU masking", "simulator"]]
    s.append(tbl(rows, [0.7, 5.0, 4.6, 3.2, CW - 13.5], fs=6.4))
    s.append(P("<b>What draft 0.3 still does not prove.</b> All timing is from an estimated model; no RTL exists for the drain port, the "
               "STU.GDN datapath or the barrier unit. The next proof is RTL of one tile on the FPGA prototype, with the simulator "
               "trace as the reference (section 9.4).", body))

    # ============================================================ 16 simulator
    s += SEC("16", "Simulator and verification")
    rows = [["Part", "What it models (0.3 changes in bold)"],
            ["Core", "subset of RV32IMF, one instruction per cycle"],
            ["DMA and NoC", "queue; 8 + bytes / bandwidth + 4 per hop; <b>mesh width from NTILES</b>"],
            ["MX0, MX1", "<b>compute and drain queues, array input held M cycles, results at M + 127, accumulator scoreboard, "
                         "online-softmax / NORM / ROWSCALE epilogue, column scale, MX.RSCALE</b>"],
            ["VPU", "<b>64 lanes, vl, VCMP, VSEL, VREDARGMAX, VTOPK</b>; VLD/VST at 128 bytes per cycle"],
            ["STU", "synchronous 0.2 instructions; <b>STU.GDN asynchronous, T·⌈3·dk·dv/W⌉ + 16 cycles</b>"],
            ["Semaphores, BAR, FENCE.ACC", "as in section 7; BAR with generation counter"],
            ["Race detector", "<b>exact row segments for strided blocks</b>; reports both source lines"],
            ["Deadlock detector", "prints who waits for what"],
            ["Accumulators", "<b>0.3.1: 64-row tiles acc0–acc7, MX.MMZ, triangular mask, two passes for BF16/FP16</b>"],
            ["Timing switch", "timing mx_pipelined: false gives the draft 0.2 model; every draft 0.2 number is reproduced"]]
    s.append(tbl(rows, [3.6, CW - 3.6], fs=6.9))
    s.append(P("Run: python3 isa/examples/run_examples.py (8 examples + 2 checks), python3 -m pytest -q isa/tests (47 tests), "
               "python3 isa/pdf/build_v031.py (this document, re-measuring every number). Limits: the core's base instructions are not "
               "encoded; timing is an estimate; the NoC has no congestion; exceptions, the watchdog and the chip link are specified "
               "but not yet simulated.", body))

    # ============================================================ appendix A
    s += SEC("A", "Chunked prefill of recurrent layers (simulated)")
    s.append(P("STU.GDN handles decode and short runs of tokens. For prefill of thousands of tokens the token-by-token recurrence "
               "is slow on any STU width, so draft 0.3.1 runs it on the arrays in the chunked (WY) form that Gated DeltaNet kernels "
               "use on GPUs. isa/xcc/gdn_prefill.py generates the Xcry program for one head (d<sub>k</sub> = d<sub>v</sub> = 128, chunks "
               "of C = 64 tokens), xcrysim runs it, and the result is compared with the exact token-by-token recurrence in float64.", body))
    s.append(P("A.1 The algorithm", h3))
    s.append(P("With the state S entering a chunk, G = cumsum(log α), γ = exp(G) and β the write strengths:", body))
    s += N(["A = strict lower part of (γK)(K/γ)ᵀ and L = diag(β) A. The array computes K Kᵀ; the epilogue applies the row "
            "scale βγ, the column scale 1/γ and the strict mask.",
            "(I + L)<super>−1</super> = (I − L)(I + L²)(I + L⁴)(I + L⁸)(I + L¹⁶)(I + L³²), exact because L<super>64</super> = 0: five "
            "squarings and six products, all on the array, no triangular solve on the VPU.",
            "U = (I + L)<super>−1</super> diag(β) V and W = (I + L)<super>−1</super> diag(βγ) K; both diagonals are column scales in the epilogue.",
            "E = U − W Sᵀ, O = γ ⊙ (Q Sᵀ) + (lower part of (γQ)(K/γ)ᵀ) E.",
            "S ← γ<sub>C</sub> S + (diag(γ<sub>C</sub>/γ) E)ᵀ K, accumulated in FP32 in rows 0–127 of both accumulators of MX1 for "
            "the whole sequence."])
    s.append(P("A.2 Schedule", h3))
    s.append(P("MX1 keeps the state and inverts (I + L) of chunk c + 2 in its free tiles (acc4, acc5) while MX0 computes U, W, E "
               "and O of chunk c and K Kᵀ of chunk c + 2. The core adds the 64 log-gates; the VPU makes the γ tables. Fifteen "
               "semaphores carry 'ready' and 'free' signals between the arrays; buffers that cross arrays are double-buffered. The "
               "generator merges the two order streams so that neither queue blocks the core.", body))
    rows = [["Schedule", "Tokens", "Cycles", "Cycles per token", "Factor vs. 8·d<sub>k</sub>·d<sub>v</sub> FLOP", "Output error", "State error"]]
    for (T_, b), r in sorted(R["pf"].items(), key=lambda x: (not x[0][1], x[0][0])):
        rows.append(["0.3 ISA only (two accumulators)" if b else "0.3.1 (tiles, MMZ, pipelined)", str(T_), n0(r["cycles"]),
                     f"{r['per_token']:.0f}", f"{r['model_factor']:.1f}", f"{r['err_o'] * 100:.2f} %", f"{r['err_s'] * 100:.2f} %"])
    s.append(tbl(rows, [4.4, 1.4, 1.8, 2.2, 3.0, 2.0, 2.2], ["l", "r", "r", "r", "r", "r", "r"], fs=6.8, hl=(6,)))
    s.append(P("One head on one tile, BF16 operands, FP32 accumulation, measured in xcrysim. The factor is cycles per token × "
               "16,384 FLOP per cycle (two arrays, FP8 peak) / 131,072 recurrent FLOP per token and head; the agent model assumed 10. "
               "The errors are relative to the largest value of the float64 recurrence.", small))
    rows = [["Operand precision (NumPy model of the same procedure, 256 tokens)", "Output error", "State error"],
            ["FP32", "5.8·10<super>−7</super>", "2.0·10<super>−7</super>"],
            ["BF16 (0.3.1)", "0.43 %", "0.50 %"],
            ["FP8 E4M3", "50 %", "12 %"]]
    s.append(tbl(rows, [8.0, 3.0, 3.0], ["l", "r", "r"], fs=6.9, hl=(2,)))
    s.append(P(f"<b>Result.</b> A head of 512 tokens takes {n0(pfp['cycles'])} cycles, {pfp['per_token']:.0f} per token, against "
               f"{gd[(16, 128)][0] / 16:.0f} per token token by token on the STU (W = 128, 16 tokens per instruction): "
               f"{gd[(16, 128)][0] / 16 / pfp['per_token']:.1f}× faster, and the STU stays free for decode. Both arrays are busy about half "
               "the time; the rest is the latency of the squaring chain. Two inversions interleaved on MX1 (two more tiles) "
               "should bring it near 45 cycles per token; that is the next compiler step.", body))
    s.append(P("<b>Limits.</b> Inputs are in tile SRAM; loading K, V, Q and gates from LPDDR5X (3 × 16 KB per chunk) overlaps "
               "with compute in a real kernel but is not modelled here. One head per tile; Qwen3-Next has 32 value heads per "
               "layer, so 24 tiles take two rounds.", small))

    # ============================================================ 17 changelog
    s += SEC("17", "Change log")
    s.append(P("17.1 Draft 0.3 → 0.3.1 (11 December 2026)", h3))
    rows = [["Change", "Where"],
            ["Decisions 1–3 taken: STU width 128, partitions with DMA windows, CVA6 controller; simulator default W = 128", "13, 6.5"],
            ["Accumulator tiles acc0–acc7 (64 rows) with row-aware interlock", "6.3"],
            ["MX.MMZ: multiply and overwrite (op 7)", "6.3"],
            ["Triangular mask in the MX epilogue (MX.CFG bits 17:16)", "6.3"],
            ["BF16 and FP16 operands in the arrays at half the FP8 rate", "3"],
            ["Chunked Gated DeltaNet prefill generated, simulated and checked (item 18)", "A, 14"],
            ["Model: measured recurrent prefill factor for K1", "12"],
            ["Tests: 7 new (47 in total)", "16"]]
    s.append(tbl(rows, [CW - 3.0, 3.0], fs=6.6))
    s.append(P("17.2 Draft 0.2 → 0.3 (10 December 2026)", h3))
    rows = [["Item", "Change", "Where"]]
    for it, ch, wh in CHANGES:
        rows.append([it, ch, wh])
    s.append(tbl(rows, [1.0, CW - 4.0, 3.0], fs=6.6))
    s.append(P("Items 1–25 refer to the review list of 10 December 2026. Draft 0.3 is in github.com/urosn/cryodyne-arch since "
               "pull request 1; draft 0.3.1 comes with pull request 2.", small))
    doc.build(s)
    return R


CHANGES = [
    ("1", "STU.GDN (fused, one pass, asynchronous); width W = 128 (decision 1)", "6.5, 13"),
    ("2", "Pipelined MX.MM, separate drain queue and port, accumulator scoreboard, two-accumulator example", "2, 6.3, 11.1"),
    ("3", "VPU 64 lanes, VCMPLT/VCMPEQ/VSEL/VREDARGMAX/VTOPK/VSETVL; softmax in the MX epilogue, MX.RSCALE", "6.3, 6.4, 11.2"),
    ("4", "Model: STU from the simulator, FP4 at the FP8 rate, K1 path for D-48, state streams from LPDDR5X", "12"),
    ("5", "Ordering across tiles, chips and memory controllers (release/acquire)", "7.1"),
    ("6", "Bounded race behaviour in hardware", "7.2"),
    ("7", "Exception list; precise vs. imprecise; queue stop and recovery", "8"),
    ("8", "Watchdog per tile and per kernel; reset of tiles", "8"),
    ("9", "Memory protection: partitions with DMA windows (decision 2)", "7.6, 13"),
    ("10", "NoC topology, routing, virtual networks; memory controllers and address hashing", "7.4"),
    ("11", "BAR semantics: generations, reuse, several masks, partitions", "7.3"),
    ("12", "BAR0 register map", "9.1"),
    ("13", "Reset, boot and initialisation; tile reset state", "9.2"),
    ("14", "Control: CVA6 controller (decision 3)", "9, 13"),
    ("15", "64 KB instruction SRAM per tile", "9.3"),
    ("16", "Debug module, counters, order trace", "4, 9.4"),
    ("17", "NaN, infinity, subnormals, flags; per-channel and per-token scales", "3"),
    ("18", "Chunked prefill of recurrent layers: specified in 0.3, simulated and measured in 0.3.1", "Appendix A"),
    ("19", "NTILES parameter (24 or 32), masks up to 32 bits, mesh 6 × 4 or 8 × 4", "1, 4, 7.4"),
    ("20", "scale_off 24-bit signed with dense scale tables; GATHER count n = rows × cols", "4"),
    ("21", "Chip-to-chip addressing and semaphores", "7, 10"),
    ("22", "SerDes IP for Samsung 14 nm: open, needs a DSP quote", "10, 13.1"),
    ("23", "SerDes area next to LPDDR5X: open, needs floorplan and synthesis", "10, 13.1"),
    ("24", "Expert imbalance modelled; 0.9 confirmed as conservative for Duo", "10"),
    ("25", "Compiler started: isa/xcc GEMM generator, both arrays, up to 24 tiles", "14"),
    ("—", "Simulator: exact race detection for strided blocks; wake-up on resource release (bug fix)", "16"),
]


def load_csv(path):
    import csv
    with open(path) as f:
        return list(csv.DictReader(f))


def appendix(story):
    pass


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.1.pdf")
    build(out)
    print("written", out)
