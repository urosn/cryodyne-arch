"""Testovi za izmene iz ISA 0.3."""
import os
import sys
import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "examples"))
import xcrysim as X                     # noqa: E402
from xcrysim import fp                   # noqa: E402
from xcrysim.machine import Desc         # noqa: E402
import run_examples as RE                # noqa: E402
from xcc import run_gemm                 # noqa: E402

rng = np.random.default_rng(3)


def _chip(src, n=1, **kw):
    progs = [X.assemble(s) for s in (src if isinstance(src, list) else [src])]
    return X.Chip(progs + [None] * (n - len(progs)), **kw)


def test_pipelined_mm_back_to_back():
    """Dva MX.MM od po 256 redova: 0.2 = 2 x 383 taktova, 0.3 = 256 + 383."""
    src = "MX0.MM acc0, td0\nMX0.MM acc0, td0, s=1\nSEM.WAIT sem1\nwfi"
    out = {}
    for name, tm in (("v02", dict(mx_pipelined=False)), ("v03", {})):
        ch = _chip(src, timing=tm)
        ch.tiles[0].td[0] = Desc(0x0, 256, 64, 64, fp.FP8E4M3)
        out[name] = ch.run()
    assert out["v02"] - out["v03"] >= 120


def test_store_waits_for_mm_on_same_acc_only():
    src = ("MX0.MM acc0, td0\nMX0.ST td1, acc1, s=2\nMX0.ST td2, acc0, s=1\nSEM.WAIT sem1\nSEM.WAIT sem2\nwfi")
    ch = _chip(src, trace=True)
    t = ch.tiles[0]
    t.td[0] = Desc(0x0, 256, 64, 64, fp.FP8E4M3)
    t.td[1] = Desc(0x20000, 8, 64, 256, fp.FP32)
    t.td[2] = Desc(0x30000, 256, 64, 256, fp.FP32)
    ch.run()
    log = {op + str(i): (s, e) for i, (s, e, _, _, op) in enumerate(ch.log)}
    mm = [v for k, v in log.items() if k.startswith("MX0.MM")][0]
    sts = sorted(v for k, v in log.items() if k.startswith("MX0.ST"))
    assert sts[0][0] < mm[1]          # upis iz acc1 ne ceka MX0.MM u acc0
    assert sts[1][0] >= mm[1]         # upis iz acc0 ceka


def test_online_softmax_epilogue_and_rescale():
    G = 8
    S1 = rng.standard_normal((G, 64)).astype(np.float32)
    S2 = rng.standard_normal((G, 64)).astype(np.float32) * 2
    src = ("li t0, 128 + 512\nMX0.CFG t0, f0\n"
           "MX0.ST td2, acc0, s=1\nSEM.WAIT sem1\nMX0.ST td3, acc1, s=1\nSEM.WAIT sem1\nwfi")
    ch = _chip(src)
    t = ch.tiles[0]
    t.mx[0]["acc"][0][:G] = S1
    t.mx[0]["acc"][1][:G] = S2
    t.td[1] = Desc(0x1000, G, 4, 16, fp.FP32)
    t.td[2] = Desc(0x2000, G, 64, 256, fp.FP32)
    t.td[3] = Desc(0x3000, G, 64, 256, fp.FP32)
    st = np.zeros((G, 4), np.float32); st[:, 0] = -np.inf
    ch.mem.write(t.td[1], 0, st)
    ch.run()
    stat = ch.mem.read(t.td[1], 0)
    m = np.maximum(S1.max(1), S2.max(1))
    l = np.exp(S1 - m[:, None]).sum(1) + np.exp(S2 - m[:, None]).sum(1)
    assert np.allclose(stat[:, 0], m) and np.allclose(stat[:, 1], l, rtol=1e-5)
    assert np.allclose(stat[:, 2], np.exp(S1.max(1) - m), rtol=1e-6)


def test_vpu_64_lanes_compare_select_argmax():
    src = ("VLD v1, td0, x0\nVLD v2, td1, x0\nVCMPLT v0, v1, v2\nVSEL v3, v2, v1\nVST v3, td2, x0\n"
           "VREDARGMAX a0, v3\nwfi")
    ch = _chip(src)
    t = ch.tiles[0]
    a, b = rng.standard_normal(64).astype(np.float32), rng.standard_normal(64).astype(np.float32)
    for k, arr in ((0, a), (1, b)):
        t.td[k] = Desc(0x1000 * (k + 1), 1, 64, 256, fp.FP32)
        ch.mem.write(t.td[k], 0, arr)
    t.td[2] = Desc(0x4000, 1, 64, 256, fp.FP32)
    ch.run()
    mx = np.maximum(a, b)
    assert np.array_equal(ch.mem.read(t.td[2], 0).reshape(-1), mx)
    assert t.x[10] == int(np.argmax(mx))


