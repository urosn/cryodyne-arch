"""Tests for Xcry 0.3.6: GQA row padding (task 34), measured recurrent prefill factor (task 35), RTL parts of
task 20 (20c PE with MXFP4 x2, 20a drain epilogue, 20d SRAM banks)."""
import os
import shutil
import sys

import numpy as np
import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "xcc"))
sys.path.insert(0, os.path.join(HERE, "..", "rtl"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "step2"))

needs_iverilog = pytest.mark.skipif(not shutil.which("iverilog"), reason="iverilog not installed")


def test_gqa_rows_padded():
    import attn_gqa as g
    A = g.layout(8, 128)
    assert (A["_kvs"], A["_qs"], A["_os"]) == (128 * 2 + 64, 128 * 2 + 64, 128 * 4 + 64)
    A0 = g.layout(8, 128, pad={})
    assert (A0["_kvs"], A0["_os"]) == (256, 512)


def test_rec_pf_measured_fit():
    import swarm_sim as s
    import revc_sensitivity as r
    assert abs(s._rec_pf(r.BASE, True, 512) - 11.96) < 0.01
    assert abs(s._rec_pf(r.BASE, True, 1024) - 11.01) < 0.01
    assert s._rec_pf(r.BASE, False, 512) == pytest.approx(10.0)          # GPU keeps 3 / 0.3


@needs_iverilog
def test_rtl_fp4x2_matches_xcrysim():
    import cosim
    r = cosim.check_fp4(64, seed=2, spread=3)
    assert r["rtl_vs_sim"] == 0.0 and r["sim_vs_exact"] < 1e-6
    assert r["rtl_latency"] == r["sim_mm_cycles"] + 1                     # same offset as FP8 (test_v032)


@needs_iverilog
def test_rtl_fp4x2_n_blocks_variant():
    """FP4X2 = 1 (scale blocks along N, the layout D-013 did not choose) still matches the exact product."""
    import cosim
    W, A = cosim.data_fp4(40, seed=4, N=32, spread=5)
    r, lat = cosim.run_rtl_fp4(W, A, N=32)
    ref = A.astype(np.float64) @ W.astype(np.float64)
    assert np.max(np.abs(r - ref)) / np.max(np.abs(ref)) < 1e-6


@needs_iverilog
@pytest.mark.parametrize("cfg", [dict(scale=0.37, odt=2), dict(scale=0.5, odt=2, resid=1), dict(scale=0.25, act=3, odt=1),
                                 dict(scale=0.004, odt=2, mask=2, rowop=3), dict(scale=60.0, odt=2)])
def test_rtl_drain_bit_exact(cfg):
    import cosim
    r = cosim.check_drain(cfg, M=6, seed=3)
    assert r["bit_exact"] == 1.0


@needs_iverilog
@pytest.mark.parametrize("cfg", [dict(scale=0.3, rowop=2), dict(scale=0.3, act=1), dict(scale=0.3, act=2),
                                 dict(scale=0.125, mask=1, rowop=1)])
def test_rtl_drain_approx(cfg):
    import cosim
    r = cosim.check_drain(cfg, M=6, seed=3)
    assert r["max_rel"] < 2e-5 and r.get("stat_rel", 0) < 1e-4


@needs_iverilog
def test_rtl_sram_banks():
    import cosim
    S = [cosim.strided(0, 40, 64, 1), cosim.strided(0, 40, 2048), cosim.strided(448, 30, 2112), cosim.strided(4096, 20, 4096, 1)]
    done, h, reads = cosim.run_rtl_sram(S)
    rd, rh, rr = cosim.ref_sram(S)
    assert (done, h) == (rd, rh) and reads == rr
    one_bank = [cosim.strided(0, 32, 2048), cosim.strided(65536, 32, 2048, 1)]
    done, h, _ = cosim.run_rtl_sram(one_bank)
    assert max(done) == 64                                                   # one bank: the two streams take turns


def test_fp4_weights_need_layout_t():
    """D-013: MX.LDW refuses FP4 weights in row layout (scale blocks along N)."""
    import xcrysim as X
    from xcrysim import fp
    from xcrysim.machine import Desc
    ch = X.Chip([X.assemble("MX0.LDW td1\nwfi")])
    ch.tiles[0].td[1] = Desc(0x10000, 64, 64, 32, fp.MXFP4, scaleoff=0x4000)
    with pytest.raises(X.SimError):
        ch.run()


def test_vquant_mx4():
    """0.3.7 (task 39): VQUANT.MX4 writes MXFP4 activations (blocks of 32) that MX.MM reads at 2x."""
    import xcrysim as X
    from xcrysim import fp
    from xcrysim.machine import Desc
    rng = np.random.default_rng(2)
    x = rng.standard_normal(64).astype(np.float32)
    ch = X.Chip([X.assemble("li t0, 64\nVSETVL t0, t0\nli t1, 0\nVLD v1, td0, t1\nVQUANT.MX4 v1, td1, t1\nwfi")])
    t = ch.tiles[0]
    t.td[0] = Desc(0x0, 1, 64, 256, fp.FP32)
    t.td[1] = Desc(0x1000, 1, 64, 32, fp.MXFP4, scaleoff=0x100)
    ch.mem.write(t.td[0], 0, x.reshape(1, 64))
    ch.run()
    assert np.array_equal(ch.mem.read(t.td[1], 0).reshape(-1), fp.round_to(x, fp.MXFP4))
