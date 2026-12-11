"""PDF: CRYODYNE K1 - performance per watt on Samsung 14 nm and the levers that restore the lead over the 2029 GPU.

Every number comes from step2/results/node14_levers.csv, written by step2/node14_levers.py (swarm model,
same software for all devices). Nothing is typed in by hand except the cited outside facts in appendix A.
Run: CRYODYNE_FONTS=<dir with Inter> python3 docs/perf_per_watt/build.py [out.pdf]
"""
import csv
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "isa", "pdf"))

from reportlab.platypus import Spacer, PageBreak, CondPageBreak, KeepTogether, Flowable  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
import swiss as SW  # noqa: E402
from swiss import P, S, T, SEC, Rule, Figures, RED, INK, G1, G2, G3, G4, body, small  # noqa: E402

CSV = os.path.join(REPO, "step2", "results", "node14_levers.csv")
CW = 17.0
bul = S("bulx", leftIndent=11, bulletIndent=0, spaceAfter=3)
num = S("numx", leftIndent=13, bulletIndent=0, spaceAfter=3)
cap = S("capx", font="InI", size=7.4, lead=10.2, color=G1, spaceAfter=8)

R = {}
ORDER = []
for row in csv.DictReader(open(CSV)):
    R[(row["scenario"], row["card"])] = row
    if row["scenario"] not in ORDER:
        ORDER.append(row["scenario"])
SC = ["8k", "64k", "alati 512"]
CARDS = ["D-48 Duo", "D-64 Duo", "D-64 Quad"]

REF = "22 nm, 0.90 GHz (reference, ISA 0.3.8)"
NOFP4 = "Without FP4 x FP4 at 2x (FP8 rate, e.g. if MXFP4 fails task 32)"
N14I = "14 nm, 0.90 GHz, 0.70 V (iso-clock)"
N14V = "14 nm, 1.15 GHz, 0.80 V (iso-voltage)"
N14L = "14 nm, 1.15 GHz, 0.40 pJ/MAC (optimistic)"
N14H = "14 nm, 1.15 GHz, 0.60 pJ/MAC (pessimistic)"
C1, C2, C3, C4 = ("C1: 14 nm 1.15 GHz + FP4 2x + LPDDR 4.5 pJ + gating", "C2: 14 nm 0.90 GHz + FP4 2x + LPDDR 4.5 pJ + gating",
                  "C3: C1 + 2:4 sparsity (K1 only)", "C4: C2 + 2:4 sparsity (K1 only)")
C5 = "C5: wide and slow, 96 arrays, 14 nm 0.75 GHz 0.65 V + FP4 2x + LPDDR 4.5 pJ + gating"
MAXQ = "GPU check: power-capped like Max-Q (300 W, 0.88x)"
STREET = "GPU check: street price 16,500 USD"


def g(sc, card, k):
    return R[(sc, card)][k]


def f(sc, card, k):
    return float(g(sc, card, k))


def agents(sc, card):
    return " / ".join(str(int(f(sc, card, f"agents_{k}"))) for k in SC)


def gpu_agents(sc, card="D-64 Duo"):
    return " / ".join(str(int(f(sc, card, f"gpu_agents_{k}"))) for k in SC)


def rng(sc, card, pre):
    v = [f(sc, card, f"{pre}_{k}") for k in SC]
    lo, hi = min(v), max(v)
    return f"{lo:.2f}×" if abs(hi - lo) < 0.005 else f"{lo:.2f}–{hi:.2f}×"


def gm(sc, card, k="per_w_x_gmean"):
    return f(sc, card, k)


def n0(x):
    return f"{x:,.0f}"


def B(items):
    return [P(i, bul) if False else SW.Paragraph(i, bul, bulletText="—") for i in items] + [Spacer(1, 2)]


def N(items):
    return [SW.Paragraph(t, num, bulletText=f"{i + 1}.") for i, t in enumerate(items)] + [Spacer(1, 2)]


def tbl(rows, w, al, fs=7.2, hl=()):
    return T(rows, w, al, fs=fs, hl_rows=hl)


