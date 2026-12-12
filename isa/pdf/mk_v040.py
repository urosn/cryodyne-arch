"""Make isa/pdf/build_v040.py from build_v039.py: version 0.4.0, CSRs xcry_isa / xcry_tprof, and appendix E
(version policy P-009: rules, tile profile T1 read from xcry.yaml, ILLEGAL coverage measured by the decoder).
Run: python3 isa/pdf/mk_v040.py && CRYODYNE_FONTS=<Inter> python3 isa/pdf/build_v040.py"""
import os

P = os.path.dirname(os.path.abspath(__file__)) + os.sep
s = open(P + "build_v039.py").read()


def R(a, b, cnt=1):
    global s
    assert s.count(a) == cnt, (a[:70], s.count(a))
    s = s.replace(a, b)


R('"""PDF: CRYODYNE K1 - Xcry instruction set, draft 0.3.9 (English, Swiss style). Made from build_v035.py by mk_v039.py.',
  '"""PDF: CRYODYNE K1 - Xcry instruction set, draft 0.4.0 (English, Swiss style). Made from build_v039.py by mk_v040.py.')
R('"Instruction set, draft 0.3.9", date="12 December 2026",\n                 version="Draft 0.3.9"',
  '"Instruction set, draft 0.4.0", date="12 December 2026",\n                 version="Draft 0.4.0"')
R('P("Draft 0.3.9 · execution model', 'P("Draft 0.4.0 · execution model')
R('["Document", "Draft 0.3.9 · 12 December 2026 · supersedes drafts 0.3.8 to 0.3 of 10–11 December 2026 and draft 0.2 of 9 December 2026. '
  'Sections 1–17 and appendices A–C are the text of draft 0.3.5 with the instruction tables, CSRs, FP4 rules and section 10 brought to 0.3.9; '
  'appendix D lists every change of drafts 0.3.6 to 0.3.9 and wins where the older text differs."]',
  '["Document", "Draft 0.4.0 · 12 December 2026 · supersedes drafts 0.3.9 to 0.3 of 10–12 December 2026 and draft 0.2 of 9 December 2026. '
  'Sections 1–17 and appendices A–C are the text of draft 0.3.5 brought to 0.3.9; appendix D lists the changes of drafts 0.3.6 to 0.3.9; '
  'appendix E is new in 0.4.0 (version policy P-009) and wins where the older text differs. The chip name K1-22rD-48 is kept in this '
  'draft; the target node is under review (14 nm likely, DECISIONS.md Q-008) and the name will follow the decision."]')
R('"isa/xcry.yaml (version 0.3.9) in github.com/urosn/cryodyne-arch; isa/K1LINK.md for the link layer"',
  '"isa/xcry.yaml (version 0.4.0) in github.com/urosn/cryodyne-arch; isa/K1LINK.md for the link layer; isa/XCRY_VERZIJE.md for the version policy"')
R('"xcrysim simulator, 108 tests, 8 example programs', '"xcrysim simulator, 118 tests (103 run here; 15 need RTL tools), 8 example programs')
R('''            ["xcry_node", "0x7CB", "0.3.9: node id of this chip in the K1-link network; read-only"],''',
  '''            ["xcry_node", "0x7CB", "0.3.9: node id of this chip in the K1-link network; read-only"],
            ["xcry_isa", "0x7CC", "0.4.0 (P-009): [7:0] minor, [15:8] major version, [31:16] optional-extension bits; read-only"],
            ["xcry_tprof", "0x7CD", "0.4.0 (P-009): tile-profile id (T1 = 1); read-only"],''')
