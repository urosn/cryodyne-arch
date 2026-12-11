"""Tests for xcrysim 0.3.5: FP4 x FP4 at twice the FP8 rate (task 28, D-011)."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import xcrysim as X  # noqa: E402
from xcrysim import fp  # noqa: E402


def td(name, base, rows, cols, stride, dt, scaleoff=0, layout=0):
    L = [f"li t0, {base}", f"TD.SET {name}, t0, base", f"li t0, {rows}", f"TD.SET {name}, t0, rows",
         f"li t0, {cols}", f"TD.SET {name}, t0, cols", f"li t0, {stride}", f"TD.SET {name}, t0, stride",
         f"li t0, {dt}", f"TD.SET {name}, t0, dt"]
    if scaleoff:
        L += [f"li t0, {scaleoff}", f"TD.SET {name}, t0, scaleoff"]
    if layout:
        L += [f"li t0, {layout}", f"TD.SET {name}, t0, layout"]
    return L


def put_fp4(ch, base, a, dt, stride, scaleoff):
    e, s = fp.pack_fp4(a.reshape(-1), dt)
    rb = a.shape[1] // 2
    for r in range(a.shape[0]):
        ch.mem.put(base + r * stride, e[r * rb:(r + 1) * rb])
    ch.mem.put(base + scaleoff, s)


def run_fp4(K, M=64, dt=fp.MXFP4, x2=True, adt=None):
    adt = dt if adt is None else adt
    rng = np.random.default_rng(5)
    W = rng.standard_normal((K, 64)).astype(np.float32)
    A = rng.standard_normal((M, K)).astype(np.float32)
    src = td("td0", 0, K, 64, K // 2, dt, 0x4000, layout=1)     # 0.3.6 (D-013): weights N x K, blocks along K
    if fp.is_packed(adt):
        src += td("td1", 0x8000, M, K, 64, adt, 0x4000)
    else:
        src += td("td1", 0x8000, M, K, 128, adt)
    src += ["MX0.LDW td0", "MX0.SWAP", "MX0.MMZ acc0, td1, s=1", "SEM.WAIT sem1", "wfi"]
    ch = X.Chip([X.assemble("\n".join("    " + x for x in src) + "\n")], timing=dict(mx_fp4_x2=x2))
    put_fp4(ch, 0, np.ascontiguousarray(W.T), dt, K // 2, 0x4000)
    if fp.is_packed(adt):
        put_fp4(ch, 0x8000, A, adt, 64, 0x4000)
        Aq = fp.round_to(A, adt)
    else:
        ch.mem.put(0x8000, b"".join(fp.to_bytes(A[r], adt) for r in range(M)))
        Aq = fp.round_to(A, adt)
    ch.run()
    t = ch.tiles[0]
    ref = Aq @ fp.round_to(np.ascontiguousarray(W.T), dt).T
    return t.mx[0]["acc"][0][:M], ref, t.stats, ch


def test_fp4_k128_in_one_mm():
    out, ref, st, ch = run_fp4(128)
    assert np.allclose(out, ref, rtol=1e-5, atol=1e-4)
    assert st["mx_macs"][0] == 64 * 128 * 64
    # LDW 64 cycles + MM M + 127, same as an FP8 K = 64 block: twice the MACs per cycle
    _, _, st8, _ = run_fp4(64)
    assert st["mx_busy"][0] == st8["mx_busy"][0]


def test_fp4_x2_limits():
    with pytest.raises(X.SimError):
        run_fp4(128, adt=fp.FP8E4M3)       # mixed FP4 weights x FP8 activations stay at K <= 64
    with pytest.raises(X.SimError):
        run_fp4(128, x2=False)              # switched off: FP4 at the FP8 rate
    with pytest.raises(X.SimError):
        run_fp4(128, dt=fp.NVFP4)           # 0.3.7 (D-014): NVFP4 stays at the FP8 rate (compiler converts to MXFP4)
    out, ref, _, _ = run_fp4(64, dt=fp.NVFP4)
    assert np.allclose(out, ref, rtol=1e-5, atol=1e-4)


def test_shared_inverse_slot_credits():
    """Task 29: the receiver returns one credit per partner chunk; the sender waits for it before reusing RX[c % 8]."""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "xcc"))
    from gdn_prefill import run_split, gen_prefill, S_CR, _peer_base
    src, _ = gen_prefill(1024, dv=64, share=dict(h=0, mask=0b11, peer_base=_peer_base(1)))
    assert src.count(f"s={S_CR}") == 8 and src.count(f"SEM.WAIT sem{S_CR}") == 4 + 8
    r = run_split(1024, share=True)
    assert r["err_o"] < 1e-2
    assert all(v == 0 for tl in r["chip"].tiles[:2] for v in tl.sem)


def test_layer_share_with_credits():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "xcc"))
    import gdn_layer
    r = gdn_layer.run_layer(T=128, heads=6, tiles=4, split=True, share=True)
    assert r["err"] < 1e-2
