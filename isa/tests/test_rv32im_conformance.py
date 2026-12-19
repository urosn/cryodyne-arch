"""0.4.1 (16. dec 2026): usaglasenost jezgra sa RV32IM, po uzoru na riscv-arch-test.

Ista petlja nad tabelom operanada (granicni slucajevi + nasumicni) racuna svih 18 R-tipova RV32I i RV32M i upisuje
rezultate u SRAM. Proverava se:
  1. xcrysim prema zlatnom modelu po specifikaciji RISC-V (deljenje nulom, INT_MIN / -1, gornja polovina proizvoda);
  2. RTL cipa (xcry_core.v, Icarus Verilog) prema xcrysim-u, ista masinska rec (rtl/cosim_units.chip_case);
  3. VABS u xcrysim-u i u RTL-u VPU-a (rtl/cosim_units.vpu_case).
Zvanicni riscv-arch-test jos ne moze da se pokrene: xcrysim ne izvrsava binarni kod, a podskup RV32I nema sve
instrukcije (vidi test_known_rv32i_gaps).
"""
import os
import shutil
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "rtl"))
import xcrysim as X                     # noqa: E402
from xcrysim import fp                   # noqa: E402

M32 = 0xFFFFFFFF
EDGE = [0, 1, 2, 3, 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0x7FFFFFFF, 0x80000000, 0x80000001,
        0x0000FFFF, 0xFFFF0000, 0x55555555, 0xAAAAAAAA, 31, 32, 33]
OPS = ["add", "sub", "sll", "slt", "sltu", "xor", "srl", "sra", "or", "and",
       "mul", "mulh", "mulhsu", "mulhu", "div", "divu", "rem", "remu"]


def s32(x):
    x &= M32
    return x - (1 << 32) if x >> 31 else x