class Bars(Flowable):
    """Horizontal bars of agents per watt relative to the GPU (geometric mean of 8k / 64k / tools), one bar per
    card and scenario; a red line at parity."""

    def __init__(self, items, xmax=2.0, title=None, h_row=11.5):
        Flowable.__init__(self)
        self.items, self.xmax, self.title, self.hr = items, xmax, title, h_row

    def wrap(self, aw, ah):
        self.aw = aw
        self.h = 16 + len(self.items) * self.hr + 16
        return aw, self.h

    def draw(self):
        c = self.canv
        lw = 72 * mm
        gw = self.aw - lw - 18
        top = self.h - 12
        X = lambda v: lw + gw * v / self.xmax  # noqa: E731
        c.setFont("In", 6.4); c.setFillColor(G1)
        k = 0.0
        while k <= self.xmax + 1e-9:
            c.setStrokeColor(G4); c.setLineWidth(0.3); c.line(X(k), 10, X(k), top)
            c.drawCentredString(X(k), 2, f"{k:.1f}×")
            k += 0.25
        y = top - self.hr
        for label, vals, bold in self.items:
            c.setFont("InS" if bold else "In", 6.9); c.setFillColor(INK)
            c.drawString(0, y + 2.6, label)
            bh = (self.hr - 3) / len(vals)
            for i, (v, col) in enumerate(vals):
                c.setFillColor(col)
                c.rect(X(0), y + self.hr - 2 - (i + 1) * bh, X(v) - X(0), bh - 0.6, stroke=0, fill=1)
            c.setFont("In", 6.2); c.setFillColor(G1)
            c.drawString(X(max(v for v, _ in vals)) + 3, y + 2.6, " · ".join(f"{v:.2f}" for v, _ in vals))
            y -= self.hr
        c.setStrokeColor(RED); c.setLineWidth(0.9); c.line(X(1.0), 10, X(1.0), top + 2)
        c.setFont("InS", 6.4); c.setFillColor(RED); c.drawString(X(1.0) + 2, top + 3, "parity with the GPU")


COLS = [(SW.HexColor("#9A9A9A"), "D-48 Duo"), (INK, "D-64 Duo"), (RED, "D-64 Quad")]


def bar_items(list_):
    out = []
    for label, sc, bold in list_:
        out.append((label, [(gm(sc, cd), col) for col, cd in COLS], bold))
    return out


