"""Make isa/pdf/build_v035.py from build_v032.py: version, summary, FP4 rate, section 12, change log, appendix C."""
import re
P = '/tmp/work/cryodyne-arch/isa/pdf/'
s = open(P + 'build_v032.py').read()


def R(a, b, cnt=1):
    global s
    assert s.count(a) == cnt, (a[:60], s.count(a))
    s = s.replace(a, b)


R('"""PDF: CRYODYNE K1 - Xcry instruction set, draft 0.3.2 (English, Swiss style).',
  '"""PDF: CRYODYNE K1 - Xcry instruction set, draft 0.3.5 (English, Swiss style). Made from build_v032.py by mk_v035.py.')
R('"Instruction set, draft 0.3.2", date="11 December 2026",\n                 version="Draft 0.3.2"',
  '"Instruction set, draft 0.3.5", date="11 December 2026",\n                 version="Draft 0.3.5"')
R('P("Draft 0.3.2 · execution model', 'P("Draft 0.3.5 · execution model')
R('"examples, measurements and first RTL"', '"examples, measurements, first RTL and FP4 at twice the FP8 rate"')
R('["Document", "Draft 0.3.2 · 11 December 2026 · supersedes draft 0.3.1 and draft 0.3',
  '["Document", "Draft 0.3.5 · 11 December 2026 · supersedes drafts 0.3.4 to 0.3')
R('"isa/xcry.yaml (version 0.3.2) in github.com/urosn/cryodyne-arch"', '"isa/xcry.yaml (version 0.3.5) in github.com/urosn/cryodyne-arch"')
R('"xcrysim simulator, 64 tests, 8 example programs', '"xcrysim simulator, 77 tests, 8 example programs')
# summary: one more bullet
R('''run as FP8 high and low parts in three passes, more accurate than BF16 in the cell and without its area."])''',
  '''run as FP8 high and low parts in three passes, more accurate than BF16 in the cell and without its area.",
            "<b>0.3.3–0.3.5 (appendix C).</b> The FP8 hi/lo path (VQRES, MX.ST residual mode, second weight load); a GDN head "
            "split over two tiles that share its inverse over NOC.MCAST, with credits for the receive slots (layer −15 %); "
            "bank passes for every kernel; FP4 × FP4 at twice the FP8 rate (D-011), and the adaptive prefill cap (D-012). "
            "A D-48 Duo now serves 208 / 88 / 384 agents (8k / 64k / tools) in the model, if FP4 activations hold accuracy."])''')
R('''"0.3.2 adds D-009 (NoC 192 bytes per cycle) and D-010 (no BF16 in the array cell; 16-bit operands in three FP8 passes, appendix B.6).", body))''',
  '''"0.3.2 adds D-009 (NoC 192 bytes per cycle) and D-010 (no BF16 in the array cell; 16-bit operands in three FP8 passes, appendix B.6). "
               "0.3.4 adds D-011 (the area model keeps the FP8 + FP4 × 2 cell) and 0.3.5 D-012 (adaptive prefill cap), appendix C.", body))''')
R('appendix A the chunked prefill, B the 0.3.2 measurements.', 'appendix A the chunked prefill, B the 0.3.2 measurements, C drafts 0.3.3 to 0.3.5.')
# FP4 rate
R('''    s.append(P("<b>FP4 speed.</b> The array unpacks FP4 with its block scale on load and multiplies at the FP8 rate. FP4 halves "
               "memory and bandwidth for weights; it does not double FLOPS. The performance model now uses the same rule (section 12).", body))''',
  '''    s.append(P("<b>FP4 speed (0.3.5, follows D-011).</b> The array unpacks FP4 with its block scale on load. A cell holds two FP4 "
               "weights: an MXFP4 or NVFP4 weight block may be 128 × 64 and loads in the same 64 cycles. When both operands of "
               "MX.MM are FP4, K may be 128 in the same M + 127 cycles, twice the FP8 rate. FP4 weights with FP8 activations stay "
               "at K ≤ 64 and the FP8 rate. Timing key mx_fp4_x2 (true); false gives the rule of drafts 0.3 to 0.3.4 (appendix C.4).", body))''')
