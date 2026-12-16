"""Q-030 (16. dec 2026): da li Xcry 0.4.0 izvrsava delove JEPA modela sveta (JEPA-WM, planiranje CEM-om).

Proverava se pokretanjem xcrysim-a ono sto se moze proveriti na jednom polju:
  1. dvosmerna atencija (bez maske) sa online softmax-om preko vise KV blokova, glava 64 (V-JEPA 2: 1024/16 i 1408/22);
  3. generator slucajnih brojeva u softveru na jezgru (brojacki hes lowbias32, samo mul/xor/srli iz RV32IM),
     bit-tacno prema NumPy-ju, uz broj taktova po broju;
  4. izbor 10 najboljih od 800 uzoraka (CEM, V-JEPA 2-AC) preko VTOPK, prema np.argsort.
Stavke 2, 5 i 6 su analiticke (step2/jepa_wm.py, step2/Q030_JEPA_WM.md)."""
import os
import sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import xcrysim as X                     # noqa: E402
from xcrysim import fp                   # noqa: E402
from xcrysim.machine import Desc         # noqa: E402

rng = np.random.default_rng(30)


def _chip(src, **kw):
    return X.Chip([X.assemble(src)], **kw)


def _put(ch, addr, a, dt):
    ch.mem.put(addr, fp.to_bytes(np.asarray(a, np.float32).reshape(-1), dt))


def _get(ch, addr, shape, dt):
    n = int(np.prod(shape))
    return fp.from_bytes(ch.mem.get(addr, n * int(fp.elem_bytes(dt))), dt, n).reshape(shape)


# ------------------------------------------------------------------ 1. dvosmerna atencija
def _bidir_attention(nkv):
    """64 upita x (64 * nkv) kljuceva, glava 64, FP8, bez maske (mask = 0).
    Po KV bloku j: S = Q K_j^T (acc0), MX0.ST sa OSM i skalom 1/8 -> P (FP8) i statistika (m, l, alfa);
    O = alfa * O + P V_j (acc1, RSCALE pa MM); na kraju MX0.ST sa NORM deli sa l."""
    d, scale = 64, 0.125
    Q = fp.round_to(rng.standard_normal((64, d)), fp.FP8E4M3)
    K = fp.round_to(rng.standard_normal((64 * nkv, d)), fp.FP8E4M3)
    V = fp.round_to(rng.standard_normal((64 * nkv, d)), fp.FP8E4M3)
    cfg_osm = 64 + (1 << 7) + (5 << 9)          # scale iz f1, rowop OSM, statistika u td5, mask = 0 (dvosmerno)
    cfg_norm = (2 << 7) + (5 << 9)              # rowop NORM (deli sa l), bez skale
    L = ["li t2, 64", f"li t3, {64 * 64}"]
    for j in range(nkv):
        L += ["MX0.LDW td1", "MX0.SWAP", "MX0.MMZ acc0, td0",
              f"li t0, {cfg_osm}", "MX0.CFG t0, f1", "MX0.ST td3, acc0, s=1",
              "MX0.LDW td2", "MX0.SWAP"]
        L += ["MX0.RSCALE td5, acc1, w=1", "MX0.MM acc1, td3"] if j else ["MX0.MMZ acc1, td3, w=1"]
        L += ["TD.ADV td1, t2", "TD.ADV td2, t3"]
    L += [f"li t0, {cfg_norm}", "MX0.CFG t0, f0", "MX0.ST td4, acc1, s=2", "SEM.WAIT sem2", "wfi"]
    ch = _chip("\n".join(L))
    t = ch.tiles[0]
    t.f[1] = np.float32(scale)
    _put(ch, 0x0, Q, fp.FP8E4M3)
    _put(ch, 0x4000, K.T, fp.FP8E4M3)            # K^T: d x kljucevi, blok j je kolona 64*j (stride 64*nkv)
    _put(ch, 0x10000, V, fp.FP8E4M3)             # V: kljucevi x d, blok j je red 64*j
    stat = np.zeros((64, 4), np.float32); stat[:, 0] = -np.inf
    _put(ch, 0x30000, stat, fp.FP32)
    t.td[0] = Desc(0x0, 64, 64, 64, fp.FP8E4M3)
    t.td[1] = Desc(0x4000, 64, 64, 64 * nkv, fp.FP8E4M3)
    t.td[2] = Desc(0x10000, 64, 64, 64, fp.FP8E4M3)
    t.td[3] = Desc(0x28000, 64, 64, 64, fp.FP8E4M3)
    t.td[4] = Desc(0x40000, 64, 64, 256, fp.FP32)
    t.td[5] = Desc(0x30000, 64, 4, 16, fp.FP32)
    ch.run()
    O = _get(ch, 0x40000, (64, d), fp.FP32)
    S = (Q.astype(np.float64) @ K.T.astype(np.float64)) * scale
    P = np.exp(S - S.max(1, keepdims=True))
    ref = (P / P.sum(1, keepdims=True)) @ V.astype(np.float64)
    return O, ref, ch, (Q, K, V)