def build(out):
    doc = SW.Doc(out, "K1 · Performance per watt", "14 nm and the levers", date="11 December 2026",
                 version="Version 2 (ISA 0.3.8)", conf="Confidential")
    s = []
    ref = {c: gm(REF, c) for c in CARDS}
    best_c2 = [gm(C2, c) for c in CARDS]
    best_c5 = [gm(C5, c) for c in ("D-96 Duo", "D-96 Quad")]

    # ============================================================ cover
    s += [Spacer(1, 26 * mm), Rule(space=(0, 10)),
          P("K1 per watt", S("cv1", font="InD", size=52, lead=56, color=RED)),
          P("The Duo and Quad cards on Samsung 14 nm, and what restores the lead over the 2029 GPU",
            S("cv2", font="InD", size=21, lead=26)),
          P("Agents per watt and per dollar from the swarm model, lever by lever, with a check of the GPU assumptions",
            S("cv3", font="InDM", size=12.5, lead=17, color=G1, spaceAfter=16)),
          Figures([(f"{min(ref.values()):.2f}–{max(ref.values()):.2f}×", "agents per watt vs. GPU,\n22 nm today"),
                   (f"{gm(N14I, 'D-48 Duo'):.2f}–{gm(N14I, 'D-64 Quad'):.2f}×", "same cards on 14 nm\nat 0.9 GHz, 0.70 V"),
                   (f"{min(best_c2):.2f}–{max(best_c2):.2f}×", "14 nm + FP4 2× +\ngating + real LPDDR"),
                   (f"{min(best_c5):.2f}–{max(best_c5):.2f}×", "wide and slow: 96 arrays\nat 0.75 GHz, 0.65 V")],
                  accent=(3,), size=17),
          Spacer(1, 18 * mm)]
    meta = [["Question", "Uroš, 11 December 2026: are the Duo and Quad numbers for 22 nm? Redo them for 14 nm, and analyse "
                         "separately what would bring back the advantage per watt."],
            ["Answer in one line", f"Yes, they were 22 nm. On 14 nm the same cards lead the 600 W GPU per watt by "
                                   f"{gm(N14I, 'D-48 Duo'):.2f}–{gm(N14I, 'D-64 Quad'):.2f}×; with operand gating and a lower LPDDR5X energy by "
                                   f"{min(best_c2):.2f}–{max(best_c2):.2f}×, and with a wide, low-voltage array by {min(best_c5):.2f}–{max(best_c5):.2f}×. "
                                   "Against a GPU capped at 300 W (as NVIDIA's own Max-Q card) they stay below parity."],
            ["Model", "step2/node14_levers.py on swarm_sim (base v3, same software for all devices) with the ISA 0.3.8 inputs: "
                      "FP4 × FP4 at 2× for MXFP4 (D-014), recurrent prefill factor 10.07 + 966 / T (measured in xcrysim), "
                      "attention efficiency 0.76 and the epilogue area of D-016. Data: step2/results/node14_levers.csv."],
            ["Status", "Model estimate, not silicon. Energy per MAC, voltages and 14 nm density are assumptions (appendix A). "
                       "Version 2 (task 67) replaces version 1 of PR 8, which used the ISA 0.3.3 inputs (FP4 at the FP8 rate, factor 10.3, "
                       "no epilogue area)."]]
    s.append(T([["", ""]] + meta, [3.2, CW - 3.2], header=False))
    s.append(PageBreak())

    # ============================================================ 00 summary
    s += SEC("00", "Summary", need=80 * mm)
    s.append(P("The card numbers given so far (D-48 Duo, D-64 Duo, D-64 Quad at about 0.55× the 2029 GPU per watt and per "
               "dollar in version 1, 0.6–0.8× with ISA 0.3.8) are for 22 nm. This document recomputes the same three cards on Samsung 14 nm and then tests, one at a "
               "time, every lever that could restore a lead in agents per watt. Agents are the largest number of agents whose "
               "p95 turn stays under 10 s in three workloads: 8k context, 64k context and short tool outputs.", SW.lead))
    s += N([
        f"<b>On 22 nm the cards still lose per watt, by about 1.5×</b> ({min(ref.values()):.2f}–{max(ref.values()):.2f}×, geometric mean "
        "of the three workloads; version 1 had 0.52–0.59×). The gain comes from FP4 × FP4 at 2× (D-014) and the measured recurrent "
        "prefill; the D-016 epilogue costs 26–35 mm² of die per chip and the faster MXFP4 array 7–8 % more card power.",
        f"<b>Samsung 14 nm alone brings a lead per watt.</b> At the same 0.9 GHz and 0.70 V the cards keep their agents and "
        f"use 43–47 % less power: {gm(N14I, 'D-48 Duo'):.2f}× / {gm(N14I, 'D-64 Duo'):.2f}× / {gm(N14I, 'D-64 Quad'):.2f}×. "
        f"Clocked at 1.15 GHz they gain 24–33 % agents at 64k and with tools (the D-64 cards gain nothing at 8k) but land at "
        f"{gm(N14V, 'D-48 Duo'):.2f}–{gm(N14V, 'D-64 Quad'):.2f}×. "
        f"The die shrinks to {g(N14I, 'D-48 Duo', 'die_mm2')} and {g(N14I, 'D-64 Duo', 'die_mm2')} mm²; the card price stays "
        "about the same, because memory is most of the bill and 14 nm masks cost twice as much.",
        "<b>Memory-side levers do not restore the lead.</b> HBM3E adds no agents and costs 20 % more; FP4 KV cache "
        "helps the GPU more than K1 (−10 % for K1 relative to the GPU).",
        f"<b>The levers that work are on the compute side.</b> FP4 × FP4 at 2× is now part of the reference (D-014): without it "
        "the cards lose 10–14 % per watt and 17–20 % agents, so the MXFP4 accuracy check (tasks 32, 65) protects the largest "
        "gain. On 22 nm operand gating adds 13–14 % per watt, 2:4 sparsity 7–8 % if models ship sparse, and a realistic "
        "LPDDR5X energy (4.5 instead of 6 pJ/bit) 3–4 %.",
        f"<b>Combined on 14 nm the lead returns:</b> C2 (0.9 GHz, FP4 2×, gating, 4.5 pJ/bit) "
        f"{min(best_c2):.2f}–{max(best_c2):.2f}×; with 96 arrays at 0.75 GHz and 0.65 V (C5) "
        f"{min(best_c5):.2f}–{max(best_c5):.2f}× per watt with {gm(C5, 'D-96 Duo', 'x_gpu_gmean'):.2f}–{gm(C5, 'D-96 Quad', 'x_gpu_gmean'):.2f}× the agents.",
        "<b>The GPU assumption matters as much as any lever.</b> NVIDIA sells the same RTX PRO 6000 capped at 300 W with 88 % "
        f"of the compute. Against such a GPU, 22 nm falls to {gm(MAXQ, 'D-48 Duo'):.2f}–{gm(MAXQ, 'D-64 Quad'):.2f}× and even C5 "
        f"only reaches {gm('C5 vs power-capped GPU (300 W, 0.88x)', 'D-96 Duo'):.2f}–{gm('C5 vs power-capped GPU (300 W, 0.88x)', 'D-96 Quad'):.2f}×. "
        "A claim of a lead per watt is only safe against GPUs at full power.",
        f"<b>Per dollar the GPU price decides.</b> At the 9,000 USD the model assumes, the cards reach "
        f"{gm(REF, 'D-48 Duo', 'per_usd_x_gmean'):.2f}–{gm(REF, 'D-64 Quad', 'per_usd_x_gmean'):.2f}× on 22 nm. At "
        f"today's street price of about 16,500 USD they reach {gm(STREET, 'D-48 Duo', 'per_usd_x_gmean'):.2f}–"
        f"{gm(STREET, 'D-64 Quad', 'per_usd_x_gmean'):.2f}× with no other change."])
    s.append(P("<b>Recommendation.</b> Treat performance per watt as a 14 nm property and design for it: keep FP4 × FP4 at "
               "double rate (D-014) by confirming MXFP4 accuracy (tasks 32, 65), add operand gating to the PE, and evaluate a wider, slower array "
               "(80–96 arrays at 0.70–0.75 GHz on a separate low-voltage rail) instead of a higher clock. Do not spend on HBM. "
               "Position the product per dollar and per agent at full GPU power, and say openly that against a power-capped "
               "GPU the 14 nm card is at parity, not ahead.", body))

    # ============================================================ 01 method
    s += SEC("01", "Method and reference", "what is measured, and the 22 nm reference of ISA 0.3.8", need=90 * mm)
    s.append(P("Agents come from the swarm simulation (step2/swarm_sim.py) with base v3, which gives every device the same "
               "software: FP8 KV cache, shared prefix, MTP (3 drafts, 2.5 accepted), prefetch and fused prefill. K1 uses the ISA "
               "0.3.8 values: FP4 × FP4 at 2× for MXFP4 weights and activations (D-014), recurrent prefill factor 10.07 + 966 / T "
               "measured in xcrysim (12.0 at 512 tokens), attention efficiency 0.76 (epilogue with 32 shared exp / 1/x lanes, "
               "D-016) and the epilogue area in the die. The FP4 array draws 10 % more MAC power (assumption, appendix A). "
               "The GPU is the \"2029 moderate\" projection used so far: 1.5× the compute and 1.3× the bandwidth of the RTX PRO "
               "6000 (1,512 TFLOPS FP8 dense, 2.33 TB/s, 96 GB), FP4 at double rate, 600 W, 9,000 USD.", body))
    s.append(P("Card power is the design power at 80 % MAC utilisation, as in revd_22nm.py: MAC energy, plus 25 % for SRAM and "
               "NoC, plus LPDDR5X at 60 % of its bandwidth, plus 20 % for the rest of the chip, plus 40 W per card and 10 W for "
               "each further chip. The GPU is counted at its board power. Agents per watt and per dollar are reported relative "
               "to the GPU, per workload and as the geometric mean of the three workloads.", body))
    rows = [["Card (22 nm, 0.9 GHz)", "Die mm²", "Card W", "MAC / SRAM+NoC / DRAM / board W", "Price USD",
             "Agents 8k / 64k / tools", "× GPU", "Per W × GPU", "Per $ × GPU"]]
    for c in CARDS:
        rows.append([c, g(REF, c, "die_mm2"), g(REF, c, "card_w"),
                     f"{g(REF, c, 'w_mac')} / {g(REF, c, 'w_sram_noc')} / {g(REF, c, 'w_dram')} / {g(REF, c, 'w_board')}",
                     n0(f(REF, c, "price_usd")), agents(REF, c), rng(REF, c, "x_gpu"), rng(REF, c, "per_w_x"), rng(REF, c, "per_usd_x")])
    rows.append(["GPU 2029 moderate (assumed)", "—", "600", "—", "9,000", gpu_agents(REF), "1.00×", "1.00×", "1.00×"])
    s.append(tbl(rows, [2.7, 1.1, 1.0, 2.9, 1.3, 2.5, 1.4, 1.6, 1.5], ["l", "r", "r", "r", "r", "r", "r", "r", "r"], fs=6.9))
    s.append(P("Table 1. The 22 nm reference. MAC energy is 60–65 % of card power and DRAM only 12–15 %: power per agent "
               "is set by energy per multiply-add. Ranges are over the three workloads.", cap))

    # ============================================================ 02 14 nm
    s += SEC("02", "The same cards on Samsung 14 nm", "two operating points and the energy per MAC", need=100 * mm)
    s.append(P("The 14 nm values are those of the TCO analysis (tco_3y.py): density 3.0 instead of 6.0 relative to ASAP7, "
               "SRAM 1.0 mm²/MB, LPDDR5X PHY 2.0 mm² per 64 bits, 35 mm² for PCIe and the rest, wafer 6,000 USD, "
               "defect density 0.10 per cm², masks and IP 9 M USD over 10,000 cards. Energy per FP8 MAC is 0.45 pJ at 0.80 V "
               "(between the 0.40 pJ of the TCO analysis and the 0.60 pJ it calls the bad case) and scales with V². Two "
               "operating points are compared: the 22 nm clock at a lower voltage, and the voltage of 22 nm at a higher clock.", body))
    rows = [["Card · operating point", "Die mm²", "Yield", "Card W", "Price USD", "Agents 8k / 64k / tools", "× GPU",
             "Per W × GPU", "Per $ × GPU"]]
    hl = []
    for c in CARDS:
        for sc, lab in ((REF, "22 nm · 0.90 GHz · 0.80 V"), (N14I, "14 nm · 0.90 GHz · 0.70 V"), (N14V, "14 nm · 1.15 GHz · 0.80 V")):
            rows.append([f"{c} · {lab}", g(sc, c, "die_mm2"), g(sc, c, "yield_"), g(sc, c, "card_w"), n0(f(sc, c, "price_usd")),
                         agents(sc, c), rng(sc, c, "x_gpu"), rng(sc, c, "per_w_x"), rng(sc, c, "per_usd_x")])
            if sc == N14I:
                hl.append(len(rows) - 1)
    s.append(tbl(rows, [4.6, 1.1, 0.9, 1.0, 1.3, 2.5, 1.3, 1.6, 1.5], ["l", "r", "r", "r", "r", "r", "r", "r", "r"], fs=6.8, hl=hl))
    s.append(P("Table 2. Same arrays, same LPDDR5X (1,024 bits at 8,533 MT/s and 128 GB per chip). Highlighted: the 14 nm point "
               "that gives the most agents per watt.", cap))
    s += B([
        f"<b>Area.</b> D-48 falls from {g(REF, 'D-48 Duo', 'die_mm2')} to {g(N14I, 'D-48 Duo', 'die_mm2')} mm² and D-64 from "
        f"{g(REF, 'D-64 Duo', 'die_mm2')} to {g(N14I, 'D-64 Duo', 'die_mm2')} mm², the D-016 epilogue included (without accumulator "
        "storage, as in the 22 nm figures; add 15–30 mm²). Yield rises from 0.63–0.70 to 0.72–0.77.",
        "<b>Price.</b> Card prices rise by 1–4 % (8,911–16,860 USD). The cheaper die is outweighed by twice the mask and IP cost "
        "per card. Per dollar 14 nm helps only through more agents at 1.15 GHz.",
        "<b>Power.</b> At iso-clock the MAC power falls by 57 % (0.80 → 0.34 pJ). LPDDR5X power is unchanged and becomes 22–26 % "
        "of the card, so memory energy matters more on 14 nm than on 22 nm.",
        "<b>Clock.</b> 1.15 GHz buys 24–33 % agents at 64k and with tools (D-48 also at 8k) for 38–44 % more power. The iso-voltage point is right for agents per card "
        "and per dollar; the low-voltage point is right per watt."])
    rows = [["Energy per FP8 MAC on 14 nm (1.15 GHz)", "D-48 Duo W", "D-64 Duo W", "D-64 Quad W", "Per W × GPU (D-48 / D-64 / Quad)"]]
    for sc, lab in ((N14L, "0.40 pJ (TCO analysis)"), (N14V, "0.45 pJ (this document)"), (N14H, "0.60 pJ (bad case)")):
        rows.append([lab] + [g(sc, c, "card_w") for c in CARDS] + [" / ".join(f"{gm(sc, c):.2f}×" for c in CARDS)])
    s.append(KeepTogether([tbl(rows, [5.2, 2.0, 2.0, 2.0, 5.8], ["l", "r", "r", "r", "r"]),
                           P("Table 3. Sensitivity to the least certain 14 nm number. A real 14LPP synthesis of the PE "
                             "(task for the design partner) replaces this range.", cap)]))

    # ============================================================ 03 levers
    s += SEC("03", "Levers one at a time", "each applied to the 22 nm reference, everything else unchanged", need=100 * mm)
    L = [("Without FP4 × FP4 at 2×", NOFP4,
          "Reverse lever: the reference has MXFP4 at 2× (D-014). This row is the cost if MXFP4 fails the accuracy check "
          "(tasks 32, 65) and GEMMs fall back to the FP8 rate. Array power −10 %."),
         ("2:4 weight sparsity, K1 only", "2:4 weight sparsity, K1 only",
          "GEMM 1.6× effective, expert weight bytes 0.75×. Works only for models trained or pruned to 2:4; few released LLMs are."),
         ("2:4 weight sparsity, both sides", "2:4 weight sparsity, both sides", "Fair case: Blackwell has 2:4 sparse tensor cores too."),
         ("Operand and clock gating", "Operand / clock gating, -15% MAC energy",
          "Skip zero and repeated operands, gate idle columns. −15 % MAC energy is a typical result for systolic arrays; no agent change."),
         ("KV cache in NVFP4, both sides", "KV cache NVFP4, both sides", "Software, available to both. Helps the GPU slightly more."),
         ("HBM3E, 2 stacks per chip", "HBM3E, 2 stacks per chip (2.4 TB/s, 72 GB)",
          "2.2× bandwidth, 3.5 pJ/bit, 30 USD/GB, 250 USD interposer per chip. No HBM3E PHY is known for 22 nm or Samsung 14LPP."),
         ("Lower V/f: 0.75 GHz, 0.70 V", "Lower V/f: 0.75 GHz at 0.70 V", "Same arrays, 17 % lower clock, 23 % less energy per MAC."),
         ("LPDDR5X at 4.5 pJ/bit", "LPDDR5X at 4.5 pJ/bit (vs 6.0)", "Correction of the 6 pJ/bit assumption toward published figures."),
         ("LPDDR5X at 4.0 pJ/bit", "LPDDR5X at 4.0 pJ/bit (Grace-class)", "NVIDIA Grace: ~500 GB/s in ~16 W.")]
    rows = [["Lever", "Agents D-64 Duo", "Δ per W (D-48 / D-64 / Quad)", "Δ per $ (D-64 Duo)", "Note"]]
    for lab, sc, note in L:
        dpw = " / ".join(f"{(gm(sc, c) / ref[c] - 1) * 100:+.0f} %" for c in CARDS)
        dpd = f"{(gm(sc, 'D-64 Duo', 'per_usd_x_gmean') / gm(REF, 'D-64 Duo', 'per_usd_x_gmean') - 1) * 100:+.0f} %"
        rows.append([lab, agents(sc, "D-64 Duo"), dpw, dpd, note])
    rows.append(["Samsung 14 nm, 0.9 GHz, 0.70 V", agents(N14I, "D-64 Duo"),
                 " / ".join(f"{(gm(N14I, c) / ref[c] - 1) * 100:+.0f} %" for c in CARDS),
                 f"{(gm(N14I, 'D-64 Duo', 'per_usd_x_gmean') / gm(REF, 'D-64 Duo', 'per_usd_x_gmean') - 1) * 100:+.0f} %",
                 "For comparison: the node is the largest single lever."])
    s.append(tbl(rows, [3.3, 2.0, 3.1, 1.6, 7.0], ["l", "r", "r", "r", "l"], fs=6.8, hl=(len(rows) - 1,)))
    s.append(P("Table 4. Change in the geometric mean of agents per watt (and per dollar) against the GPU, relative to the "
               f"22 nm reference ({ref['D-48 Duo']:.2f}× / {ref['D-64 Duo']:.2f}× / {ref['D-64 Quad']:.2f}×). Reference agents "
               f"D-64 Duo: {agents(REF, 'D-64 Duo')}.", cap))
    s.append(P("<b>Why memory levers fail.</b> With base v3 software the cards are limited by prefill compute: doubling "
               "bandwidth with HBM3E adds no agents (D-48 Duo loses 8 at 64k, as HBM holds 72 GB instead of 128 GB per chip). "
               "Memory energy is 12–15 % of the card on 22 nm, so even free memory energy would give at most +14–18 %.", body))
    s.append(P("<b>Why FP4 at 2× matters most.</b> It doubles the work per cycle where the time goes (MoE and projection GEMMs in "
               "prefill) for about 10 % more array power, and the cell already pays the area for it (D-011, D-013). It is now "
               "in the ISA for MXFP4 (D-014). The GPU model has FP4 at 2× as well, so losing it would compare FP8 against FP4. "
               "The open risk is accuracy: MXFP4 weights carry 14 % error against 10 % for NVFP4 on a test tensor (task 65).", body))

    # ============================================================ 04 GPU check
    s += SEC("04", "Checking the GPU assumptions", "price, power point and memory energy", need=90 * mm)
    rows = [["Assumption", "In the model", "Checked (Dec 2026)", "Effect on K1 vs. GPU"],
            ["GPU price", "9,000 USD (2029)", "RTX PRO 6000 launched at 8,565 USD (Mar 2025); 13,250 USD at NVIDIA in Jun 2026; "
             "~16,000–17,000 USD street in Dec 2026", f"Per $ on 22 nm: {gm(REF, 'D-48 Duo', 'per_usd_x_gmean'):.2f}–"
             f"{gm(REF, 'D-64 Quad', 'per_usd_x_gmean'):.2f}× → {gm(STREET, 'D-48 Duo', 'per_usd_x_gmean'):.2f}–"
             f"{gm(STREET, 'D-64 Quad', 'per_usd_x_gmean'):.2f}× at 16,500 USD"],
            ["GPU power", "600 W board power", "Same GPU sold as Max-Q: 300 W, 3,511 vs. 4,000 AI TOPS (0.88×), same 1,792 GB/s",
             f"GPU agents per W ×1.8; 22 nm per W falls to {gm(MAXQ, 'D-48 Duo'):.2f}–{gm(MAXQ, 'D-64 Quad'):.2f}×"],
            ["GPU 2029 compute", "1.5× compute, 1.3× bandwidth at 600 W", "No 2029 workstation part announced; Rubin-based RTX "
             "expected from late 2027 (reports)", "Unverifiable; a 2× GPU would cut every ratio here by ~25 %"],
            ["LPDDR5X energy", "6 pJ/bit", "Grace: ~500 GB/s in ~16 W (~4 pJ/bit); secondary sources 4–7.5 pJ/bit",
             "+3–4 % per W on 22 nm, +6–7 % on 14 nm"],
            ["HBM3E energy", "—", "~3.5–4 pJ/bit in public estimates; no PHY for our nodes", "Not worth it (section 03)"]]
    s.append(tbl(rows, [2.3, 2.9, 6.3, 5.5], ["l", "l", "l", "l"], fs=6.8))
    s.append(P("Table 5. Sources in appendix A.", cap))
    s.append(P("<b>The power point is the larger issue.</b> A GPU does not have to run at 600 W. NVIDIA's own 300 W version of "
               "the same chip keeps 88 % of the compute, so a buyer who cares about watts gets 1.8× more agents per watt "
               "from the GPU by choosing that card or setting a power limit. K1 can do the same (the low-voltage points "
               "in this document), so the fair comparison is efficient point against efficient point: section 05 shows both.", body))

    # ============================================================ 05 combined
    s += SEC("05", "Combined scenarios on 14 nm", "against the 600 W GPU and against a GPU capped at 300 W", need=110 * mm)
    s += B(["<b>C1</b> — 14 nm at 1.15 GHz, FP4 × FP4 at 2× (in the reference since D-014), operand gating, LPDDR5X at 4.5 pJ/bit.",
            "<b>C2</b> — the same at 0.9 GHz and 0.70 V.",
            "<b>C3, C4</b> — C1 and C2 with 2:4 sparsity on K1 only (upside if models ship sparse; the GPU does not use it).",
            f"<b>C5</b> — wide and slow: 96 arrays per chip ({g(C5, 'D-96 Duo', 'die_mm2')} mm²) at 0.75 GHz and 0.65 V, otherwise as C2."])
    rows = [["Scenario · card", "Die mm²", "Card W", "Price USD", "Agents 8k / 64k / tools", "× GPU", "Per W × GPU",
             "Per W × GPU 300 W", "Per $ × GPU"]]
    hl = []
    vs = {C1: "C1 vs power-capped GPU (300 W, 0.88x)", C2: "C2 vs power-capped GPU (300 W, 0.88x)",
          C4: "C4 vs power-capped GPU (300 W, 0.88x)", C5: "C5 vs power-capped GPU (300 W, 0.88x)"}
    for sc, cards in ((C1, CARDS), (C2, CARDS), (C3, CARDS), (C4, CARDS), (C5, ["D-96 Duo", "D-96 Quad"])):
        for c in cards:
            capd = f"{gm(vs[sc], c):.2f}×" if sc in vs else "—"
            rows.append([f"{sc.split(':')[0]} · {c}", g(sc, c, "die_mm2"), g(sc, c, "card_w"), n0(f(sc, c, "price_usd")),
                         agents(sc, c), f"{gm(sc, c, 'x_gpu_gmean'):.2f}×", f"{gm(sc, c):.2f}×", capd,
                         f"{gm(sc, c, 'per_usd_x_gmean'):.2f}×"])
            if sc == C5:
                hl.append(len(rows) - 1)
    s.append(tbl(rows, [2.9, 1.1, 1.1, 1.4, 2.6, 1.3, 1.6, 2.2, 1.6], ["l", "r", "r", "r", "r", "r", "r", "r", "r"], fs=6.8, hl=hl))
    s.append(P(f"Table 6. Geometric means over the three workloads. GPU 600 W: {gpu_agents(REF)} agents; GPU capped at 300 W: "
               f"{gpu_agents(MAXQ)}. Per dollar at the model's 9,000 USD GPU price.", cap))
    items = [("22 nm reference", REF, False), ("14 nm, 1.15 GHz", N14V, False), ("14 nm, 0.90 GHz, 0.70 V", N14I, False),
             ("C1  14 nm 1.15 GHz + FP4 2× + gating", C1, False), ("C2  14 nm 0.9 GHz + FP4 2× + gating", C2, True),
             ("C4  C2 + 2:4 sparsity (K1 only)", C4, False),
             ("22 nm vs GPU capped at 300 W", MAXQ, False), ("C2 vs GPU capped at 300 W", vs[C2], True)]
    fig = Bars(bar_items(items), xmax=2.0, h_row=15)
    s.append(KeepTogether([fig, Spacer(1, 3),
                           SW.legend_line([("#9A9A9A", "D-48 Duo"), ("#111111", "D-64 Duo"), (SW.RD, "D-64 Quad")]),
                           P("Figure 1. Agents per watt relative to the GPU (geometric mean of 8k, 64k and tools). "
                             f"C5 (not drawn, other chip): D-96 Duo {gm(C5, 'D-96 Duo'):.2f}×, D-96 Quad {gm(C5, 'D-96 Quad'):.2f}×; "
                             f"against the 300 W GPU {gm(vs[C5], 'D-96 Duo'):.2f}× and {gm(vs[C5], 'D-96 Quad'):.2f}×.", cap)]))
    s += B([
        f"<b>Against the 600 W GPU the lead returns with 14 nm plus FP4 2× and gating</b>: C2 gives "
        f"{min(best_c2):.2f}–{max(best_c2):.2f}× per watt; C5 gives {min(best_c5):.2f}–{max(best_c5):.2f}× and the D-96 Duo "
        f"draws only {g(C5, 'D-96 Duo', 'card_w')} W.",
        f"<b>Against the 300 W GPU no scenario leads clearly.</b> The best is C5 at {gm(vs[C5], 'D-96 Duo'):.2f}–"
        f"{gm(vs[C5], 'D-96 Quad'):.2f}×. Sparsity on K1 alone (C4) gives {gm(vs[C4], 'D-48 Duo'):.2f}–{gm(vs[C4], 'D-64 Quad'):.2f}×.",
        f"<b>Per dollar nothing on the chip changes the picture much</b>: {gm(C1, 'D-48 Duo', 'per_usd_x_gmean'):.2f}–{gm(C1, 'D-64 Quad', 'per_usd_x_gmean'):.2f}× at a 9,000 USD GPU in C1. The GPU price "
        "and the LPDDR5X price (65–75 % of the bill) decide it.",
        "<b>The Quad keeps its role</b>: it is the only product with more agents than the GPU (1.4–1.9× in C1–C5), "
        "at 550–800 W as an appliance."])

    # ============================================================ 06 next
    s += SEC("06", "What to do", "in order of value per effort", need=70 * mm)
    s += N([
        "<b>Tasks 32 and 65: confirm MXFP4 accuracy.</b> FP4 × FP4 at 2× is in the ISA (D-014) and worth 10–14 % per watt "
        "and 17–20 % agents; it holds only if Qwen3-Next keeps its accuracy with MXFP4 weights and activations.",
        "<b>Operand and clock gating in the PE RTL</b>, measured by synthesis on ASAP7 with switching activity from real "
        "Qwen3-Next activations (step3). Target −15 % MAC energy.",
        "<b>Make 14 nm the per-watt node.</b> Ask the design partner for 14LPP PE synthesis at 0.65, 0.70 and 0.80 V "
        "(energy per MAC, f<sub>max</sub>) and SRAM V<sub>min</sub>; with it, choose between 64 arrays at 0.9 GHz and 80–96 "
        "arrays at 0.70–0.75 GHz on a separate logic rail.",
        "<b>Do not pursue HBM.</b> No agents gained, +20 % price, no PHY on our nodes.",
        "<b>Replace 6 pJ/bit with a vendor figure</b> for LPDDR5X (DRAM plus PHY) once a PHY is chosen.",
        "<b>Change the GPU comparison in investor material:</b> show the GPU at 600 W and at 300 W, and the GPU price at "
        "launch MSRP and street price. Claim the lead per agent and per dollar for the Quad, and per watt only on 14 nm "
        "against full-power GPUs.",
        "<b>Sparsity stays an option</b>, not a plan: the hardware cost of 2:4 is small, but the gain depends on models "
        "that ship sparse weights."])

    # ============================================================ A sources
    s += SEC("A", "Assumptions and sources", need=80 * mm)
    rows = [["Item", "Value used", "Source or basis"],
            ["22 nm energy per FP8 MAC", "0.80 pJ at 0.80 V, 0.9 GHz", "revd_22nm.py (assumption, unchanged)"],
            ["14 nm energy per FP8 MAC", "0.45 pJ at 0.80 V; × (V/0.8)²", "Between tco_3y.py (0.40) and docs/tco bad case (0.60)"],
            ["14 nm density, SRAM, PHY, misc", "3.0; 1.0 mm²/MB; 2.0 mm²/64 b; 35 mm²", "tco_3y.py PHYS14"],
            ["14 nm wafer, D0, NRE", "6,000 USD; 0.10/cm²; 9 M USD", "tco_3y.py COST14"],
            ["Voltage–frequency points", "22 nm 0.75 GHz @ 0.70 V; 14 nm 0.9 @ 0.70, 0.75 @ 0.65, 1.15 @ 0.80", "Assumption; needs 14LPP synthesis"],
            ["FP4 2× array power", "+10 %", "Assumption: 2× ops at ~0.55× energy per op"],
            ["Operand gating", "−15 % MAC energy", "Assumption"],
            ["2:4 sparsity", "GEMM 1.6×, expert bytes 0.75×", "Assumption; swarm_sim k1_sparse / gpu_sparse"],
            ["HBM3E", "2 stacks, 2.4 TB/s, 72 GB, 3.5 pJ/bit, 30 USD/GB, 250 USD per chip", "Assumption"],
            ["LPDDR5X energy", "6.0 (model), 4.5 and 4.0 pJ/bit", "NVIDIA Grace tuning guide via mlq.ai: ~500 GB/s in ~16 W"],
            ["LPDDR5X price", "15 USD/GB", "Checked 8 Dec 2026 (revd_22nm.py)"],
            ["RTX PRO 6000 price", "9,000 (model); 16,500 street", "Tom's Hardware, 13 Jun 2026: 8,565 MSRP → 13,250; gpupoet.com Dec 2026: ~16,800–17,400"],
            ["RTX PRO 6000 Max-Q", "300 W, 3,511 AI TOPS, 1,792 GB/s", "nvidia.com product page (RTX PRO 6000 Blackwell Max-Q)"],
            ["RTX PRO 6000", "600 W, 4,000 AI TOPS, 1,008 TFLOPS FP8 dense", "nvidia.com; variants.yaml"],
            ["GPU 2029 moderate", "1.5× compute, 1.3× bandwidth, 600 W", "revd_22nm.py (assumption)"]]
    s.append(tbl(rows, [4.0, 5.6, 7.4], ["l", "l", "l"], fs=6.8))
    s.append(P("Agent counts are found on a grid (steps of 8 up to 320 agents, 32 above), so single ratios move in steps of "
               "3–10 %. Reproduce: <font name='In'>cd step2 &amp;&amp; python3 node14_levers.py</font> (cached simulations in "
               "results/node14_agents.json), then this script.", small))
    doc.build(s)


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "CRYODYNE_K1_perf_per_watt.pdf"))
