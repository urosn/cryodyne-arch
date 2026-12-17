"""Tests for Xcry 0.4.0: version policy P-009 (isa/XCRY_VERZIJE.md).

1. xcry_isa / xcry_tprof: values and read-only (P7).
2. Tile profile T1 in xcry.yaml matches the simulator (one source for compiler, simulator and reference).
3. Every unassigned word in custom-0..3 is ILLEGAL: in the decoder and, executed through `.insn`, in the simulator (P6).
4. `.insn` of an assigned word gives the same instruction as the mnemonic.
"""
import os
import random
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import xcrysim as X  # noqa: E402
from xcrysim import isa_def, machine as M  # noqa: E402

Y, TABLE = isa_def.load()
T1 = Y["tile_profile"]["T1"]
WIDTH = {"A": (31, 29), "R": (31, 25), "I": (31, 28)}


def prog(lines):
    return X.assemble("\n".join("    " + x for x in lines) + "\n")


def run1(lines, traps=True):
    ch = X.Chip([prog(lines)], traps=traps)
    ch.run()
    return ch, ch.tiles[0]


# ---------------------------------------------------------------- 1. CSR
def test_version_and_csr_values():
    assert Y["version"] in ("0.4.0", "0.4.1", "0.4.2", "0.4.3", "0.4.4", "0.4.5")   # 0.4.1: VABS, RV32M high multiplies (CHANGES_v0.4.1.md)
    assert M.ISA_CSR == 0x0004               # major 0, minor 4, no extensions (0.4.3: value of rev D, test_v043.py)
    assert M.TPROF_CSR == 1 == T1["id"]
    _, tl = run1(["csrr t0, xcry_isa", "csrr t1, xcry_tprof", "csrr t2, 0x7cc", "wfi"])
    assert tl.trap is None
    assert tl.xr(5) == 0x0004 and tl.xr(6) == 1 and tl.xr(7) == 0x0004


def test_isa_csrs_are_read_only():
    for csr in ("xcry_isa", "xcry_tprof"):
        ch, tl = run1(["li t0, 0xff", f"csrw {csr}, t0", "wfi"])
        assert tl.trap is not None and tl.trap["name"] == "ILLEGAL", csr
        assert tl.csr["xcry_trap"] & 0xFF == M.TRAPS["ILLEGAL"]


def test_extension_bits_go_to_upper_half():
    y = dict(Y, extensions={"Xcry_Zsparse": {"bit": 0}, "Xcry_Zlexi": {"bit": 3}})
    assert isa_def.isa_csr_value(y) == 0x0004 | (1 | 8) << 16


# ---------------------------------------------------------------- 2. profil polja T1
def test_tile_profile_t1_matches_simulator():
    ch = X.Chip([prog(["wfi"])])
    tl = ch.tiles[0]
    assert T1["sram_bytes"] == M.SRAM_SIZE == len(ch.mem.sram[0])
    assert T1["sram_banks"] * T1["sram_bank_bytes"] == T1["sram_bytes"]
    assert T1["sram_banks"] == ch.T.get("sram_banks", 32)
    assert T1["td_regs"] == len(tl.td)
    assert T1["semaphores"] == len(tl.sem)
    assert tl.v.shape == (T1["vregs"], T1["vreg_elems"])
    assert len(tl.f) == T1["fregs"]
    assert len(tl.mx) == T1["mx_arrays"]
    for mx in tl.mx:
        assert len(mx["acc"]) == T1["acc_per_array"]
        assert mx["acc"][0].shape == (T1["acc_rows"], T1["acc_cols"])
        assert mx["active"].shape == (T1["mx_weight_rows"], T1["mx_cols"])
    fw = Y["formats"]["A"]["fields"]["w"]
    assert 1 << (fw[0] - fw[1] + 1) == T1["semaphores_w"]


# ---------------------------------------------------------------- 3. ILLEGAL
def _unassigned_words():
    """One word per unassigned (opcode, funct3, code) of a used class, and two words per empty class."""
    used = {}
    for d in TABLE.values():
        used.setdefault((d.opcode, d.funct3), {})[d.code] = d.fmt
    rng = random.Random(4)
    out = []
    for opc in Y["opcodes"].values():
        for f3 in range(8):
            cls = used.get((opc, f3))
            if not cls:
                for body in (0, 0x1FFFFFF):
                    out.append(body << 7 & 0xFFFF8F80 | f3 << 12 | opc)
                continue
            fmt = next(iter(cls.values()))
            hi, lo = WIDTH[fmt]
            for code in range(1 << (hi - lo + 1)):
                if code in cls:
                    continue
                rest = rng.getrandbits(32) & ~((1 << (hi + 1)) - (1 << lo)) & ~0x707F
                out.append(rest | code << lo | f3 << 12 | opc)
    return out


def test_decoder_rejects_every_unassigned_word():
    words = _unassigned_words()
    assert len(words) == 383 + 2 * 22       # 0.4.1: 389 free codes (VABS took one); 0.4.3: 385 (VHIST, VCMPRS, STU.DSCALE, STU.GDN.V); 0.4.4: 384 (DMA.ROPE); 0.4.5: 383 (DMA.ROPE2); 22 empty classes
    for w in words:
        assert not isa_def.is_assigned(w, TABLE), hex(w)


def test_every_assigned_code_decodes():
    for d in TABLE.values():
        w = isa_def.encode(d, {})
        dd, _ = isa_def.decode(w, TABLE)
        assert dd.name == d.name


def test_simulator_traps_illegal_on_every_unassigned_word():
    for w in _unassigned_words():
        _, tl = run1([f".insn {w:#x}", "li t0, 1", "wfi"])
        assert tl.trap is not None and tl.trap["name"] == "ILLEGAL", hex(w)
        assert tl.csr["xcry_epc"] == 0                    # precise: the PC of the bad word
        assert tl.xr(5) == 0                              # nothing after it ran


def test_illegal_without_traps_is_an_error():
    try:
        run1([".insn 0x0000707b", "wfi"], traps=False)
    except X.SimError as e:
        assert "ILLEGAL" in str(e)
    else:
        raise AssertionError("expected SimError")


def test_insn_only_in_custom_space():
    try:
        prog([".insn 0x00000013"])       # addi x0, x0, 0 (OP-IMM): not decoded by .insn
    except X.AsmError:
        pass
    else:
        raise AssertionError("expected AsmError")


# ---------------------------------------------------------------- 4. .insn = mnemonic
def test_insn_matches_mnemonic():
    src = ["li t0, 7", "TD.SET td3, t0, rows", "li t1, 5", "SEM.SIGNAL sem2" if "SEM.SIGNAL" in TABLE else "nop", "wfi"]
    p_mn, _ = prog(src)
    p_raw, _ = prog([f".insn {i.word:#x}" if i.xcry else i.text for i in p_mn])
    for a, b in zip(p_mn, p_raw):
        assert a.op == b.op
        if a.xcry:
            assert a.word == b.word and a.args == b.args
    _, t1 = run1(src)
    _, t2 = run1([f".insn {i.word:#x}" if i.xcry else i.text for i in p_mn])
    assert t1.td[3].rows == t2.td[3].rows == 7
    assert t1.sem == t2.sem
