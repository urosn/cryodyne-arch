"""Tests for Xcry 0.4.4: Xcry_Zkvrot (P-012, Q-027) in chip revision E (K1-14rE-96).

1. Revisions and xcry_isa: rev E has bit 3 (Xcry_Zkvrot), rev D still has no extensions.
2. DMA.ROPE against a numpy reference (rotate-half within the first R columns, position per row, FP32 arithmetic):
   full and partial rotation (p-RoPE), BF16 and FP32 tables, FP8 / BF16 / FP32 keys, from LPDDR5X and from SRAM.
3. DMA.ROPE agrees with the RoPE that examples/field_decode.py computes on the VPU path (V2).
4. Traps: shape, range, layout and types; nothing is written when it traps.
5. Timing: the rotation lanes (kvrot_pairs_per_cycle) limit a stream that is faster than they are (estimate).
The ILLEGAL trap on rev D is in test_v043.py (EXT_LINES).
"""
import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import xcrysim as X  # noqa: E402
from xcrysim import fp, isa_def  # noqa: E402
from xcrysim.machine import Desc  # noqa: E402

Y, TABLE = isa_def.load()
rng = np.random.default_rng(44)
SRC, POS, CS, DST = 0x10000, 0x8000, 0x40000, 0x20000


def chip(lines, rev="E", traps=True, timing=None):
    src = "\n".join("    " + x for x in lines) + "\n"
    return X.Chip([X.assemble(src)], traps=traps, rev=rev, timing=timing)


def table(npos, R, theta=10000.0):
    """cos / sin table, row p = [cos_0 .. cos_{h-1}, sin_0 .. sin_{h-1}] (standard RoPE frequencies)."""
    h = R // 2
    ang = np.arange(npos)[:, None] * theta ** (-np.arange(h) / h)[None, :]
    return np.concatenate([np.cos(ang), np.sin(ang)], 1).astype(np.float32)


def rope_ref(x, cs, pos, R):
    h = R // 2
    x = x.astype(np.float32)
    c, s = cs[pos, :h], cs[pos, h:]
    y = x.copy()
    y[:, :h] = (x[:, :h] * c).astype(np.float32) - (x[:, h:R] * s).astype(np.float32)
    y[:, h:R] = (x[:, h:R] * c).astype(np.float32) + (x[:, :h] * s).astype(np.float32)
    return y


def rope_chip(n, D, R, dt_src, dt_dst, dt_cs=fp.BF16, npos=1072, src_base=None, pos=None, timing=None):
    src_base = X.DRAM_BASE if src_base is None else src_base
    ch = chip(["DMA.ROPE td4, td0, s=1", "SEM.WAIT sem1", "wfi"], timing=timing)
    t = ch.tiles[0]
    eb_s, eb_d, eb_c = (fp.elem_bytes(d) for d in (dt_src, dt_dst, dt_cs))
    K = fp.round_to(rng.standard_normal((n, D)), dt_src)
    cs = fp.round_to(table(npos, R), dt_cs)
    pos = rng.integers(0, npos, n).astype(np.uint32) if pos is None else np.asarray(pos, np.uint32)
    t.td[0] = Desc(src_base, n, D, int(D * eb_s), dt_src)
    t.td[1] = Desc(POS, 1, n, 4 * n, fp.U32)
    t.td[2] = Desc(CS, npos, R, int(R * eb_c), dt_cs)
    t.td[4] = Desc(DST, n, D, int(D * eb_d), dt_dst)
    ch.mem.write(t.td[0], 0, K)
    ch.mem.put(POS, pos.tobytes())
    ch.mem.write(t.td[2], 0, cs)
    return ch, K, cs, pos


# ---------------------------------------------------------------- 1. revisions and xcry_isa
def test_version_and_rev_e_has_zkvrot():
    assert Y["version"] in ("0.4.4", "0.4.5")   # 0.4.5: DMA.ROPE2 (test_v045.py)
    assert Y["extensions"]["Xcry_Zkvrot"]["bit"] == 3
    assert "Xcry_Zkvrot" in isa_def.revision_extensions(Y, "E")
    assert "Xcry_Zkvrot" not in isa_def.revision_extensions(Y, "D")
    assert isa_def.isa_csr_value(Y, "E") == 0x000F_0004
    assert isa_def.isa_csr_value(Y, "D") == 0x0000_0004
    d = TABLE["DMA.ROPE"]
    assert (d.opcode, d.funct3, d.code, d.fmt, d.unit, d.ext) == (0x0B, 1, 4, "A", "DMA", "Xcry_Zkvrot")


