"""Make isa/pdf/build_v039.py from build_v035.py: version 0.3.9, DMA.NET and the K1-link CSRs, section 10 with
K1-link (D-018), the FP4 rules of D-013 / D-014, and appendix D (drafts 0.3.6 to 0.3.9, from isa/CHANGES_v0.3.6-9.md).
Run: python3 isa/pdf/mk_v039.py && CRYODYNE_FONTS=<Inter> python3 isa/pdf/build_v039.py"""
import os

P = os.path.dirname(os.path.abspath(__file__)) + os.sep
s = open(P + "build_v035.py").read()


def R(a, b, cnt=1):
    global s
    assert s.count(a) == cnt, (a[:70], s.count(a))
    s = s.replace(a, b)


R('"""PDF: CRYODYNE K1 - Xcry instruction set, draft 0.3.5 (English, Swiss style). Made from build_v032.py by mk_v035.py.',
  '"""PDF: CRYODYNE K1 - Xcry instruction set, draft 0.3.9 (English, Swiss style). Made from build_v035.py by mk_v039.py.')
R('"Instruction set, draft 0.3.5", date="11 December 2026",\n                 version="Draft 0.3.5"',
  '"Instruction set, draft 0.3.9", date="12 December 2026",\n                 version="Draft 0.3.9"')
R('P("Draft 0.3.5 · execution model', 'P("Draft 0.3.9 · execution model')
R('"examples, measurements, first RTL and FP4 at twice the FP8 rate"',
  '"examples, measurements, RTL prototype, MXFP4 at twice the FP8 rate and K1-link between cards"')
R('Figures([("55", "instructions\\n(46 in draft 0.2)")', 'Figures([("58", "instructions\\n(46 in draft 0.2)")')
R('["Document", "Draft 0.3.5 · 11 December 2026 · supersedes drafts 0.3.4 to 0.3 of 10–11 December 2026 and draft 0.2 of 9 December 2026"]',
  '["Document", "Draft 0.3.9 · 12 December 2026 · supersedes drafts 0.3.8 to 0.3 of 10–11 December 2026 and draft 0.2 of 9 December 2026. '
  'Sections 1–17 and appendices A–C are the text of draft 0.3.5 with the instruction tables, CSRs, FP4 rules and section 10 brought to 0.3.9; '
  'appendix D lists every change of drafts 0.3.6 to 0.3.9 and wins where the older text differs."]')
R('"isa/xcry.yaml (version 0.3.5) in github.com/urosn/cryodyne-arch"', '"isa/xcry.yaml (version 0.3.9) in github.com/urosn/cryodyne-arch; isa/K1LINK.md for the link layer"')
R('"xcrysim simulator, 77 tests, 8 example programs', '"xcrysim simulator, 108 tests, 8 example programs')
R('co-simulated against xcrysim"]', 'and the RTL prototype of every unit (tasks 20a–20m) co-simulated against xcrysim; K1-link RTL tested over a lossy channel"]')
R('''            "A D-48 Duo now serves 208 / 88 / 384 agents (8k / 64k / tools) in the model, if FP4 activations hold accuracy."])''',
  '''            "A D-48 Duo now serves 208 / 88 / 384 agents (8k / 64k / tools) in the model, if FP4 activations hold accuracy.",
            "<b>0.3.6–0.3.9 (appendix D).</b> FP4 weights stored N × K with scale blocks along K (D-013); double rate only for "
            "MXFP4 (D-014, VQUANT.MX4); per-cycle bank arbitration as the RTL; measured recurrent prefill factor; drain "
            "epilogue with 32 shared exp / 1/x lanes (D-015, D-016) and a 128-byte drain port (D-017); the RTL prototype; and "
            "K1-link between cards with DMA.NET (D-018). The D-48 Duo serves 200 / 88 / 384 agents."])''')
# FP4 rule (D-013, D-014)
R('''A cell holds two FP4 "
               "weights: an MXFP4 or NVFP4 weight block may be 128 × 64 and loads in the same 64 cycles. When both operands of "
               "MX.MM are FP4, K may be 128 in the same M + 127 cycles, twice the FP8 rate.''',
  '''A cell holds two FP4 "
               "weights: an MXFP4 weight block may be 128 × 64 and loads in the same 64 cycles; 0.3.6 (D-013): FP4 weights are stored "
               "N × K (layout T) with scale blocks along K. When both operands of "
               "MX.MM are MXFP4, K may be 128 in the same M + 127 cycles, twice the FP8 rate; 0.3.7 (D-014): NVFP4 runs at the FP8 rate "
               "and is converted to MXFP4 offline (weights) or by VQUANT.MX4 (activations).''')