def test_bidirectional_attention_one_block():
    O, ref, _, _ = _bidir_attention(1)
    rel = np.linalg.norm(O - ref) / np.linalg.norm(ref)
    assert rel < 0.05, rel                      # P se cuva u FP8 (E4M3): greska reda nekoliko %


def test_bidirectional_attention_four_blocks():
    """256 kljuceva = jedan kadar V-JEPA 2 (16 x 16 delova); svaki upit vidi sve kljuceve, i one 'iza' sebe."""
    O, ref, ch, (Q, K, V) = _bidir_attention(4)
    rel = np.linalg.norm(O - ref) / np.linalg.norm(ref)
    assert rel < 0.05, rel
    # kontrola: da je racunat samo prvi blok (kao kod lokalne ili kauzalne atencije), rezultat bi bio drugaciji
    S = (Q.astype(np.float64) @ K[:64].T.astype(np.float64)) * 0.125
    P = np.exp(S - S.max(1, keepdims=True))
    local = (P / P.sum(1, keepdims=True)) @ V[:64].astype(np.float64)
    assert np.linalg.norm(O - local) / np.linalg.norm(ref) > 0.3
    # ovaj raspored je serijski (jedan niz, cekanje na semafor posle svakog MX.ST): meri ispravnost, ne brzinu
    assert ch.t < 4000, ch.t


# ------------------------------------------------------------------ 3. RNG na jezgru
M32 = 0xFFFFFFFF


def lowbias32(x):
    """Brojacki hes (C. Wellons, 'lowbias32'): samo xor, pomeranje i mnozenje mod 2^32."""
    x = np.uint64(x) & np.uint64(M32)
    x ^= x >> np.uint64(16); x = (x * np.uint64(0x7feb352d)) & np.uint64(M32)
    x ^= x >> np.uint64(15); x = (x * np.uint64(0x846ca68b)) & np.uint64(M32)
    x ^= x >> np.uint64(16)
    return int(x)


def _rng_kernel(n, seed, base=0x1000):
    L = [f"li s0, {seed}", "li s1, 0", f"li s2, {n}", f"li s3, {base}",
         "li s4, 0x7feb352d", "li s5, 0x846ca68b", "loop:",
         "add t0, s0, s1",
         "srli t1, t0, 16", "xor t0, t0, t1", "mul t0, t0, s4",
         "srli t1, t0, 15", "xor t0, t0, t1", "mul t0, t0, s5",
         "srli t1, t0, 16", "xor t0, t0, t1",
         "sw t0, 0(s3)", "addi s3, s3, 4", "addi s1, s1, 1", "blt s1, s2, loop", "wfi"]
    return "\n".join(L)