# ---------------------------------------------------------------- 2. against numpy
@pytest.mark.parametrize("D,R,dt_src,dt_dst,dt_cs", [
    (128, 128, fp.FP8E4M3, fp.BF16, fp.BF16),     # full RoPE, FP8 keys from LPDDR5X
    (512, 128, fp.FP8E4M3, fp.FP8E4M3, fp.BF16),  # p-RoPE 0.25 (Gemma 4 E2B global layers), stays FP8
    (128, 64, fp.BF16, fp.FP32, fp.FP32),         # half the head, FP32 table
    (64, 64, fp.FP32, fp.FP32, fp.FP32),
])
def test_dma_rope_matches_reference(D, R, dt_src, dt_dst, dt_cs):
    ch, K, cs, pos = rope_chip(64, D, R, dt_src, dt_dst, dt_cs)
    ch.run()
    t = ch.tiles[0]
    assert t.trap is None
    got = ch.mem.read(t.td[4], 0)
    ref = fp.round_to(rope_ref(K, cs, pos, R), dt_dst)
    assert np.array_equal(got, ref)
    assert np.array_equal(got[:, R:], fp.round_to(K[:, R:], dt_dst))      # columns past R are only converted


def test_dma_rope_position_zero_is_identity_and_works_from_sram():
    ch, K, cs, pos = rope_chip(16, 64, 64, fp.FP32, fp.FP32, fp.FP32, src_base=SRC, pos=np.zeros(16))
    ch.run()
    assert np.array_equal(ch.mem.read(ch.tiles[0].td[4], 0), K)          # cos 0 = 1, sin 0 = 0


def test_dma_rope_keeps_norm_of_each_pair():
    ch, K, cs, pos = rope_chip(32, 128, 128, fp.FP32, fp.FP32, fp.FP32)
    ch.run()
    Yk = ch.mem.read(ch.tiles[0].td[4], 0).astype(np.float64)
    h = 64
    assert np.allclose(Yk[:, :h] ** 2 + Yk[:, h:] ** 2, K[:, :h].astype(np.float64) ** 2 + K[:, h:] ** 2, rtol=1e-5)


# ---------------------------------------------------------------- 3. same RoPE as examples/field_decode.py
def test_dma_rope_agrees_with_field_decode_rope():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "examples"))
    import field_decode as FD
    R = FD.ROT_FIX
    ch, K, cs, pos = rope_chip(64, 512, R, fp.FP8E4M3, fp.FP32, fp.FP32, npos=FD.FRAME)
    ch.run()
    got = ch.mem.read(ch.tiles[0].td[4], 0)
    h = R // 2
    ref = FD._rope(K, cs[pos, :h], cs[pos, h:])
    assert np.array_equal(got, ref.astype(np.float32))


# ---------------------------------------------------------------- 4. traps
def _trap(ch):
    ch.run()
    t = ch.tiles[0]
    assert t.trap is not None
    assert ch.mem.read(t.td[4], 0).any() == False       # noqa: E712  nothing written
    return t.trap["name"]


def test_position_past_table_traps_range():
    ch, *_ = rope_chip(8, 64, 64, fp.FP32, fp.FP32, npos=100, pos=[0, 1, 2, 3, 4, 5, 6, 100])
    assert _trap(ch) == "RANGE"


@pytest.mark.parametrize("R", [63, 128])
def test_bad_rotation_width_traps_shape(R):
    ch, *_ = rope_chip(8, 64, 64, fp.FP32, fp.FP32)
    t = ch.tiles[0]
    t.td[2] = Desc(CS, 1072, R, 4 * R, fp.FP32)
    assert _trap(ch) == "SHAPE"


def test_position_count_must_match_rows():
    ch, *_ = rope_chip(8, 64, 64, fp.FP32, fp.FP32)
    ch.tiles[0].td[1] = Desc(POS, 1, 7, 28, fp.U32)
    assert _trap(ch) == "SHAPE"