# section 12 FP4 item
R('''            "<b>FP4 at the FP8 rate.</b> revc_sensitivity.py gave K1 a 2× FP4 GEMM; the ISA says FP4 runs at the FP8 rate. "
            "k1_fp4x2 is now False (the GPU keeps 2×, Blackwell has it).",''',
  '''            "<b>FP4 rate.</b> Drafts 0.3 to 0.3.4 ran FP4 at the FP8 rate and the model set k1_fp4x2 to False. Since 0.3.5 the "
            "ISA has FP4 × FP4 at 2× (section 3), and k1_fp4x2 is True, the same assumption as for the GPU (appendix C.5).",''')
R('''"<b>What the numbers say.</b> The earlier 216 agents''', '''"<b>What the numbers said in 0.3.1</b> (appendix C.5 has the 0.3.5 table). The earlier 216 agents''')
# change log
R('''    s.append(P("17.0 Draft 0.3.1 → 0.3.2 (11 December 2026)", h3))''',
  '''    s.append(P("17.00 Drafts 0.3.2 → 0.3.5 (11 December 2026)", h3))
    rows = [["Change", "Draft", "Where"],
            ["VQRES and MX.ST residual mode: FP8 low part of a 16-bit value; a 16-bit weight block loads twice", "0.3.3", "C.1"],
            ["Die budget with routers and accumulator storage; prefill batching; GQA with streamed K/V; bank model in the simulator", "0.3.3", "C.1"],
            ["GDN head split over two tiles; shared inverse over NOC.MCAST (layer −15 %); D-011", "0.3.3–0.3.4", "C.2"],
            ["Bank pass for the GDN prefill (0.3.4) and for attention, GQA and the half head (0.3.5)", "0.3.4–0.3.5", "C.3"],
            ["Credits for the shared-inverse receive slots", "0.3.5", "C.2"],
            ["FP4 × FP4 at twice the FP8 rate (mx_fp4_x2)", "0.3.5", "3, C.4"],
            ["Adaptive prefill cap (D-012); recurrent prefill factor 8.75; FP4 × 2 in the agent model; variant table", "0.3.5", "12, C.5"],
            ["Tests: 13 new (77 in total)", "0.3.3–0.3.5", "16"]]
    s.append(tbl(rows, [CW - 5.2, 2.2, 3.0], fs=6.6))
    s.append(P("17.0 Draft 0.3.1 → 0.3.2 (11 December 2026)", h3))''')
R('draft 0.3.2 with pull requests 3 to 5.', 'draft 0.3.2 with pull requests 3 to 5, drafts 0.3.3 to 0.3.5 with pull requests 6, 7 and 9.')
R('''    s += appendix_b()
    doc.build(s)''', '''    s += appendix_b()
    s += appendix_c()
    doc.build(s)''')
R('os.path.join(HERE, "CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.2.pdf")', 'os.path.join(HERE, "CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.5.pdf")')

R('shadow = dequant(td_w), zero-padded to 64×64; 64 cycles on the weight port', 'shadow = dequant(td_w), zero-padded to 64×64 (FP4: up to 128×64, two weights per cell, 0.3.5); 64 cycles on the weight port')
R('acc[0:M] += dequant(A) @ active (M ≤ 256, K ≤ 64);', 'acc[0:M] += dequant(A) @ active (M ≤ 256, K ≤ 64; 0.3.5: K ≤ 128 when both operands are FP4);')
R('MX.MM M > 256 or K > 64, LDW > 64 × 64,', 'MX.MM M > 256 or K > 64 (128 for FP4 × FP4), LDW > 64 × 64 (128 × 64 for FP4),')

