"""Tests for Xcry 0.4.5: DMA.ROPE2 (Xcry_Zkvrot, chip revision E), RoPE with two destinations.

1. Encoding: op 5 of custom-0 funct3 1, extension Xcry_Zkvrot (the ILLEGAL trap on rev D is in test_v043.py).
2. Against numpy: td_dst gets the rotated rows (its first cols columns, as DMA.ROPE), td_raw = td[rs2+1] the raw
   rows; one read of the source, from LPDDR5X and from SRAM.
3. Traps: shapes, rotation width past td_dst, range (nothing written to either destination), descriptor room.
4. Timing (estimate): both destinations share the tile DMA write port (kvrot_write_bytes_per_cycle), the rotation
   lanes still count, and with enough of both the instruction costs the same as a DMA.2D of the source.
5. The field decode step (examples/field_decode.py): V2D (DMA.ROPE2) passes the reference check and is faster than
   V2R (DMA.2D, then DMA.ROPE from SRAM).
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

sys.path.insert(0, os.path.dirname(__file__))
from test_v044 import table, rope_ref  # noqa: E402

Y, TABLE = isa_def.load()
rng = np.random.default_rng(45)
SRC, POS, CS, DST, RAW = 0x10000, 0x8000, 0x40000, 0x20000, 0x30000


def chip(lines, rev="E", traps=True, timing=None):
    src = "\n".join("    " + x for x in lines) + "\n"
    return X.Chip([X.assemble(src)], traps=traps, rev=rev, timing=timing)


def rope2_chip(n, D, R, C, dt_src, dt_dst, dt_raw=None, dt_cs=fp.BF16, npos=1072, src_base=None, pos=None,
               timing=None):
    """DMA.ROPE2 td4, td0: source td0 (n x D), positions td1, table td2 (R columns), rotated td4 (n x C), raw td5."""
    dt_raw = dt_src if dt_raw is None else dt_raw
    src_base = X.DRAM_BASE if src_base is None else src_base
    ch = chip(["DMA.ROPE2 td4, td0, s=1", "SEM.WAIT sem1", "wfi"], timing=timing)
    t = ch.tiles[0]
    eb = fp.elem_bytes
    K = fp.round_to(rng.standard_normal((n, D)), dt_src)
    cs = fp.round_to(table(npos, R), dt_cs)
    pos = rng.integers(0, npos, n).astype(np.uint32) if pos is None else np.asarray(pos, np.uint32)
    t.td[0] = Desc(src_base, n, D, int(D * eb(dt_src)), dt_src)
    t.td[1] = Desc(POS, 1, n, 4 * n, fp.U32)
    t.td[2] = Desc(CS, npos, R, int(R * eb(dt_cs)), dt_cs)
    t.td[4] = Desc(DST, n, C, int(C * eb(dt_dst)), dt_dst)
    t.td[5] = Desc(RAW, n, D, int(D * eb(dt_raw)), dt_raw)
    ch.mem.write(t.td[0], 0, K)
    ch.mem.put(POS, pos.tobytes())
    ch.mem.write(t.td[2], 0, cs)
    return ch, K, cs, pos


# ---------------------------------------------------------------- 1. encoding
def test_version_and_encoding():
    assert Y["version"] == "0.4.5"
    d = TABLE["DMA.ROPE2"]
    assert (d.opcode, d.funct3, d.code, d.fmt, d.unit, d.ext) == (0x0B, 1, 5, "A", "DMA", "Xcry_Zkvrot")
    assert isa_def.isa_csr_value(Y, "E") == 0x000F_0004          # no new extension bit, Zkvrot grew
    assert "kvrot_write_bytes_per_cycle" in Y["timing"]


# ---------------------------------------------------------------- 2. against numpy
@pytest.mark.parametrize("D,R,C,dt_src,dt_dst,base", [
    (128, 128, 128, fp.FP8E4M3, fp.FP8E4M3, None),   # full RoPE (field decode, D = 128)
    (512, 128, 128, fp.FP8E4M3, fp.FP8E4M3, None),   # p-RoPE 0.25, only the rotated part in td_dst (Gemma 4 E2B)
    (512, 128, 256, fp.FP8E4M3, fp.BF16, None),      # td_dst wider than R: the next columns only converted
    (128, 64, 128, fp.BF16, fp.FP32, SRC),           # from SRAM, FP32 destination
])
def test_two_destinations_match_reference(D, R, C, dt_src, dt_dst, base):
    ch, K, cs, pos = rope2_chip(64, D, R, C, dt_src, dt_dst, src_base=base)
    ch.run()
    t = ch.tiles[0]
    assert t.trap is None
    ref = fp.round_to(rope_ref(K, cs, pos, R)[:, :C], dt_dst)
    assert np.array_equal(ch.mem.read(t.td[4], 0), ref)
    assert np.array_equal(ch.mem.read(t.td[5], 0), K)               # the raw keys, unrotated


def test_raw_destination_converts():
    ch, K, *_ = rope2_chip(16, 64, 64, 64, fp.FP32, fp.FP32, dt_raw=fp.BF16, dt_cs=fp.FP32)
    ch.run()
    assert np.array_equal(ch.mem.read(ch.tiles[0].td[5], 0), fp.round_to(K, fp.BF16))


# ---------------------------------------------------------------- 3. traps
def _trap(ch):
    ch.run()
    t = ch.tiles[0]
    assert t.trap is not None
    assert not ch.mem.read(t.td[4], 0).any() and not ch.mem.read(t.td[5], 0).any()     # nothing written
    return t.trap["name"]


def test_position_past_table_traps_range():
    ch, *_ = rope2_chip(8, 64, 64, 64, fp.FP32, fp.FP32, npos=100, pos=[0, 1, 2, 3, 4, 5, 6, 100])
    assert _trap(ch) == "RANGE"


def test_rotation_wider_than_td_dst_traps_shape():
    ch, *_ = rope2_chip(8, 128, 128, 64, fp.FP32, fp.FP32)
    assert _trap(ch) == "SHAPE"


@pytest.mark.parametrize("what", ["raw_shape", "dst_rows", "dst_wider", "layout"])
def test_illegal_shapes(what):
    ch, *_ = rope2_chip(8, 64, 64, 64, fp.FP32, fp.FP32)
    t = ch.tiles[0]
    if what == "raw_shape":
        t.td[5] = Desc(RAW, 8, 32, 128, fp.FP32)
    elif what == "dst_rows":
        t.td[4] = Desc(DST, 4, 64, 256, fp.FP32)
    elif what == "dst_wider":
        t.td[4] = Desc(DST, 8, 128, 512, fp.FP32)
    else:
        t.td[5].layout = 1
    ch.run()
    assert t.trap is not None and t.trap["name"] == "ILLEGAL"


def test_td_dst_must_leave_room_for_the_raw_descriptor():
    with pytest.raises(X.SimError, match="td0..td6"):
        chip(["DMA.ROPE2 td7, td0, s=1", "SEM.WAIT sem1", "wfi"], traps=False).run()


# ---------------------------------------------------------------- 4. timing (estimate)
def _cycles(n, D, R, base, timing=None, op="DMA.ROPE2"):
    timing = dict(timing or {}, kvrot_model="eq2")     # task 85: equation (2) terms; eq3 (the default) in test_rope_model.py
    if op == "DMA.2D":
        ch = chip(["DMA.2D td5, td0, s=1", "SEM.WAIT sem1", "wfi"], timing=timing)
        ch.tiles[0].td[0] = Desc(base, n, D, D, fp.FP8E4M3)
        ch.tiles[0].td[5] = Desc(RAW, n, D, D, fp.FP8E4M3)
        return ch.run()
    ch, *_ = rope2_chip(n, D, R, R, fp.FP8E4M3, fp.FP8E4M3, src_base=base, timing=timing)
    return ch.run()


def test_write_port_limits_two_destinations():
    T = Y["timing"]
    n, D = 64, 128
    wide = dict(kvrot_pairs_per_cycle=1024)                       # lanes out of the way
    d2 = _cycles(n, D, D, X.DRAM_BASE, wide, op="DMA.2D")
    dr = _cycles(n, D, D, X.DRAM_BASE, wide)
    # 2 x 8 KB through a 64 B port: 256 cycles, longer than 8 KB from LPDDR5X at 50 B per cycle
    assert dr - d2 == math.ceil(2 * n * D / T["kvrot_write_bytes_per_cycle"]) - math.ceil(n * D / T["dram_bytes_per_cycle"])


def test_enough_lanes_and_write_port_cost_the_same_as_dma_2d():
    n = 64
    fast = dict(kvrot_pairs_per_cycle=64, kvrot_write_bytes_per_cycle=128)
    for D, R in ((128, 128), (512, 128)):
        assert _cycles(n, D, R, X.DRAM_BASE, fast) == _cycles(n, D, R, X.DRAM_BASE, fast, op="DMA.2D")


def test_p_rope_needs_no_extra_cycles_at_default_timing():
    # D = 512, R = 128 FP8: 40 KB written through 64 B per cycle (640) is shorter than 32 KB from LPDDR5X (656)
    assert _cycles(64, 512, 128, X.DRAM_BASE) == _cycles(64, 512, 128, X.DRAM_BASE, op="DMA.2D")


# ---------------------------------------------------------------- 5. field decode step
@pytest.mark.parametrize("D", [128, 512])
def test_field_decode_v2d_checks_and_beats_v2r(D):
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "examples"))
    import field_decode as F
    v2d = F.run("V2D", 1, D=D)
    assert v2d["ok"]
    v1, v2r = (F.run(v, 1, D=D, check=False)["cycles"] for v in ("V1", "V2R"))
    assert v2d["cycles"] < v2r
    if D == 512:
        # Gemma 4 E2B: equation (2) of 0.4.5 makes RoPE of the keys almost free (< 2 %); the engine as built
        # (eq3, task 85, rtl/results/rope_model.md) costs about 7 % on one tile
        assert v2d["cycles"] < 1.10 * v1
        v1e, v2de = (F.run(v, 1, D=D, check=False, timing=dict(kvrot_model="eq2"))["cycles"] for v in ("V1", "V2D"))
        assert v2de < 1.02 * v1e


# ---------------------------------------------------------------- 6. write streams on the SRAM banks (task 85)
def _run_banks(n, D, dst_stride, raw_stride, dst_base, raw_base, wpc, banks):
    t_ = dict(kvrot_pairs_per_cycle=64, kvrot_write_bytes_per_cycle=wpc, kvrot_write_banks=banks, kvrot_model="eq2")
    ch, K, cs, pos = rope2_chip(n, D, D, D, fp.FP8E4M3, fp.FP8E4M3, timing=t_)
    t = ch.tiles[0]
    t.td[4] = Desc(dst_base, n, D, dst_stride, fp.FP8E4M3)
    t.td[5] = Desc(raw_base, n, D, raw_stride, fp.FP8E4M3)
    cyc = ch.run()
    assert t.trap is None
    got = ch.mem.read(t.td[5], 0)
    assert np.array_equal(got, K)
    return cyc, t.stats.get("rope2_write_conflict", 0)


def test_contiguous_streams_on_the_same_bank_phase_lose_nothing():
    # the field decode layout: KR and KRAW start on bank 0 and are contiguous; the streams slip one line apart
    on = _run_banks(256, 128, 128, 128, 0x100000, 0x180000, 128, True)
    off = _run_banks(256, 128, 128, 128, 0x100000, 0x180000, 128, False)
    assert on == off and on[1] == 0


def test_rows_on_one_bank_halve_a_two_line_port():
    # every row of both destinations on bank 0 (stride 2048 = 32 banks x 64 B): one line a cycle, not two
    on, conf = _run_banks(256, 64, 2048, 2048, 0x100000, 0x180000, 128, True)
    off, _ = _run_banks(256, 64, 2048, 2048, 0x100000, 0x180000, 128, False)
    one_line, _ = _run_banks(256, 64, 2048, 2048, 0x100000, 0x180000, 64, True)
    assert conf > 500 and on > off + 150      # 512 lines: 512 cycles instead of 256 (the DRAM read takes ~330)
    assert abs(on - one_line) <= 2          # the second line of the port buys nothing here


def test_one_line_port_never_clashes():
    cyc_on, conf = _run_banks(256, 64, 2048, 2048, 0x100000, 0x180000, 64, True)
    cyc_off, _ = _run_banks(256, 64, 2048, 2048, 0x100000, 0x180000, 64, False)
    assert conf == 0 and cyc_on == cyc_off