def test_vtopk_router_top10_of_512():
    lines = ["fli f1, -1e30", "VBCAST v4, f1", "VBCAST v5, f0", "li s2, 0", "li s3, 0",
             "loop:", "VLD v1, td0, s2", "VTOPK v4, v1, s2", "addi s2, s2, 64", "li t0, 512", "blt s2, t0, loop",
             "VST v4, td1, x0", "VST v5, td2, x0", "wfi"]
    ch = _chip("\n".join(lines))
    t = ch.tiles[0]
    x = rng.standard_normal(512).astype(np.float32)
    t.td[0] = Desc(0x0, 1, 512, 2048, fp.FP32)
    t.td[1] = Desc(0x1000, 1, 64, 256, fp.FP32)
    t.td[2] = Desc(0x2000, 1, 64, 256, fp.U32)
    ch.mem.write(t.td[0], 0, x)
    ch.run()
    top = ch.mem.read(t.td[1], 0).reshape(-1)[:10]
    idx = np.frombuffer(ch.mem.get(0x2000, 40), np.uint32)
    ref = np.argsort(-x)[:10]
    assert np.array_equal(idx, ref) and np.allclose(top, x[ref])


@pytest.mark.parametrize("T", [1, 4])
def test_stu_gdn_matches_reference(T):
    r = RE.ex_gdn(T=T, prog_name="gdn_v03.s")
    assert r["ok"], r


def test_stu_gdn_faster_than_v02_sequence():
    a = RE.v02(lambda: RE.ex_gdn(T=4))()
    b = RE.ex_gdn(T=4, prog_name="gdn_v03.s")
    assert b["cycles"] < 0.7 * a["cycles"]


def test_attention_v03_matches_and_is_faster():
    a = RE.v02(RE.ex_attention)()
    b = RE.ex_attention(prog_name="attn_decode_v03.s")
    assert b["ok"] and b["err"] == 0.0 and b["cycles"] < a["cycles"] / 3


def test_scaleoff_is_24_bit_signed():
    ch = _chip("li t0, -32\nTD.SET td0, t0, scaleoff\nwfi")
    ch.run()
    assert ch.tiles[0].td[0].scaleoff == -32


def test_32_tiles_barrier_and_mesh():
    prog = "li t0, -1\nBAR t0\nwfi"
    ch = _chip([prog] * 32, n=32)
    ch.run()
    assert ch.mesh_cols == 8 and len(ch.tiles) == 32


def test_xcc_gemm_two_tiles_both_arrays():
    r = run_gemm(128, 256, 512, 2)
    assert r["err"] == 0.0 and r["util"] > 0.4      # 0.3.8 (D-016): SiLU rows drain in 2 cycles (0.50 -> 0.47 at K = 256)


def test_strided_column_blocks_are_not_a_race():
    """0.3: detektor trka gleda tacne segmente redova; dva upisa u susedne blokove kolona nisu trka."""
    src = "MX0.ST td1, acc0, s=1\nMX1.ST td2, acc0, s=1\nSEM.WAIT sem1\nSEM.WAIT sem1\nwfi"
    ch = _chip(src)
    t = ch.tiles[0]
    t.td[1] = Desc(0x0, 64, 64, 512, fp.FP32)
    t.td[2] = Desc(0x100, 64, 64, 512, fp.FP32)
    ch.run()


def test_per_channel_and_per_row_scale():
    src = "li t0, 384 + 512 + 4096 + 16384\nMX0.CFG t0, f0\nMX0.ST td3, acc0, s=1\nSEM.WAIT sem1\nwfi"
    ch = _chip(src)
    t = ch.tiles[0]
    A = rng.standard_normal((16, 64)).astype(np.float32)
    t.mx[0]["acc"][0][:16] = A
    cs = rng.uniform(0.5, 2, 64).astype(np.float32)
    rs = rng.uniform(0.5, 2, 16).astype(np.float32)
    t.td[1] = Desc(0x1000, 16, 4, 16, fp.FP32)
    t.td[2] = Desc(0x2000, 1, 64, 256, fp.FP32)
    t.td[3] = Desc(0x3000, 16, 64, 256, fp.FP32)
    st = np.zeros((16, 4), np.float32); st[:, 2] = rs
    ch.mem.write(t.td[1], 0, st); ch.mem.write(t.td[2], 0, cs)
    ch.run()
    assert np.allclose(ch.mem.read(t.td[3], 0), A * cs[None, :] * rs[:, None], rtol=1e-6)
