"""Tests for Xcry 0.4.3: the first named extensions, chip revision E (K1-14rE-96).

1. Revisions and xcry_isa: rev D (K1-22rD) has no extensions, rev E has Xcry_Zsparse, Xcry_Zdgate, Xcry_Zdelta.
2. Every extension instruction traps ILLEGAL on rev D (P-009, P6), precisely, at its PC.
3. Xcry_Zsparse: VHIST, VCMPRS and the row-index table of DMA.GATHER / DMA.SCATTER against numpy;
   a threshold top-k pipeline (histogram, threshold, compaction, gather of the selected rows).
4. Xcry_Zdgate: STU.DSCALE against numpy (negative gates allowed).
5. Xcry_Zdelta: STU.GDN.V against a numpy reference with per-channel gates out of [0, 1], and against STU.GDN
   when the gates are scalars (bit-exact for beta = 1).
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import xcrysim as X  # noqa: E402
from xcrysim import fp, isa_def, machine as M  # noqa: E402
from xcrysim.machine import Desc  # noqa: E402

Y, TABLE = isa_def.load()
rng = np.random.default_rng(43)
EXT_LINES = {"VHIST": "VHIST v1, v2, f2", "VCMPRS": "VCMPRS a0, td0, x0", "STU.DSCALE": "STU.DSCALE td0",
             "STU.GDN.V": "STU.GDN.V td0, td5, s=1", "DMA.ROPE": "DMA.ROPE td4, td0, s=1",
             "DMA.ROPE2": "DMA.ROPE2 td4, td0, s=1"}   # 0.4.4: Xcry_Zkvrot; 0.4.5: DMA.ROPE2


def chip(lines, rev="E", traps=True):
    src = "\n".join("    " + x for x in lines) + "\n"
    return X.Chip([X.assemble(src)], traps=traps, rev=rev)


# ---------------------------------------------------------------- 1. revisions and xcry_isa
def test_version_and_revisions():
    assert Y["version"] in ("0.4.3", "0.4.4", "0.4.5")          # 0.4.4: Xcry_Zkvrot (test_v044.py)
    assert isa_def.revision_extensions(Y, "D") == frozenset()
    assert isa_def.revision_extensions(Y, "E") == {"Xcry_Zsparse", "Xcry_Zdgate", "Xcry_Zdelta", "Xcry_Zkvrot"}
    assert isa_def.isa_csr_value(Y, "D") == 0x0004 == M.ISA_CSR
    assert isa_def.isa_csr_value(Y, "E") == 0x0004 | 0b1111 << 16    # 0.4.4: bit 3 Xcry_Zkvrot
    for rev in ("D", "E"):
        assert Y["revisions"][rev]["tile_profile"] == "T1"
    with pytest.raises(ValueError):
        isa_def.revision_extensions(Y, "F")


def test_extension_fields_point_to_known_extensions():
    by_ext = {}
    for d in TABLE.values():
        if d.ext:
            by_ext.setdefault(d.ext, set()).add(d.name)
    assert by_ext == {"Xcry_Zsparse": {"VHIST", "VCMPRS"}, "Xcry_Zdgate": {"STU.DSCALE"},
                      "Xcry_Zdelta": {"STU.GDN.V"}, "Xcry_Zkvrot": {"DMA.ROPE", "DMA.ROPE2"}}
    assert set(EXT_LINES) == set().union(*by_ext.values())
    bits = [e["bit"] for e in Y["extensions"].values()]
    assert len(bits) == len(set(bits)) and max(bits) < 16


@pytest.mark.parametrize("rev,val", [("D", 0x0004), ("E", 0x000F_0004)])
def test_xcry_isa_per_revision(rev, val):
    ch = chip(["csrr t0, xcry_isa", "csrr t1, xcry_tprof", "wfi"], rev=rev)
    ch.run()
    tl = ch.tiles[0]
    assert tl.trap is None and tl.xr(5) == val and tl.xr(6) == 1


# ---------------------------------------------------------------- 2. ILLEGAL on rev D
@pytest.mark.parametrize("name", sorted(EXT_LINES))
def test_extension_instruction_is_illegal_on_rev_d(name):
    ch = chip(["li t0, 1", EXT_LINES[name], "li t1, 1", "wfi"], rev="D")
    ch.run()
    tl = ch.tiles[0]
    assert tl.trap is not None and tl.trap["name"] == "ILLEGAL", name
    assert tl.csr["xcry_epc"] == 1                       # precise: the PC of the extension instruction
    assert tl.xr(5) == 1 and tl.xr(6) == 0


def test_extension_instruction_without_traps_is_an_error_on_rev_d():
    with pytest.raises(X.SimError, match="ILLEGAL"):
        chip([EXT_LINES["VHIST"], "wfi"], rev="D", traps=False).run()


# ---------------------------------------------------------------- 3. Xcry_Zsparse
def _hist_ref(x, off, sc, h=None):
    h = np.zeros(64, np.float32) if h is None else h.copy()
    with np.errstate(all="ignore"):
        t = ((x - np.float32(off)).astype(np.float32) * np.float32(sc)).astype(np.float32)
    for v in t[~np.isnan(t)]:
        h[int(min(max(np.floor(v), 0), 63))] += 1
    return h


def test_vhist_matches_reference_and_accumulates():
    x = rng.standard_normal(64).astype(np.float32) * 3
    x[[3, 9, 20, 40]] = [np.nan, np.inf, -np.inf, 100.0]
    y = rng.standard_normal(64).astype(np.float32)
    lines = ["fli f2, -4.0", "fli f3, 8.0", "VBCAST v1, f0", "VLD v2, td0, x0", "VHIST v1, v2, f2",
             "li t0, 64", "VLD v2, td0, t0", "VHIST v1, v2, f2", "VST v1, td1, x0", "wfi"]
    ch = chip(lines)
    t = ch.tiles[0]
    t.td[0] = Desc(0x1000, 1, 128, 512, fp.FP32)
    t.td[1] = Desc(0x2000, 1, 64, 256, fp.FP32)
    ch.mem.write(t.td[0], 0, np.concatenate([x, y]))
    ch.run()
    assert t.trap is None
    h = ch.mem.read(t.td[1], 0).reshape(-1)
    ref = _hist_ref(y, -4.0, 8.0, _hist_ref(x, -4.0, 8.0))
    assert np.array_equal(h, ref)
    assert h.sum() == 127                                # the NaN is not counted
    assert h[0] >= 1 and h[63] >= 2                       # -inf to bin 0, +inf and 100 to bin 63


def test_vhist_respects_vl():
    lines = ["li t0, 10", "VSETVL t1, t0", "fli f2, 0.0", "fli f3, 1.0", "VBCAST v1, f0", "fli f4, 5.0",
             "VBCAST v2, f4", "VHIST v1, v2, f2", "li t0, 64", "VSETVL t1, t0", "VST v1, td1, x0", "wfi"]
    ch = chip(lines)
    t = ch.tiles[0]
    t.td[1] = Desc(0x2000, 1, 64, 256, fp.FP32)
    ch.run()
    h = ch.mem.read(t.td[1], 0).reshape(-1)
    assert h[5] == 10 and h.sum() == 10


def test_vcmprs_writes_selected_lane_indices():
    m1 = (rng.random(64) < 0.3).astype(np.float32)
    m2 = (rng.random(64) < 0.5).astype(np.float32)
    lines = ["li a0, 3", "VLD v0, td2, x0", "li s2, 1000", "VCMPRS a0, td0, s2",
             "li t0, 64", "VLD v0, td2, t0", "li s2, 1064", "VCMPRS a0, td0, s2", "wfi"]
    ch = chip(lines)
    t = ch.tiles[0]
    t.td[0] = Desc(0x4000, 1, 256, 1024, fp.U32)
    t.td[2] = Desc(0x1000, 1, 128, 512, fp.FP32)
    ch.mem.write(t.td[2], 0, np.concatenate([m1, m2]))
    ch.mem.put(0x4000, np.full(256, 0xDEAD, np.uint32).tobytes())
    ch.run()
    assert t.trap is None
    ref = np.concatenate([1000 + np.nonzero(m1)[0], 1064 + np.nonzero(m2)[0]]).astype(np.uint32)
    got = np.frombuffer(ch.mem.get(0x4000, 4 * 256), np.uint32)
    assert t.xr(10) == 3 + len(ref)
    assert np.array_equal(got[3:3 + len(ref)], ref)
    assert np.all(got[:3] == 0xDEAD) and np.all(got[3 + len(ref):] == 0xDEAD)


def test_vcmprs_overflow_traps_range_and_writes_nothing():
    ch = chip(["fli f1, 1.0", "VBCAST v0, f1", "li a0, 0", "VCMPRS a0, td0, x0", "wfi"])
    t = ch.tiles[0]
    t.td[0] = Desc(0x4000, 1, 32, 128, fp.U32)
    ch.run()
    assert t.trap is not None and t.trap["name"] == "RANGE"
    assert ch.mem.get(0x4000, 128) == bytes(128) and t.xr(10) == 0


def test_vcmprs_needs_u32_table():
    ch = chip(["VCMPRS a0, td0, x0", "wfi"])
    ch.tiles[0].td[0] = Desc(0x4000, 1, 64, 256, fp.FP32)
    ch.run()
    assert ch.tiles[0].trap["name"] == "SHAPE"


def _gather_chip(rev, layout):
    ch = chip(["DMA.GATHER td4, td0, s=1", "SEM.WAIT sem1", "wfi"], rev=rev)
    t = ch.tiles[0]
    K = rng.standard_normal((64, 32)).astype(np.float32)
    t.td[0] = Desc(0x10000, 2, 32, 128, fp.FP32)            # a block of R = 2 rows
    ch.mem.write(Desc(0x10000, 64, 32, 128, fp.FP32), 0, K)
    idx = np.array([5, 0, 40, 17], np.uint32)
    vals = idx if layout & 2 else idx * 128
    t.td[1] = Desc(0x8000, 1, 4, 16, fp.U32, layout=layout)
    ch.mem.put(0x8000, vals.astype(np.uint32).tobytes())
    t.td[4] = Desc(0x20000, 8, 32, 128, fp.FP32)
    return ch, K, idx


@pytest.mark.parametrize("layout", [0, 2])
def test_gather_row_index_table_on_rev_e(layout):
    ch, K, idx = _gather_chip("E", layout)
    ch.run()
    t = ch.tiles[0]
    assert t.trap is None
    ref = np.concatenate([K[i:i + 2] for i in idx])
    assert np.array_equal(ch.mem.read(t.td[4], 0), ref)


def test_gather_row_index_table_is_illegal_on_rev_d():
    ch, _, _ = _gather_chip("D", 2)
    ch.run()
    assert ch.tiles[0].trap is not None and ch.tiles[0].trap["name"] == "ILLEGAL"
    ch, K, idx = _gather_chip("D", 0)                     # byte offsets work as before
    ch.run()
    assert np.array_equal(ch.mem.read(ch.tiles[0].td[4], 0), np.concatenate([K[i:i + 2] for i in idx]))


def test_scatter_row_index_table():
    ch = chip(["DMA.SCATTER td2, td0, s=1", "SEM.WAIT sem1", "wfi"])
    t = ch.tiles[0]
    src = rng.standard_normal((3, 16)).astype(np.float32)
    t.td[0] = Desc(0x1000, 3, 16, 64, fp.FP32)
    ch.mem.write(t.td[0], 0, src)
    t.td[2] = Desc(0x10000, 1, 16, 64, fp.FP32)
    t.td[3] = Desc(0x8000, 1, 3, 12, fp.U32, layout=2)
    ch.mem.put(0x8000, np.array([7, 2, 30], np.uint32).tobytes())
    ch.run()
    assert t.trap is None
    big = ch.mem.read(Desc(0x10000, 32, 16, 64, fp.FP32), 0)
    assert np.array_equal(big[[7, 2, 30]], src)


def test_threshold_topk_pipeline():
    """Sparse attention selection on one tile, as Xcry_Zsparse is meant to be used: a histogram of 512 scores,
    the threshold bin found by the core, compaction of the indices above it and a gather of the chosen K rows."""
    N, D, k = 512, 64, 24
    lines = [
        "fli f2, -4.0", "fli f3, 8.0", "VBCAST v8, f0", "li s2, 0", "li t0, 512",
        "h:", "VLD v1, td3, s2", "VHIST v8, v1, f2", "addi s2, s2, 64", "blt s2, t0, h",
        "VST v8, td5, x0",
        f"fli f7, {k}.0", "fmv.s f4, f0", "li t1, 63",
        "b:", "slli t2, t1, 2", "li t3, 0x5000", "add t2, t2, t3", "flw f5, 0(t2)", "fadd.s f4, f4, f5",
        "flt.s t4, f4, f7", "beqz t4, found", "addi t1, t1, -1", "j b",
        "found:", "fcvt.s.w f8, t1", "fdiv.s f8, f8, f3", "fadd.s f8, f8, f2",
        "VBCAST v6, f8", "fli f9, 1.0", "VBCAST v7, f9", "li s2, 0", "li a0, 0",
        "c:", "VLD v1, td3, s2", "VCMPLT v0, v1, v6", "VSUB v0, v7, v0", "VCMPRS a0, td1, s2",
        "addi s2, s2, 64", "blt s2, t0, c",
        "TD.SET td1, a0, cols", "li t5, 2", "TD.SET td1, t5, layout", "TD.SET td4, a0, rows",
        "DMA.GATHER td4, td0, s=1", "SEM.WAIT sem1", "wfi"]
    ch = chip(lines)
    t = ch.tiles[0]
    x = rng.standard_normal(N).astype(np.float32)
    K = rng.standard_normal((N, D)).astype(np.float32)
    t.td[3] = Desc(0x1000, 1, N, 4 * N, fp.FP32)
    t.td[5] = Desc(0x5000, 1, 64, 256, fp.FP32)
    t.td[1] = Desc(0x6000, 1, N, 4 * N, fp.U32)
    t.td[0] = Desc(0x10000, 1, D, 2 * D, fp.BF16)
    t.td[4] = Desc(0x30000, 0, D, 2 * D, fp.BF16)
    ch.mem.write(t.td[3], 0, x)
    ch.mem.write(Desc(0x10000, N, D, 2 * D, fp.BF16), 0, K)
    ch.run()
    assert t.trap is None
    # reference: the same bins and threshold in FP32
    h = _hist_ref(x, -4.0, 8.0)
    B = 63
    while h[B:].sum() < k:
        B -= 1
    thr = np.float32(np.float32(B) / np.float32(8.0)) + np.float32(-4.0)
    sel = np.nonzero(~(x < thr))[0]
    n = t.xr(10)
    assert n == len(sel) and n >= k
    assert set(np.argsort(-x)[:k]) <= set(sel)            # the true top-k is inside the selection
    idx = np.frombuffer(ch.mem.get(0x6000, 4 * n), np.uint32)
    assert np.array_equal(idx, sel)
    got = ch.mem.read(Desc(0x30000, n, D, 2 * D, fp.BF16), 0)
    assert np.array_equal(got, fp.round_to(K, fp.BF16)[sel])


# ---------------------------------------------------------------- 4. Xcry_Zdgate
def test_stu_dscale():
    S = rng.standard_normal((32, 48)).astype(np.float32)
    a = rng.uniform(-1.5, 1.5, 48).astype(np.float32)
    ch = chip(["STU.LD td0", "STU.DSCALE td1", "STU.ST td2", "wfi"])
    t = ch.tiles[0]
    t.td[0] = Desc(0x1000, 32, 48, 192, fp.FP32)
    t.td[1] = Desc(0x8000, 1, 48, 192, fp.FP32)
    t.td[2] = Desc(0x10000, 32, 48, 192, fp.FP32)
    ch.mem.write(t.td[0], 0, S)
    ch.mem.write(t.td[1], 0, a)
    ch.run()
    assert t.trap is None
    assert np.array_equal(ch.mem.read(t.td[2], 0), (S * a[None, :]).astype(np.float32))


def test_stu_dscale_shape_and_reserved_fields():
    ch = chip(["STU.LD td0", "STU.DSCALE td1", "wfi"])
    t = ch.tiles[0]
    t.td[0] = Desc(0x1000, 8, 16, 64, fp.FP32)
    t.td[1] = Desc(0x8000, 1, 8, 32, fp.FP32)              # 8 values for 16 columns
    ch.run()
    assert t.trap["name"] == "SHAPE"
    w = isa_def.encode(TABLE["STU.DSCALE"], {"rs1": 1, "rd": 3})
    ch = chip(["STU.LD td0", f".insn {w:#x}", "wfi"])
    ch.tiles[0].td[0] = Desc(0x1000, 8, 16, 64, fp.FP32)
    ch.run()
    assert ch.tiles[0].trap["name"] == "ILLEGAL"


# ---------------------------------------------------------------- 5. Xcry_Zdelta
def _gdn_chip(op, S, K, V, Q, G):
    ch = chip([f"{op} td0, td5, s=1", "SEM.WAIT sem1", "wfi"])
    t = ch.tiles[0]
    dv, dk = S.shape
    T = K.shape[0]
    t.td[0] = Desc(0x00000, dv, dk, 4 * dk, fp.FP32)
    t.td[1] = Desc(0x20000, T, dk, 4 * dk, fp.FP32)
    t.td[2] = Desc(0x30000, T, dv, 4 * dv, fp.FP32)
    t.td[3] = Desc(0x40000, T, dk, 4 * dk, fp.FP32)
    t.td[4] = Desc(0x50000, T, dv, 4 * dv, fp.FP32)
    t.td[5] = Desc(0x60000, T, G.shape[1], 4 * G.shape[1], fp.FP32)
    for k, arr in enumerate((S, K, V, Q)):
        ch.mem.write(t.td[k], 0, arr)
    ch.mem.write(t.td[5], 0, G)
    ch.run()
    assert t.trap is None
    return ch, ch.mem.read(t.td[0], 0), ch.mem.read(t.td[4], 0)


def _gdn_v_ref(S, K, V, Q, G):
    dv, dk = S.shape
    S = S.astype(np.float64)
    out = []
    for t in range(K.shape[0]):
        a, b, c = G[t, :dk], G[t, dk:2 * dk], G[t, 2 * dk:]
        S = S * a[None, :]
        u = S @ (b * K[t])
        S = S + np.outer(c * V[t] - u, K[t])
        out.append(S @ Q[t])
    return S, np.array(out)


def _qkv(T, dv, dk):
    K = rng.standard_normal((T, dk)).astype(np.float32)
    K /= np.linalg.norm(K, axis=1, keepdims=True)
    Q = rng.standard_normal((T, dk)).astype(np.float32) / np.sqrt(dk)
    V = rng.standard_normal((T, dv)).astype(np.float32)
    S = (rng.standard_normal((dv, dk)) * 0.1).astype(np.float32)
    return S, K, V, Q


def test_stu_gdn_v_per_channel_gates_outside_unit_interval():
    T, dv, dk = 6, 32, 64
    S, K, V, Q = _qkv(T, dv, dk)
    a = rng.uniform(-0.9, 1.0, (T, dk)).astype(np.float32)     # negative decay (P-013 style full range)
    b = rng.uniform(0.0, 2.0, (T, dk)).astype(np.float32)      # beta up to 2
    c = rng.uniform(-1.0, 2.0, (T, dv)).astype(np.float32)
    G = np.concatenate([a, b, c], axis=1)
    _, S1, O1 = _gdn_chip("STU.GDN.V", S, K, V, Q, G)
    Sr, Or = _gdn_v_ref(S, K, V, Q, G)
    assert np.allclose(S1, Sr, rtol=1e-5, atol=1e-5)
    assert np.allclose(O1, Or, rtol=1e-5, atol=1e-5)


@pytest.mark.parametrize("beta1", [True, False])
def test_stu_gdn_v_with_scalar_gates_is_stu_gdn(beta1):
    T, dv, dk = 5, 32, 32
    S, K, V, Q = _qkv(T, dv, dk)
    al = rng.uniform(0.8, 1.0, T).astype(np.float32)
    be = np.ones(T, np.float32) if beta1 else rng.uniform(0.1, 1.0, T).astype(np.float32)
    _, S0, O0 = _gdn_chip("STU.GDN", S, K, V, Q, np.stack([al, be], axis=1))
    G = np.concatenate([np.repeat(al[:, None], dk, 1), np.repeat(be[:, None], dk, 1),
                        np.repeat(be[:, None], dv, 1)], axis=1)
    _, S1, O1 = _gdn_chip("STU.GDN.V", S, K, V, Q, G)
    if beta1:
        assert np.array_equal(S0, S1) and np.array_equal(O0, O1)
    else:
        assert np.allclose(S0, S1, rtol=1e-5, atol=1e-6) and np.allclose(O0, O1, rtol=1e-5, atol=1e-6)


def test_stu_gdn_v_gate_shape_traps_and_costs_a_little_more():
    T, dv, dk = 4, 32, 32
    S, K, V, Q = _qkv(T, dv, dk)
    G = np.ones((T, 2 * dk + dv - 1), np.float32)
    ch = chip(["STU.GDN.V td0, td5, s=1", "SEM.WAIT sem1", "wfi"])
    t = ch.tiles[0]
    for k, (rows, cols) in enumerate(((dv, dk), (T, dk), (T, dv), (T, dk), (T, dv))):
        t.td[k] = Desc(0x10000 * (k + 1), rows, cols, 4 * cols, fp.FP32)
    t.td[5] = Desc(0x70000, T, G.shape[1], 4 * G.shape[1], fp.FP32)
    ch.run()
    assert t.trap is not None and t.trap["name"] == "SHAPE"
    ch0, _, _ = _gdn_chip("STU.GDN", S, K, V, Q, np.ones((T, 2), np.float32))
    ch1, _, _ = _gdn_chip("STU.GDN.V", S, K, V, Q, np.ones((T, 2 * dk + dv), np.float32))
    W, lat = M.T["stu_macs_per_cycle"], M.T["stu_latency"]
    assert ch0.tiles[0].stats["stu_busy"] == T * -(-3 * dv * dk // W) + lat
    assert ch1.tiles[0].stats["stu_busy"] == T * -(-(3 * dv * dk + dk + dv) // W) + lat