APPC = r'''

def appendix_c():
    """Appendix C: drafts 0.3.3 to 0.3.5, from the result files of isa/pdf (v034.json, banks_v035.json, agents035*.json)
    and step2/results/revd_22nm.csv. The CHANGES_v0.3.x.md files say how each was measured."""
    V = load_json(os.path.join(HERE, "v034.json"))
    BK = load_json(os.path.join(HERE, "banks_v035.json"))
    AG = load_json(os.path.join(HERE, "agents035b.json"))
    s = []
    s += SEC("C", "Drafts 0.3.3 to 0.3.5")
    s.append(P("Three short drafts followed 0.3.2 on the same day. Each closed items of isa/TASKS.md; the details and the "
               "commands are in isa/CHANGES_v0.3.3.md, CHANGES_v0.3.4.md and CHANGES_v0.3.5.md. All numbers below are "
               "xcrysim runs or runs of the agent model, as each table says.", body))
    # C.1
    s.append(P("C.1 FP8 hi/lo path and other 0.3.3 items", h3))
    rows = [["256 × 64 × 64 BF16 GEMM on the FP8 array (xcrysim)", "Error, relative to max"],
            ["3 passes, FP32 output", "7.2 · 10<super>−4</super>"], ["3 passes, output stored as FP8 hi + lo", "1.5 · 10<super>−3</super>"],
            ["3 passes, output stored as BF16", "2.7 · 10<super>−3</super>"], ["1 FP8 pass", "4.7 · 10<super>−2</super>"]]
    s.append(tbl(rows, [CW - 4.5, 4.5], ["l", "r"], fs=6.8))
    s += B(["<b>VQRES vd, vs</b> gives v − fp8(v), the FP8 low part, on the VPU. <b>MX.CFG bit 18 (resid)</b> makes MX.ST store "
            "the rounding remainder Y − cvt(Y) instead of Y, so a drain produces the low part. A BF16 or FP16 weight block "
            "loads as two FP8 blocks (mx_16bit_ldw_loads: 2).",
            "<b>Die budget, D-48, 22 nm:</b> 379 mm² central (373–426) with NoC routers (3.3–5.2 mm²) and accumulator storage "
            "(19–36 mm², needs a memory compiler quote). D-011 keeps the FP8 + FP4 × 2 cell in the model: about 415 mm².",
            "<b>Prefill batching:</b> 92.7 ms for one agent, 16.2 ms per agent from 16 agents per pass (MoE weights read once).",
            "<b>GQA with K/V streamed from LPDDR5X:</b> 512 new tokens on 24 tiles take 1.09 ms at 8,192 context and 4.25 ms at 32,768.",
            "<b>SRAM banks in the simulator:</b> 32 banks, 64-byte interleave, conflicts charged and counted in xcry_hpm7 (bank_model: true)."])
    # C.2
    s.append(P("C.2 A GDN head on two tiles with a shared inverse", h3))
    a, b = V["512"], V["1024"]
    rows = [["Cycles", "512 tokens", "1,024 tokens"],
            ["Head on one tile (in SRAM, tuned)", n0(a["head_skew"]), n0(b["head_skew"])],
            ["Half head, inverse repeated (0.3.3)", n0(a["half_dup"]), n0(b["half_dup"])],
            ["Half head, inverse shared (0.3.4)", n0(a["half_share"]), n0(b["half_share"])],
            ["GDN layer, 32 heads on 24 tiles, no split", n0(a["layer"]), n0(b["layer"])],
            ["Layer, split heads (0.3.3)", n0(a["layer_split"]), n0(b["layer_split"])],
            ["Layer, split heads, shared inverse (0.3.4)", f"{n0(a['layer_share'])} ({(a['layer_share'] / a['layer'] - 1) * 100:.0f} %)",
             f"{n0(b['layer_share'])} ({(b['layer_share'] / b['layer'] - 1) * 100:.0f} %)"],
            ["Same with slot credits and bank pass (0.3.5)", "82,938", "—"]]
    s.append(tbl(rows, [CW - 6.0, 3.0, 3.0], ["l", "r", "r"], fs=6.8, hl=(6,)))
    s.append(P("The state rows of a head are independent, so two tiles take half of the value dimension each (dv = 64). The "
               "inverse (I + A)<super>−1</super> of a chunk depends only on K and the gates, so each tile computes it for "
               "alternate chunks and multicasts [Tb | Tbg] into receive slot RX[c mod 8] on both tiles (NOC.MCAST, mask in "
               "CSR xcry_mcast).", body))
    s.append(P("<b>Slot credits (0.3.5).</b> The receiver signals sem16 when it has read a partner chunk, and later in the chunk "
               "sends a 64-byte NOC.SEND whose s raises sem12 on the partner. The sender starts with 4 credits and waits on sem12 "
               "before it multicasts chunk c ≥ 8. sem12 came free because Wn and E alternate strictly in the MX0 stream and now "
               "share one semaphore; the A-format w field reaches only sem0–sem15. Cost: +0.07 % on the half head.", body))
    # C.3
    s.append(P("C.3 Bank passes", h3))
    rows = [["512 tokens", "Conflict cycles before → after", "Cycles before → after"],
            ["GDN prefill, one head (0.3.4, BANK_SKEW)", f"{n0(a['conf_no_skew'])} → {n0(a['conf_skew'])}", f"{n0(a['head_no_skew'])} → {n0(a['head_skew'])}"],
            ["Attention prefill, d = 256 (0.3.5)", "1,252 → 1,056", "43,215 → 43,169"],
            ["GQA, context 2,048, 2 tiles (0.3.5)", "158,136 → 133,780", "1,457,237 → 1,456,390"],
            ["Half head with shared inverse (0.3.5)", "2,670 → 1,332", "31,905 → 31,763"]]
    s.append(tbl(rows, [CW - 8.4, 4.6, 3.8], ["l", "r", "r"], fs=6.8))
    s.append(P("xcc/banks.tune_skew keeps, buffer by buffer, the skew (0 to 1,024 bytes before it) that minimises the conflict "
               f"cycles of xcry_hpm7 and then the cycles. Tuned at 256 tokens ({len(BK['half']['skew'])} buffers moved in the half "
               "head), checked at 512. Conflicts overlap with other work, so cycles change by less than 0.5 % except in the "
               "GDN prefill. GQA keeps about 9 % conflict cycles; its K/V ring needs row-stride padding (task 34).", small))
    # C.4
    s.append(P("C.4 FP4 × FP4 at twice the FP8 rate", h3))
    s += B(["MX.LDW with an MXFP4 or NVFP4 descriptor: weight block up to 128 × 64 (two weights per cell), 64 cycles.",
            "MX.MM / MX.MMZ with both operands FP4: K ≤ 128 in M + 127 cycles, 2 × 4,096 MACs per cycle and array.",
            "FP4 weights with FP8 activations (W4A8): K ≤ 64, the FP8 rate (task 33).",
            "Tests: result against NumPy, MAC count, busy cycles equal to an FP8 block with K = 64, limits (test_v035.py)."])
    # C.5
    s.append(P("C.5 Agent model and variant table", h3))
    rows = [["Agents, 8k / 64k / tools 512", "D-48 Duo", "D-64 Duo"]]
    for lab, k in (("Factor 10.3 (D-010), FP8, adaptive cap", "rec 10.3, FP8"), ("Factor 8.75 (shared inverse), FP8", "rec 8.75, FP8"),
                   ("Factor 8.75, FP4 × 2 (0.3.5 baseline)", "rec 8.75, FP4 x2")):
        rows.append([lab] + ["{} / {} / {}".format(*[AG[f"D-{n} Duo, {k}"][x] for x in ("8k", "64k", "alati 512")]) for n in (48, 64)])
    s.append(tbl(rows, [CW - 7.0, 3.5, 3.5], ["l", "r", "r"], fs=6.8, hl=(3,)))
    s.append(P("<b>Adaptive prefill cap (D-012).</b> A fused prefill pass is capped at 2,048 tokens only when a round prefill is "
               "long or the last generation step took more than 50 ms; a cold start does not count. It keeps the gain of a "
               "fixed cap at 8k (152 instead of 136 agents at factor 10.3) without its loss with tools (320 instead of 264). "
               "<b>Factor 8.75</b> = 10.3 × 83,062 / 97,738: the 0.3.4 layer against the 0.3.3 layer (task 35: measure it directly).", body))
    rows = [["Card (step2/revd_22nm.py, 0.3.5 baseline)", "Power", "Price", "Agents 8k / 64k / tools", "vs. GPU 2029"]]
    for r in load_csv(os.path.join(os.path.dirname(REPO), "step2", "results", "revd_22nm.csv")):
        if r["varijanta"].endswith("64 GB"):
            continue
        name = "GPU 2029 (assumed)" if r["varijanta"].startswith("GPU") else r["varijanta"]
        rows.append([name, r["snaga_w"] + " W", "$" + n0(int(float(r["cena_usd"]))),
                     " / ".join(n0(int(r[x])) for x in ("agenata_8k", "agenata_64k", "agenata_alati 512")),
                     f"{float(r['odnos_8k']):.2f} / {float(r['odnos_64k']):.2f} / {float(r['odnos_alati 512']):.2f}"])
    s.append(tbl(rows, [5.2, 1.8, 2.2, 4.0, 3.8], ["l", "r", "r", "r", "r"], fs=6.8))
    s.append(P("The adaptive cap applies to the GPU too (352 / 168 / 832 before). Most of the K1 gain comes from FP4 × 2; it "
               "holds only if Qwen3-Next GEMM activations quantise to FP4 without a real quality loss (task 32). Without it "
               "the D-48 Duo serves 160 / 72 / 320.", small))
    return s
'''
R('''\n\nif __name__ == "__main__":''', APPC + '''\n\nif __name__ == "__main__":''')
open(P + 'build_v035.py', 'w').write(s)
print("ok")