R('''    s += appendix_d()
    return s
''', '''    s += appendix_d()
    s += appendix_e()
    return s


def appendix_e():
    """Version policy P-009 (isa/XCRY_VERZIJE.md). The tile profile and the ILLEGAL counts are read and measured here."""
    from xcrysim import isa_def
    y, table = isa_def.load()
    s = []
    s.append(PageBreak())
    s += SEC("E", "Draft 0.4.0: version policy")
    s.append(P("A kernel body compiled ahead of time for one tile must keep working on every later K1 chip with the same tile, "
               "while the tile count, the chip count and the card change. Draft 0.4.0 starts the policy that makes this "
               "possible (DECISIONS.md P-009; the model package is question Q-025: ahead of time up to the tile, compiled at "
               "load time above it). Two things carry a version: the ISA and the tile profile.", body))
    s.append(P("E.1 Rules", h3))
    rows = [["Rule", "Text"],
            ["P1 numbers", "MAJOR.MINOR. All 0.x drafts may change without limit, recorded in CHANGES files."],
            ["P2 freeze", "Xcry 1.0 and profile T1 freeze at the RTL freeze of the first chip; 0.9 is the candidate for FPGA and MPW."],
            ["P3 frozen in 1.x", "Encodings and meaning of every 1.0 instruction; numeric results bit for bit (xcrysim is the reference); "
                                 "CSR addresses, descriptor format, ordering and visibility rules; behaviour of unknown words."],
            ["P4 not ISA", "Latencies and every timing value, tile and chip count, clock, counter values. Code that is correct only "
                           "because of timing is not correct: correctness may rest only on semaphores, barriers and FENCE."],
            ["P5 extensions", "Inside 1.x nothing changes or goes away; new instructions only as named optional extensions "
                              "(Xcry_Z*), in free codes of custom-0..2 and then custom-3, which stays reserved for them."],
            ["P6 ILLEGAL", "Every word in custom-0..3 that is not assigned traps ILLEGAL on every revision; never anything else."],
            ["P7 discovery", "xcry_isa and xcry_tprof (read-only). The driver checks them once when it loads a model package."],
            ["P8 deprecation", "A deprecated instruction works to the end of its major version; removal only in a new major."],
            ["P9 new profile", "A new tile (T2) is a new profile, not a new ISA: kernel bodies are recompiled from the "
                               "intermediate form; packages carry precompiled bodies for known profiles."],
            ["P10 conformance", "isa/tests becomes the conformance suite: a chip carries the mark Xcry 1.x, T1 only if it "
                                "matches xcrysim bit for bit."]]
    s.append(tbl(rows, [3.2, CW - 3.2], fs=6.8))
    s.append(P("E.2 xcry_isa", h3))
    v = isa_def.isa_csr_value(y)
    s.append(P(f"[7:0] minor, [15:8] major, [31:16] one bit per optional extension. Draft {y['version']} reads "
               f"0x{v:08X} (version {y['version'].rsplit('.', 1)[0]}, no extensions; the extensions section is empty until 1.0). "
               "Writing xcry_isa or xcry_tprof traps ILLEGAL.", body))
    s.append(P("E.3 Tile profile T1 (tile_profile in xcry.yaml)", h3))
    t1 = y["tile_profile"]["T1"]
    names = {"chips": "Chips", "core": "Core", "mx_arrays": "Systolic arrays", "mx_rows": "Array rows",
             "mx_cols": "Array columns", "mx_weight_rows": "Weight rows (FP4 × 2)", "acc_per_array": "Accumulators per array",
             "acc_rows": "Accumulator rows", "acc_cols": "Accumulator columns", "sram_bytes": "Tile SRAM (bytes)",
             "sram_banks": "SRAM banks", "sram_bank_bytes": "Bank size (bytes)", "sram_interleave": "Bank interleave (bytes)",
             "xregs": "x registers", "fregs": "f registers", "vregs": "v registers", "vreg_elems": "FP32 elements per v register",
             "td_regs": "Tensor descriptors", "semaphores": "Semaphores", "semaphores_w": "Semaphores reachable by w="}
    rows = [["Parameter", "T1 (xcry_tprof = %d)" % t1["id"]]]
    rows += [[names.get(k, k), f"{val:,}" if isinstance(val, int) else str(val)] for k, val in t1.items() if k != "id"]
    s.append(tbl(rows, [6.0, CW - 6.0], ["l", "r"], fs=6.8))
    s.append(P("Not in the profile: tile count (D-48: 24, D-64: 32), chip count, NoC, DRAM (resolved at load time), "
               "VPU lane count and all latencies (timing). isa/tests/test_v040.py checks every value against xcrysim.", small))
    s.append(P("E.4 Unassigned words (measured)", h3))
    used = {}
    for d in table.values():
        used.setdefault((d.opcode, d.funct3), {})[d.code] = d.fmt
    width = {"A": 3, "R": 7, "I": 4}
    rows = [["Space", "funct3", "Format", "Assigned", "Free codes"]]
    free_total, empty = 0, 0
    for sp, opc in y["opcodes"].items():
        for f3 in range(8):
            cls = used.get((opc, f3))
            if not cls:
                empty += 1
                continue
            fmt = next(iter(cls.values()))
            free = (1 << width[fmt]) - len(cls)
            free_total += free
            rows.append([sp, str(f3), fmt, str(len(cls)), str(free)])
    s.append(tbl(rows, [3.0, 2.0, 2.0, 3.0, CW - 10.0], ["l", "r", "l", "r", "r"], fs=6.8))
    s.append(P(f"{free_total} free codes in the used classes and {empty} empty classes (all eight of custom-3 among them). "
               "The decoder rejects every one; xcrysim runs each through the assembler directive .insn and takes a precise "
               "ILLEGAL trap with xcry_epc at the word. .insn of an assigned word gives exactly the instruction of its mnemonic.",
               body))
    s.append(P("Open before 1.0: whether non-zero bits in fields an instruction does not use (for example rs1 of SEM.SIGNAL) "
               "trap ILLEGAL or are ignored. The decoder ignores them today; the RTL decoder must follow the same rule.", small))
    return s
''')
R('os.path.join(HERE, "CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.9.pdf")', 'os.path.join(HERE, "CRYODYNE_K1-22rD-48_Xcry_ISA_v0.4.0.pdf")')
open(P + "build_v040.py", "w").write(s)
print("written", P + "build_v040.py")