@pytest.mark.parametrize("what", ["layout", "shape", "pos_dt", "cs_dt"])
def test_illegal_operands(what):
    ch, *_ = rope_chip(8, 64, 64, fp.FP32, fp.FP32)
    t = ch.tiles[0]
    if what == "layout":
        t.td[0].layout = 1
    elif what == "shape":
        t.td[4] = Desc(DST, 4, 64, 256, fp.FP32)
    elif what == "pos_dt":
        t.td[1] = Desc(POS, 1, 8, 32, fp.FP32)
    else:
        t.td[2] = Desc(CS, 1072, 64, 64, fp.FP8E4M3)
    ch.run()
    assert t.trap is not None and t.trap["name"] == "ILLEGAL"


def test_td_src_must_leave_room_for_two_more_descriptors():
    with pytest.raises(X.SimError, match="td0..td5"):
        chip(["DMA.ROPE td0, td6, s=1", "SEM.WAIT sem1", "wfi"], traps=False).run()


# ---------------------------------------------------------------- 5. timing
EQ2 = dict(kvrot_model="eq2")      # task 85: these tests check the terms of equation (2); eq3 (the default) in test_rope_model.py


def _cycles(op, n, D, R, dt, base, timing=EQ2):
    ch, *_ = rope_chip(n, D, R, dt, dt, src_base=base, timing=timing)
    if op == "DMA.2D":
        ch = chip(["DMA.2D td4, td0, s=1", "SEM.WAIT sem1", "wfi"], timing=timing)
        ch.tiles[0].td[0] = Desc(base, n, D, int(D * fp.elem_bytes(dt)), dt)
        ch.tiles[0].td[4] = Desc(DST, n, D, int(D * fp.elem_bytes(dt)), dt)
    return ch.run()


def test_rotation_lanes_limit_a_fast_stream():
    T = X.machine.DEFAULT_TIMING if hasattr(X.machine, "DEFAULT_TIMING") else Y["timing"]
    lanes = T["kvrot_pairs_per_cycle"]
    # FP8, whole head rotated, from SRAM (64 B per cycle = 32 pairs): the lanes take longer than the bytes
    n, D = 64, 128
    d2 = _cycles("DMA.2D", n, D, D, fp.FP8E4M3, SRC)
    dr = _cycles("DMA.ROPE", n, D, D, fp.FP8E4M3, SRC)
    assert dr - d2 == math.ceil(n * D / 2 / lanes) - math.ceil(n * D / T["sram_bytes_per_cycle"])
    # p-RoPE 0.25 of a D = 512 head: 16 pairs per row, the bytes take longer, no extra cycles
    d2 = _cycles("DMA.2D", n, 512, 128, fp.FP8E4M3, SRC)
    dr = _cycles("DMA.ROPE", n, 512, 128, fp.FP8E4M3, SRC)
    assert dr == d2


# ---------------------------------------------------------------- 6. MoE router with VCMPRS (Xcry_Zsparse, rev E)
def _moe():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "examples"))
    import run_examples as R
    return R


@pytest.mark.parametrize("T", [16, 32])
def test_moe_router_vcmprs_matches_and_is_faster(T):
    R = _moe()
    old, new = R.ex_moe(T), R.ex_moe(T, prog_name="moe_router_zsparse.s", rev="E")
    assert old["ok"] and new["ok"] and new["err"] == 0.0
    assert new["note"] == old["note"]                    # the same tokens go to the same expert
    assert new["cycles"] < old["cycles"]
    assert new["router_instr"] < old["router_instr"]


def test_moe_router_instructions_do_not_grow_with_tokens():
    R = _moe()
    a, b = (R.ex_moe(T, prog_name="moe_router_zsparse.s", rev="E")["router_instr"] for T in (16, 32))
    assert a == b                                        # one vector pass for up to 64 tokens


def test_moe_router_vcmprs_is_illegal_on_rev_d():
    R = _moe()
    with pytest.raises(X.SimError, match="ILLEGAL"):
        R.ex_moe(16, prog_name="moe_router_zsparse.s", rev="D")
