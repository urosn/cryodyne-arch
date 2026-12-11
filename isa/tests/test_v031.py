"""Tests for ISA 0.3.1: accumulator tiles, MX.MMZ, triangular mask in the epilogue, 16-bit passes,
STU width 128 as the default, and the chunked Gated DeltaNet prefill (xcc/gdn_prefill.py)."""
import os
import sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import xcrysim as X                     # noqa: E402
from xcrysim import fp                   # noqa: E402
from xcrysim.machine import Desc         # noqa: E402
from xcc.gdn_prefill import run_prefill  # noqa: E402

rng = np.random.default_rng(31)


def _chip(src, **kw):
    return X.Chip([X.assemble(src)], **kw)


def _put(ch, addr, a, dt):
    ch.mem.put(addr, fp.to_bytes(np.asarray(a, np.float32).reshape(-1), dt))


def _get(ch, addr, shape, dt):
    n = int(np.prod(shape))
    return fp.from_bytes(ch.mem.get(addr, n * int(fp.elem_bytes(dt))), dt, n).reshape(shape)


def test_accumulator_tiles_are_independent():
    """acc2 = rows 64-127 of accumulator 0: MMZ there leaves rows 0-63 (acc0) untouched."""
    src = ("MX0.LDW td0\nMX0.SWAP\nMX0.MMZ acc0, td1\nMX0.MMZ acc2, td2\n"
           "MX0.ST td3, acc0\nMX0.ST td4, acc2, s=1\nSEM.WAIT sem1\nwfi")
    ch = _chip(src)
    W = fp.round_to(rng.standard_normal((64, 64)), fp.FP8E4M3)
    A1 = fp.round_to(rng.standard_normal((64, 64)), fp.FP8E4M3)
    A2 = fp.round_to(rng.standard_normal((64, 64)), fp.FP8E4M3)
    _put(ch, 0x0, W, fp.FP8E4M3); _put(ch, 0x1000, A1, fp.FP8E4M3); _put(ch, 0x2000, A2, fp.FP8E4M3)
    t = ch.tiles[0]
    t.td[0] = Desc(0x0, 64, 64, 64, fp.FP8E4M3)
    t.td[1] = Desc(0x1000, 64, 64, 64, fp.FP8E4M3)
    t.td[2] = Desc(0x2000, 64, 64, 64, fp.FP8E4M3)
    t.td[3] = Desc(0x10000, 64, 64, 256, fp.FP32)
    t.td[4] = Desc(0x20000, 64, 64, 256, fp.FP32)
    ch.run()
    assert np.allclose(_get(ch, 0x10000, (64, 64), fp.FP32), A1 @ W, rtol=1e-6, atol=1e-5)
    assert np.allclose(_get(ch, 0x20000, (64, 64), fp.FP32), A2 @ W, rtol=1e-6, atol=1e-5)


def test_mmz_overwrites():
    src = ("MX0.LDW td0\nMX0.SWAP\nMX0.MM acc0, td1\nMX0.MMZ acc0, td1\nMX0.ST td3, acc0, s=1\nSEM.WAIT sem1\nwfi")
    ch = _chip(src)
    W = np.eye(64); A1 = fp.round_to(rng.standard_normal((64, 64)), fp.FP8E4M3)
    _put(ch, 0x0, W, fp.FP8E4M3); _put(ch, 0x1000, A1, fp.FP8E4M3)
    t = ch.tiles[0]
    t.td[0] = Desc(0x0, 64, 64, 64, fp.FP8E4M3); t.td[1] = Desc(0x1000, 64, 64, 64, fp.FP8E4M3)
    t.td[3] = Desc(0x10000, 64, 64, 256, fp.FP32)
    ch.run()
    assert np.array_equal(_get(ch, 0x10000, (64, 64), fp.FP32), A1)


def test_triangular_mask_in_epilogue():
    """mask 1 keeps col <= row, mask 2 keeps col < row; with OSM masked scores become -inf (exp = 0)."""
    src = ("MX0.LDW td0\nMX0.SWAP\nMX0.MMZ acc0, td1\nli t1, 65536\nMX0.CFG t1, f0\nMX0.ST td3, acc0\n"
           "li t1, 131072\nMX0.CFG t1, f0\nMX0.ST td4, acc0, s=1\nSEM.WAIT sem1\nwfi")
    ch = _chip(src)
    _put(ch, 0x0, np.eye(64), fp.FP8E4M3); _put(ch, 0x1000, np.ones((64, 64)), fp.FP8E4M3)
    t = ch.tiles[0]
    t.td[0] = Desc(0x0, 64, 64, 64, fp.FP8E4M3); t.td[1] = Desc(0x1000, 64, 64, 64, fp.FP8E4M3)
    t.td[3] = Desc(0x10000, 64, 64, 256, fp.FP32); t.td[4] = Desc(0x20000, 64, 64, 256, fp.FP32)
    ch.run()
    assert np.array_equal(_get(ch, 0x10000, (64, 64), fp.FP32), np.tril(np.ones((64, 64))))
    assert np.array_equal(_get(ch, 0x20000, (64, 64), fp.FP32), np.tril(np.ones((64, 64)), -1))


def test_bf16_takes_two_passes():
    out = {}
    for dt in (fp.FP8E4M3, fp.BF16):
        ch = _chip("MX0.MM acc0, td0, s=1\nSEM.WAIT sem1\nwfi")
        ch.tiles[0].td[0] = Desc(0x0, 256, 64, 128, dt)
        out[dt] = ch.run()
    assert out[fp.BF16] - out[fp.FP8E4M3] >= 250


def test_stu_default_width_is_128():
    assert X.Chip([X.assemble("wfi")]).T["stu_macs_per_cycle"] == 128


def test_chunked_gdn_prefill_matches_recurrence():
    """Two chunks of 64 tokens, WY form on the arrays, against the float64 token-by-token recurrence."""
    r = run_prefill(128)
    assert r["err_o"] < 1e-2 and r["err_s"] < 1e-2
    assert r["per_token"] < 120   # 0.3.2 (D-010): 16-bit operands take 3 FP8 passes (was 2)


def test_chunked_gdn_prefill_basic_schedule():
    r = run_prefill(64, basic=True)
    assert r["err_o"] < 1e-2 and r["err_s"] < 1e-2