R('0.3.5: K ≤ 128 when both operands are FP4)', '0.3.5: K ≤ 128 when both operands are FP4; 0.3.7: MXFP4 only, D-014)')
# instruction count
R('"Xcry 0.3.2 has 55 instructions in nine classes: 14 asynchronous and 41 synchronous;',
  '"Xcry 0.3.9 has 58 instructions in nine classes (0.3.2: 55; 0.3.7 adds VQUANT.MX4, 0.3.9 DMA.NET);')
# DMA.NET row
R('''["DMA.SCATTER", "td_dst (rs2), td_src (rs1), s=, w=", "P(w); tab = td[rs2+1]; n = tab.rows × tab.cols; for i &lt; n: src rows [i·R, i·R+R) → block(dst.base + tab[i]); V(s)"]],''',
  '''["DMA.SCATTER", "td_dst (rs2), td_src (rs1), s=, w=", "P(w); tab = td[rs2+1]; n = tab.rows × tab.cols; for i &lt; n: src rows [i·R, i·R+R) → block(dst.base + tab[i]); V(s)"],
                  ["DMA.NET", "td_dst (rs2), td_src (rs1), s=, w=", "0.3.9 (D-018): P(w); copy src → td_dst.base in tile xcry_netdst[20:16] of node xcry_netdst[15:0] over K1-link; "
                   "same type and layout on both sides; V(s) on the destination tile after the last byte; completes on the last acknowledgement"]],''')
# CSRs
R('''            ["xcry_epc", "0x7C9", "0.3: issue PC of the order that raised the last unit exception"],''',
  '''            ["xcry_epc", "0x7C9", "0.3: issue PC of the order that raised the last unit exception"],
            ["xcry_netdst", "0x7CA", "0.3.9: DMA.NET target, [15:0] node, [20:16] tile; read when the order issues"],
            ["xcry_node", "0x7CB", "0.3.9: node id of this chip in the K1-link network; read-only"],''')
# section 10
R('''    s.append(P("<b>Still open, need outside input:</b>", body))
    s += B(["<b>SerDes IP for Samsung 14 nm.</b>''',
  '''    s.append(P("<b>K1-link and other cards (0.3.9, D-018).</b> The chip links run one link layer, K1-link (isa/K1LINK.md), over "
               "two framings: raw 32G inside a card and Ethernet 100GBASE-R (EtherType 0x88B5) on cables and through standard "
               "switches. A 16-byte header carries 12-bit sequence and acknowledgement numbers, 16-bit source and destination "
               "nodes, tile, semaphore, length and a 40-bit address; Go-Back-N retransmits per link, or per node pair through a "
               "switch; credits per virtual channel. No RDMA or RoCEv2. Chips of a card keep the addressing above; a chip of "
               "another card is reached only by DMA.NET (node in xcry_netdst), and remote addresses or SEM.SIGNAL.R to it trap "
               "RANGE. There is no shared memory between cards. An x8 port carries about 28 GB/s raw and 24 GB/s as 2 × 100GBASE-R; "
               "the simulator charges 27 bytes per cycle and 300 cycles one way between cards (estimates, task 79).", body))
    s.append(P("<b>Still open, need outside input:</b>", body))
    s += B(["<b>SerDes IP for Samsung 14 nm.</b>''')
R('''"<b>SerDes IP for Samsung 14 nm.</b> The 32 Gb/s SerDes was checked only for 22FDX. A quote from the design service partner (DSP) is needed.",''',
  '''"<b>SerDes IP for Samsung 14 nm.</b> The 32 Gb/s SerDes was checked only for 22FDX. A quote from the design service partner (DSP) is needed; since D-018 it must also run 25.78 Gb/s Ethernet, with 100G MAC / PCS / RS-FEC (task 79).",''')