def test_counter_rng_on_core_is_bit_exact():
    n, seed = 256, 12345
    ch = _chip(_rng_kernel(n, seed))
    ch.run()
    got = np.frombuffer(bytes(ch.mem.get(0x1000, 4 * n)), np.uint32)
    ref = np.array([lowbias32(seed + i) for i in range(n)], np.uint32)
    assert np.array_equal(got, ref)
    # isto seme -> isti brojevi (determinizam planiranja), drugo seme -> drugi brojevi
    ch2 = _chip(_rng_kernel(n, seed)); ch2.run()
    assert bytes(ch2.mem.get(0x1000, 4 * n)) == bytes(ch.mem.get(0x1000, 4 * n))
    cyc_per = ch.t / n
    assert cyc_per < 20, cyc_per                # ~14 instrukcija po broju na jezgru sa CPI 1


def test_counter_rng_is_roughly_uniform():
    u = np.array([lowbias32(7 + i) for i in range(20000)], np.float64) / 2 ** 32
    h, _ = np.histogram(u, bins=10, range=(0, 1))
    chi2 = ((h - 2000) ** 2 / 2000).sum()
    assert chi2 < 30, chi2                      # 9 stepeni slobode, p ~ 0,0005


# ------------------------------------------------------------------ 4. top-k za CEM
def test_cem_elite_selection_with_vtopk():
    """800 uzoraka, 10 najboljih (najmanja energija L1) - postavka V-JEPA 2-AC. VTOPK bira najvece,
    pa se energija negira. 12 punih vektora od 64 i jedan od 32 (VSETVL)."""
    n, k = 800, 10
    E = rng.random(n).astype(np.float32) * 10
    L = ["li s0, 0", f"li s1, {n}", "li s2, 64",
         "li t0, 64", "VSETVL t1, t0",
         "fli f0, -1e30", "VBCAST v2, f0",       # pocetna lista: 'minus beskonacno'
         "fli f1, 0", "VBCAST v3, f1", "fli f2, -1",
         "loop:", "sub t0, s1, s0", "VSETVL t1, t0",
         "VLD v1, td0, s0", "VMUL.F v1, v1, f2",
         "VTOPK v2, v1, s0",
         "add s0, s0, s2", "blt s0, s1, loop",
         "li t0, 64", "VSETVL t1, t0", "li t2, 0", "VST v2, td1, t2", "VST v3, td2, t2", "wfi"]
    ch = _chip("\n".join(L))
    _put(ch, 0x0, E, fp.FP32)
    t = ch.tiles[0]
    t.td[0] = Desc(0x0, 1, n, 4 * n, fp.FP32)
    t.td[1] = Desc(0x2000, 1, 64, 256, fp.FP32)
    t.td[2] = Desc(0x3000, 1, 64, 256, fp.FP32)
    ch.run()
    idx = _get(ch, 0x3000, (64,), fp.FP32)[:k].astype(int)
    assert list(idx) == list(np.argsort(E, kind="stable")[:k])
    assert ch.t < 400, ch.t                     # 13 VTOPK po 4 takta + petlja: zanemarljivo prema predviđanju


# ------------------------------------------------------------------ sloj prediktora (xcc/jepa_layer.py)
def test_attn_prefill_bidirectional_with_key_padding():
    """Dvosmerna atencija iz generatora xcc/attn_prefill.py; kljucevi iza 'valid' iskljuceni pomerajem kolona."""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "xcc"))
    import attn_prefill
    r = attn_prefill.run_attn(128, 64, causal=False, valid=100)
    assert r["err"] < 5e-3, r["err"]
    c = attn_prefill.run_attn(128, 64)                     # podrazumevano ostaje kauzalno
    assert c["err"] < 5e-3


def test_add_layernorm_on_vpu():
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "xcc"))
    import jepa_layer
    r = jepa_layer.run_add_ln(8)
    assert r["err_h"] == 0.0
    assert r["err_n"] < 0.07, r["err_n"]                  # izlaz u FP8 (E4M3)
    assert r["per_row"] < 250, r["per_row"]
