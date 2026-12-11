"""Tests for xcc / xcrysim 0.3.3: FP8 hi/lo path of decision D-010 (VQRES, MX.ST resid), and the tasks after it."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "xcc"))
import xcrysim as X  # noqa: E402
from xcrysim import fp  # noqa: E402


def test_vqres_gives_fp8_low_part():
    src = "\n".join("    " + x for x in [
        "li a6, 0", "li t0, 64", "VSETVL t0, t0",
        "li t0, 0", "TD.SET td0, t0, base", "li t0, 1", "TD.SET td0, t0, rows", "li t0, 64", "TD.SET td0, t0, cols",
        "li t0, 256", "TD.SET td0, t0, stride", "li t0, 0", "TD.SET td0, t0, dt",
        "li s2, 0", "VLD v1, td0, s2", "VQRES v2, v1", "li s2, 64", "VST v2, td0, s2", "wfi"]) + "\n"
    ch = X.Chip([X.assemble(src)])
    x = np.random.default_rng(1).standard_normal(64).astype(np.float32) * 10
    ch.mem.put(0, fp.to_bytes(x, fp.FP32))
    ch.run()
    r = fp.from_bytes(ch.mem.get(256, 256), fp.FP32, 64)
    assert np.array_equal(r, x - fp.round_to(x, fp.FP8E4M3))


def test_hilo_gemm_three_passes():
    """BF16 GEMM on the FP8-only array: 3 passes beat one FP8 pass by far, hi/lo output beats a BF16 store."""
    from hilo import run
    for amp in (1.0, 1e-3):
        r = run(M=128, amp=amp)
        assert r["err_3pass"] < 2e-3
        assert r["err_1pass"] > 10 * r["err_3pass"]
        assert r["err_out_hilo"] < r["err_out_bf16"]
        assert r["mx_busy"] == 3 * 128 + 2 * 64


def test_16bit_weight_block_loads_twice():
    def run(dt, loads):
        src = "\n".join("    " + x for x in [
            "li t0, 0", "TD.SET td0, t0, base", "li t0, 64", "TD.SET td0, t0, rows", "TD.SET td0, t0, cols",
            "li t0, 128", "TD.SET td0, t0, stride", f"li t0, {dt}", "TD.SET td0, t0, dt", "MX0.LDW td0, s=1", "SEM.WAIT sem1", "wfi"]) + "\n"
        ch = X.Chip([X.assemble(src)], timing=dict(mx_16bit_ldw_loads=loads))
        ch.run()
        return ch.tiles[0].stats["mx_busy"][0]
    assert run(1, 2) == 128 and run(3, 2) == 64 and run(1, 1) == 64


def test_split_head_on_two_tiles():
    from gdn_prefill import run_split, run_prefill
    r = run_split(128)
    assert r["err_o"] < 1e-2 and r["err_s"] < 1e-2
    assert r["cycles"] < run_prefill(128)["cycles"]


def test_layer_with_split_heads():
    import gdn_layer
    r = gdn_layer.run_layer(T=128, heads=6, tiles=4, split=True)
    assert r["err"] < 1e-2
    assert any(isinstance(it, tuple) for hs in r["per"] for it in hs)


def test_gqa_streamed_with_context():
    from attn_gqa import run_gqa
    r = run_gqa(T=128, ctx=128, d=128, G=4, tiles=2)
    assert r["err"] < 5e-3


def bank_prog(off1):
    L = []
    for td, base in (("td0", 0), ("td1", 0), ("td2", 0x40000 + off1), ("td3", 0x48000 + off1)):
        L += [f"li t0, {base}", f"TD.SET {td}, t0, base", "li t0, 64", f"TD.SET {td}, t0, rows",
              f"TD.SET {td}, t0, cols", "li t0, 2048", f"TD.SET {td}, t0, stride", "li t0, 3", f"TD.SET {td}, t0, dt"]
    L += ["MX0.LDW td0", "MX0.SWAP", "MX1.LDW td2", "MX1.SWAP",
          "MX0.MM acc0, td1, s=1", "MX1.MM acc0, td3, s=2", "SEM.WAIT sem1", "SEM.WAIT sem2",
          "csrr a0, xcry_hpm7", "wfi"]
    return "\n".join("    " + x for x in L) + "\n"


def test_bank_conflicts_charged_and_counted():
    """Two arrays stream 64 rows with a 2 KB stride (every row in the same bank): in phase they collide,
    with one array's rows moved by 64 bytes they do not."""
    out = {}
    for off in (0, 64):
        ch = X.Chip([X.assemble(bank_prog(off))])
        cyc = ch.run()
        out[off] = (cyc, ch.tiles[0].stats["bank_conflict"], ch.tiles[0].xr(10))
    assert out[0][1] > 0 and out[64][1] == 0
    assert out[0][2] == out[0][1]                # csrr xcry_hpm7
    assert out[0][0] > out[64][0]


def test_split_head_shares_inverse():
    """0.3.4 (task 23): the two tiles invert alternate chunks and multicast them; same result, fewer cycles."""
    from gdn_prefill import run_split
    a = run_split(256)
    b = run_split(256, share=True)
    assert b["err_o"] == a["err_o"] and b["err_s"] == a["err_s"]
    assert b["cycles"] < a["cycles"]
    assert b["mx_busy"][0][1] < a["mx_busy"][0][1]          # MX1 does half the inverses


def test_prefill_bank_skew():
    """0.3.4 (task 27): the tuned buffer skews cut the counted bank conflicts of the prefill."""
    from gdn_prefill import run_prefill
    a = run_prefill(256, skew={})
    b = run_prefill(256)
    # 0.3.7 (task 40): with the per-cycle bank model the tuned skews remove ~21 % (the overlap estimate showed -52 %)
    assert b["chip"].tiles[0].stats["bank_conflict"] < 0.85 * a["chip"].tiles[0].stats["bank_conflict"]
    assert b["cycles"] < a["cycles"] and b["err_o"] == a["err_o"]