# appendix D
R('''    return s


if __name__ == "__main__":''', '''    s += appendix_d()
    return s


def appendix_d():
    s = []
    s += SEC("D", "Drafts 0.3.6 to 0.3.9")
    s.append(P("Four drafts followed 0.3.5 on 11 and 12 December 2026. Details and commands are in isa/CHANGES_v0.3.6.md to "
               "CHANGES_v0.3.9.md and the decisions in DECISIONS.md (D-013 to D-018). Where this appendix and the older text "
               "differ, this appendix holds.", body))
    rows = [["Change", "Draft", "Decision / task"],
            ["GQA row padding PAD = 64 B on K/V, Q and O rows; conflict cycles 158,136 → 101,160", "0.3.6", "task 34"],
            ["Recurrent prefill factor measured on a streamed head: 13.7 / 11.9 / 11.0 at 256 / 512 / 1,024 tokens (fit 10.16 + 906 / T)", "0.3.6", "task 35"],
            ["FP4 weights for MX.LDW stored N × K (layout T), scale blocks along K; RTL cell 96.8 µm² (ASAP7)", "0.3.6", "D-013"],
            ["RTL: PE with FP8 and MXFP4 × 2, drain epilogue, tile SRAM with 32 banks", "0.3.6", "20a, 20c, 20d"],
            ["Bank conflicts arbitrated per cycle as rtl/xcry_sram.v (bank_arb = cycle); xcry_hpm7 counts port-cycles", "0.3.7", "tasks 40, 41, 47"],
            ["Streamed GDN heads keep K, Q, V, g, beta, O in a ring of 8 chunks; T = 2,048 runs", "0.3.7", "task 42"],
            ["Double rate only for MXFP4; NVFP4 at the FP8 rate, VQUANT.MX4 added", "0.3.7", "D-014"],
            ["Drain epilogue: basic lane per column + exp / 1/x shared by 32 lanes, 2 cycles per slow row (~67 mm² per D-48 die)", "0.3.7–0.3.8", "D-015, D-016"],
            ["epi_shared_cycles in xcrysim; attention prefill +5 %; xcc/fp4.py converts NVFP4 to MXFP4 (error 15.8 % vs 9.9 %)", "0.3.8", "tasks 46, 48, 65"],
            ["Drain port 128 B per array: FP32 row in 2 cycles", "0.3.8", "D-017"],
            ["RTL prototype of every unit and the chip, co-simulated against xcrysim; tileid with NTILES; BAR and SEM.SIGNAL.R in RTL", "0.3.8", "20b–20m, 68–76"],
            ["K1-link (isa/K1LINK.md): raw 32G and Ethernet 100GBASE-R framing, Go-Back-N, credits; no RoCEv2", "0.3.9", "D-018, 77, 78"],
            ["DMA.NET; CSRs xcry_netdst, xcry_node; other cards only through DMA.NET (RANGE otherwise)", "0.3.9", "D-018, 78"],
            ["xcrysim: card_chips, net_bytes_per_cycle 27, net_latency 300, net_switch_latency", "0.3.9", "78"],
            ["RTL rtl/xcry_k1link.v: Go-Back-N over a lossy channel, 400 frames each way, 0 errors at up to 15 % loss", "0.3.9", "80"]]
    s.append(tbl(rows, [CW - 4.4, 1.8, 2.6], fs=6.6))
    s.append(P("D.1 DMA.NET in the simulator (64 KB, one tile to one tile, isa/tests/test_v039.py)", h3))
    rows = [["Path", "Bandwidth (bytes per cycle)", "Latency (cycles, one way)", "Order complete"],
            ["Same card, raw chip link", "3 × 31", "450", "setup + bytes / 93 + 2 × 450"],
            ["Other card, Ethernet port", "27", "300", "setup + bytes / 27 + 2 × 300"],
            ["Other card through a switch", "27", "300 + 225", "setup + bytes / 27 + 2 × 525"]]
    s.append(tbl(rows, [4.6, 3.6, 3.6, CW - 11.8], ["l", "r", "r", "l"], fs=6.8))
    s.append(P("All values are estimates until the SerDes and Ethernet IP quote (task 79). The study behind D-018 is "
               "docs/eth_c2c/CRYODYNE_K1_Ethernet_C2C.pdf.", small))
    return s


if __name__ == "__main__":''')
R('os.path.join(HERE, "CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.5.pdf")', 'os.path.join(HERE, "CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.9.pdf")')
open(P + "build_v039.py", "w").write(s)
print("written", P + "build_v039.py")