def golden(op, a, b):
    """RISC-V ISA, sveska I, poglavlja 2 i 13 (M)."""
    sa, sb = s32(a), s32(b)
    if op == "div":
        if b == 0:
            return M32
        if sa == -2 ** 31 and sb == -1:
            return a
        q = abs(sa) // abs(sb)
        return (q if (sa < 0) == (sb < 0) else -q) & M32
    if op == "rem":
        if b == 0:
            return a
        if sa == -2 ** 31 and sb == -1:
            return 0
        r = abs(sa) % abs(sb)
        return (-r if sa < 0 else r) & M32
    return {"add": sa + sb, "sub": sa - sb, "sll": a << (b & 31), "slt": int(sa < sb), "sltu": int(a < b),
            "xor": a ^ b, "srl": a >> (b & 31), "sra": sa >> (b & 31), "or": a | b, "and": a & b,
            "mul": sa * sb, "mulh": (sa * sb) >> 32, "mulhsu": (sa * b) >> 32, "mulhu": (a * b) >> 32,
            "divu": a // b if b else M32, "remu": a % b if b else a}[op] & M32


RTL_EDGE = [0, 1, 0xFFFFFFFF, 0xFFFFFFFE, 0x7FFFFFFF, 0x80000000, 0x80000001, 0xFFFF0000, 0x55555555]


def pairs(nrand=0, seed=11, vals=None):
    vals = list(EDGE if vals is None else vals)
    rng = np.random.default_rng(seed)
    vals += [int(x) for x in rng.integers(0, 1 << 32, nrand, dtype=np.uint64)]
    return [(a, b) for a in vals for b in vals]


TAB, OUT = 0x1000, 0x20000


def program(n):
    L = [f"li s0, {TAB}", f"li s1, {OUT}", f"li s2, {n}", "loop:", "lw t0, 0(s0)", "lw t1, 4(s0)"]
    for k, op in enumerate(OPS):
        L += [f"{op} t2, t0, t1", f"sw t2, {4 * k}(s1)"]
    L += ["addi s0, s0, 8", f"addi s1, s1, {4 * len(OPS)}", "addi s2, s2, -1", "bnez s2, loop", "wfi"]
    return "\n".join(L) + "\n"


def _setup(pr):
    tab = np.array([v for ab in pr for v in ab], np.uint32).tobytes()

    def setup(ch):
        ch.mem.sram[0][TAB:TAB + len(tab)] = tab
    return setup


def test_xcrysim_matches_riscv_spec():
    pr = pairs(nrand=15)
    ch = X.Chip([X.assemble(program(len(pr)))])
    _setup(pr)(ch)
    ch.run()
    got = np.frombuffer(bytes(ch.mem.sram[0][OUT:OUT + 4 * len(OPS) * len(pr)]), np.uint32).reshape(len(pr), -1)
    bad = [(op, hex(a), hex(b), hex(int(got[i, k])), hex(golden(op, a, b)))
           for i, (a, b) in enumerate(pr) for k, op in enumerate(OPS) if int(got[i, k]) != golden(op, a, b)]
    assert not bad, bad[:10]


@pytest.mark.skipif(shutil.which("iverilog") is None or not os.environ.get("XCRY_SLOW"),
                    reason="RTL celog cipa: treba Icarus Verilog i XCRY_SLOW=1 (~2,5 min)")
def test_rtl_core_matches_xcrysim():
    import cosim_units as CU
    pr = pairs(vals=RTL_EDGE)                        # 9 x 9 = 81 par (RTL cipa je spor; svih 17 x 17 traje ~8 min)
    r = CU.chip_case("RV32IM usaglasenost", {0: program(len(pr))}, _setup(pr), maxc=400000)
    assert not r["notes"], r["notes"]
    assert r["sram_changed_bytes"] > 0
    assert r["sram_diff_bytes"] == 0, CU._chip_diff[:5]


def test_vabs_clears_sign_bit():
    src = "li t0, 64\nVSETVL t1, t0\nli t1, 0\nVLD v1, td0, t1\nVABS v2, v1\nVST v2, td1, t1\nwfi"
    ch = X.Chip([X.assemble(src)])
    x = np.array([-0.0, 0.0, -1.5, 2.5, -np.inf, np.inf, np.nan, -3e-41] + [-1.0] * 56, np.float32)
    x[6] = np.frombuffer(np.uint32(0xFFC00001).tobytes(), np.float32)[0]       # -NaN sa korisnim bitovima
    ch.mem.sram[0][0:256] = x.tobytes()
    from xcrysim.machine import Desc
    ch.tiles[0].td[0] = Desc(0, 1, 64, 256, fp.FP32)
    ch.tiles[0].td[1] = Desc(0x400, 1, 64, 256, fp.FP32)
    ch.run()
    y = np.frombuffer(bytes(ch.mem.sram[0][0x400:0x500]), np.uint32)
    assert np.array_equal(y, x.view(np.uint32) & 0x7FFFFFFF)


@pytest.mark.skipif(shutil.which("iverilog") is None, reason="RTL: treba Icarus Verilog")
def test_rtl_vpu_with_vabs_matches_xcrysim():
    import cosim_units as CU
    rep = CU.vpu_case()
    # 0x3100-0x31FF je red sa VGELU (v19): priblizna funkcija, RTL i xcrysim se tu razlikuju i bez VABS-a
    assert set(rep["sram_diff_lines"]) <= {"0x3100", "0x3140", "0x3180", "0x31c0"}, rep["sram_diff_lines"]
    assert not rep["scalar_diffs"], rep["scalar_diffs"][:5]
    exact = {f"v{k}" for k in (4, 5, 6, 8, 9, 10, 11, 12, 13, 20, 21)}          # bez transcendentnih funkcija
    assert not (exact & set(rep["vreg_diffs"])), rep["vreg_diffs"]


def test_rv32i_previous_gaps_now_assemble():
    """0.4.2: instrukcije koje su do 0.4.1 nedostajale (Q-031) sada postoje u asembleru i enkoderu."""
    import xcry_enc
    src = ("sltiu t0, t1, 5\nlb t0, 0(t1)\nlh t0, 0(t1)\nlbu t0, 0(t1)\nlhu t0, 0(t1)\nsb t0, 0(t1)\n"
           "sh t0, 0(t1)\nauipc t0, 1\njal ra, end\njalr t0, 0(t1)\nfence\necall\nebreak\nret\nend:\nwfi")
    prog = X.assemble(src)[0]
    words, _ = xcry_enc.encode(prog)
    assert words[11] == 0x00000073 and words[12] == 0x00100073 and words[10] == 0x0FF0000F


# ------------------------------------------------------------------ 0.4.2: ostatak RV32I
LS_SRC = """
    li s0, 0x3000
    li t0, 0x8180FF7F
    sw t0, 0(s0)
    lb t1, 0(s0)
    sw t1, 0x100(s0)
    lb t1, 1(s0)
    sw t1, 0x104(s0)
    lbu t1, 3(s0)
    sw t1, 0x108(s0)
    lh t1, 2(s0)
    sw t1, 0x10C(s0)
    lhu t1, 2(s0)
    sw t1, 0x110(s0)
    lh t1, 0(s0)
    sw t1, 0x114(s0)
    li t2, 0x12345678
    sb t2, 4(s0)
    sb t2, 6(s0)
    sh t2, 8(s0)
    sh t2, 14(s0)
    li t3, -7
    sltiu t4, t3, -1
    sw t4, 0x118(s0)
    sltiu t4, t3, 5
    sw t4, 0x11C(s0)
    sltiu t4, zero, 1
    sw t4, 0x120(s0)
    fence
    auipc t5, 2
    sw t5, 0x124(s0)
    jal ra, f1
    sw a0, 0x128(s0)
    sw ra, 0x12C(s0)
    la_x:
    auipc t6, 0
    addi t6, t6, 16
    jalr s1, 0(t6)
    li a1, 111
    li a1, 222
    sw a1, 0x130(s0)
    sw s1, 0x134(s0)
    wfi
f1:
    li a0, 77
    ret
"""


def _ls_run():
    ch = X.Chip([X.assemble(LS_SRC)])
    ch.run()
    m = ch.mem.sram[0]
    w = lambda o: int.from_bytes(bytes(m[0x3000 + o:0x3004 + o]), "little")
    return ch, w


def test_loads_stores_sltiu_jumps_match_spec():
    import xcry_enc
    ch, w = _ls_run()
    assert w(0x100) == 0x7F and w(0x104) == 0xFFFFFFFF and w(0x108) == 0x81
    assert w(0x10C) == 0xFFFF8180 and w(0x110) == 0x8180 and w(0x114) == 0xFFFFFF7F
    assert bytes(ch.mem.sram[0][0x3004:0x3010]) == bytes([0x78, 0, 0x78, 0, 0x78, 0x56, 0, 0, 0, 0, 0x78, 0x56])
    assert w(0x118) == 1 and w(0x11C) == 0 and w(0x120) == 1      # -7 < 0xFFFFFFFF neoznaceno; -7 > 5 neoznaceno
    prog = ch.tiles[0].prog
    _, amap = xcry_enc.encode(prog)
    k_auipc = next(k for k, ins in enumerate(prog) if ins.op == "auipc")
    assert w(0x124) == amap[k_auipc] + 0x2000
    assert w(0x128) == 77
    k_jal = next(k for k, ins in enumerate(prog) if ins.op == "jal")
    assert w(0x12C) == amap[k_jal + 1]
    assert w(0x130) == 222                                          # jalr preskace "li a1, 111"
    k_jalr = next(k for k, ins in enumerate(prog) if ins.op == "jalr" and ins.args["rd"] != 0)
    assert w(0x134) == amap[k_jalr + 1]


def test_misaligned_and_ecall_trap():
    for src, code in (("li t0, 0x1001\nlh t1, 0(t0)\nwfi", 0x04), ("li t0, 0x1002\nsw t1, 0(t0)\nwfi", 0x04),
                      ("ecall\nwfi", 0x0B), ("ebreak\nwfi", 0x0C)):
        ch = X.Chip([X.assemble(src)], traps=True)
        ch.run()
        assert ch.tiles[0].trap and ch.tiles[0].trap["code"] == code, (src, ch.tiles[0].trap)


@pytest.mark.skipif(shutil.which("iverilog") is None or not os.environ.get("XCRY_SLOW"),
                    reason="RTL celog cipa: treba Icarus Verilog i XCRY_SLOW=1")
def test_rtl_loads_stores_jumps_match_xcrysim():
    import cosim_units as CU
    r = CU.chip_case("RV32I ostatak", {0: LS_SRC}, lambda ch: None, maxc=100000)
    assert not r["notes"], r["notes"]
    assert r["sram_changed_bytes"] > 0
    assert r["sram_diff_bytes"] == 0, CU._chip_diff[:5]


@pytest.mark.skipif(shutil.which("iverilog") is None or not os.environ.get("XCRY_SLOW"),
                    reason="RTL celog cipa: treba Icarus Verilog i XCRY_SLOW=1")
def test_rtl_trap_codes_and_issue_pc():
    """ECALL (0x0B), neporavnat lh (ALIGN 0x04) i nedodeljen funct7 VPU-a (ILLEGAL 0x01, ranije SHAPE): kod i PC
    instrukcije koja je izazvala izuzetak (ranije je RTL javljao PC + 4)."""
    import cosim_units as CU
    w = (7 << 25) | (2 << 20) | (1 << 15) | (3 << 7) | 0x2B
    # chip_case(traps=True) turns xcrysim traps on and returns both sides' traps (the old functools.partial on
    # X.Chip was overridden by chip_case's explicit traps=False, so xcrysim raised on the ecall)
    for src, code, note in (("    li t0, 5\n    ecall\n    wfi\n", 0x0B, "TRAP tile 0 code 0b pc 4"),
                            ("    li t0, 0x1001\n    lh t1, 0(t0)\n    wfi\n", 0x04, "TRAP tile 0 code 04 pc 8"),
                            (f"    .insn 0x{w:08x}\n    wfi\n", 0x01, "TRAP tile 0 code 01 pc 0")):
        r = CU.chip_case("trap", {0: src}, lambda ch: None, maxc=20000, traps=True)
        assert note in r["notes"], r["notes"]
        assert r["sim_traps"] == r["rtl_traps"] == [(0, code)], (r["sim_traps"], r["rtl_traps"])
