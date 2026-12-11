"""Tests for Xcry 0.3.7: per-cycle bank arbitration (task 40), ring buffers for streamed GDN heads (task 42),
VQUANT.MX4 / D-014 are in test_v036.py and test_v035.py."""
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "xcc"))
from xcrysim import machine as M  # noqa: E402


def _stall(streams, arb="cycle"):
    """Extra cycles per order when the line streams issue together, through machine.Chip._bank_stall."""
    ch = types.SimpleNamespace(t=0, T={"bank_arb": arb})
    tl = types.SimpleNamespace(bank_act=[])
    out = []
    for s in streams:
        m = np.array([1 << (a % 32) for a in s], np.int64)
        ch._bank_masks = lambda tl_, o, d, m=m: m
        out.append(M.Chip._bank_stall(ch, tl, None, len(m)))
    return out


def test_bank_lockstep_shifts_once():
    a = [i * 33 for i in range(64)]                       # stride 2,112 bytes: same bank sequence in lockstep
    b = [1024 + i * 33 for i in range(64)]
    assert _stall([a, b]) == [0, 1]                       # RTL (rtl/xcry_sram.v): 1 cycle
    assert _stall([a, b], "overlap") == [0, 64]           # 0.3.3-0.3.6 estimate


def test_bank_one_bank_takes_turns():
    a = [i * 32 for i in range(64)]                       # stride 2,048 bytes: one bank
    b = [4096 + i * 32 for i in range(64)]
    assert sum(_stall([a, b])) == 64                      # RTL: the two streams alternate, +64 cycles


def test_gdn_ring_long_prefill():
    """Task 42: a streamed head keeps 8 chunks in SRAM, so T = 2,048 fits (it overflowed in 0.3.6)."""
    import gdn_layer as L
    import gdn_prefill as g
    assert g.layout(g.RING * g.C)["_end"] < 2.5 * 2**20 < g.layout(2048)["_end"]     # 2.5 MB of SRAM per tile
    r = L.run_layer(1024, heads=1, tiles=1, check=True)
    assert r["err"] < 1e-2


def test_nv4_to_mx4_and_ldw():
    """0.3.8 (task 46, D-014): NVFP4 weights converted offline to MXFP4 load as an N x K block at 2x."""
    import fp4
    import xcrysim as X
    from xcrysim import fp
    rng = np.random.default_rng(3)
    W = (rng.standard_normal((64, 128)) * 0.02).astype(np.float32)          # N x K
    e, s = fp.pack_fp4(W.reshape(-1), fp.NVFP4)
    Wm, info = fp4.nv4_to_mx4(e, s, 64, 128)
    assert info["rel_fro"] < 0.15
    em, sm = fp4.pack_weight(Wm)
    A = fp.round_to(rng.standard_normal((16, 128)), fp.MXFP4)
    ea, sa = fp.pack_fp4(A.reshape(-1), fp.MXFP4)
    src = []
    for td, base, rows, cols, stride, so, lay in ((0, 0, 128, 64, 64, 0x4000, 1), (1, 0x8000, 16, 128, 64, 0x4000, 0)):
        for k, v in (("base", base), ("rows", rows), ("cols", cols), ("stride", stride), ("dt", fp.MXFP4), ("scaleoff", so), ("layout", lay)):
            src.append(f"li t0, {v}\nTD.SET td{td}, t0, {k}")
    src.append("MX0.LDW td0\nMX0.SWAP\nMX0.MMZ acc0, td1, s=1\nSEM.WAIT sem1\nwfi")
    ch = X.Chip([X.assemble("\n".join(src))])
    ch.mem.put(0, em); ch.mem.put(0x4000, sm)
    ch.mem.put(0x8000, ea); ch.mem.put(0x8000 + 0x4000, sa)
    ch.run()
    assert np.allclose(ch.tiles[0].mx[0]["acc"][0][:16], A @ fp.round_to(Wm, fp.MXFP4).T, rtol=1e-5, atol=1e-5)


def test_epilogue_shared_lanes_slow_rows():
    """0.3.8 (task 48, D-015): a SiLU drain takes 4 cycles per row, a plain one 1."""
    import gemm
    a = gemm.run_gemm(128, 256, 512, 2, timing=dict(epi_shared_cycles=1))
    b = gemm.run_gemm(128, 256, 512, 2)
    assert b["cycles"] > a["cycles"] and a["err"] == b["err"] == 0.0
