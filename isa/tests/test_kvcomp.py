"""P-012: sažimanje KV keša opštim primitivama Xcry 0.4.0 (bez nove instrukcije).

Proverava se da porodica metoda koje spajaju stavke KV keša (SGF, CaM, KVMerger, D2O ...) ima
sve što joj treba u postojećem ISA-u:

1. pristrasnost po ključu (log mase spojene stavke) kroz red `bias` u epilogu MXn.ST, pre online softmax-a;
   spajanje m istovetnih ključeva + log(m) daje TAČNO istu atenciju kao m nespojenih ključeva;
2. izbor stavki sa DMA.GATHER, težinsko spajanje na VPU-u (VLD / VMUL.F / VFMA.F / VST), povratak sa DMA.SCATTER;
3. RoPE u trenutku čitanja na VPU-u (raspored "rotate-half": VLD sa pomerajem elementa), uz meru taktova
   po ključu za Q-027.

Ništa ovde nije vezano za jednu metodu; to je namera P-012.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import xcrysim as X                      # noqa: E402
from xcrysim import fp                    # noqa: E402
from xcrysim.machine import Desc          # noqa: E402

rng = np.random.default_rng(12)


def _chip(src):
    return X.Chip([X.assemble(src)])


# ---------------------------------------------------------------- 1. pristrasnost po masi
def test_mass_bias_equals_unmerged_duplicates():
    """64 stavke polja sa masama m_j i bias log(m_j) == softmax nad sum(m_j) nespojenih kopija."""
    G = 8                                                    # redovi upita (GQA grupa)
    S = rng.standard_normal((G, 64)).astype(np.float32)      # skorovi q . k_j za 64 stavke polja
    mass = rng.integers(1, 9, 64).astype(np.float32)         # koliko je ključeva spojeno u stavku j
    # cfg: bias iz td4 (bit 2, td u [5:3]), rowop = OSM (128), stat u td1 (512)
    src = "li t0, 4 + 32 + 128 + 512\nMX0.CFG t0, f0\nMX0.ST td2, acc0, s=1\nSEM.WAIT sem1\nwfi"
    ch = _chip(src)
    t = ch.tiles[0]
    t.mx[0]["acc"][0][:G] = S
    t.td[1] = Desc(0x1000, G, 4, 16, fp.FP32)                # stat (m, l, a, -)
    t.td[2] = Desc(0x2000, G, 64, 256, fp.FP32)              # P = exp(S + b - m)
    t.td[4] = Desc(0x3000, 1, 64, 256, fp.FP32)              # bias = log(masa)
    st = np.zeros((G, 4), np.float32); st[:, 0] = -np.inf
    ch.mem.write(t.td[1], 0, st)
    ch.mem.write(t.td[4], 0, np.log(mass))
    ch.run()
    P = ch.mem.read(t.td[2], 0)
    l = ch.mem.read(t.td[1], 0)[:, 1]
    w_hw = P / l[:, None]                                    # težine po stavci polja
    # referenca: svaka stavka j ponovljena mass[j] puta, običan softmax, pa saberi po stavci
    rep = np.repeat(np.arange(64), mass.astype(int))
    Sx = S[:, rep]
    wx = np.exp(Sx - Sx.max(1, keepdims=True)); wx /= wx.sum(1, keepdims=True)
    w_ref = np.zeros_like(w_hw)
    np.add.at(w_ref.T, rep, wx.T)
    assert np.allclose(w_hw, w_ref, rtol=1e-4, atol=1e-7)


# ---------------------------------------------------------------- 2. gather -> spajanje -> scatter
def test_gather_weighted_merge_scatter():
    """Stavke a i b iz polja od 16 stavki (d = 64) spajaju se u a: (ma*a + mb*b) / (ma + mb)."""
    N, d, ia, ib, ma, mb = 16, 64, 5, 11, 3.0, 1.0
    src = f"""
    DMA.GATHER td2, td0, s=1
    SEM.WAIT sem1
    fli f1, {ma}
    fli f2, {mb}
    fadd.s f3, f1, f2
    fdiv.s f4, f1, f3
    fdiv.s f5, f2, f3
    li t0, 0
    li t1, {d}
    VLD v1, td2, t0
    VLD v2, td2, t1
    VMUL.F v3, v1, f4
    VFMA.F v3, v2, f5
    VST v3, td2, t0
    DMA.SCATTER td4, td2, s=1
    SEM.WAIT sem1
    wfi
    """
    ch = _chip(src)
    t = ch.tiles[0]
    field = rng.standard_normal((N, d)).astype(np.float32)
    t.td[0] = Desc(0x0, 1, d, 4 * d, fp.FP32)                # blok = jedna stavka polja
    t.td[1] = Desc(0x8000, 1, 2, 8, fp.U32)                  # tabela sakupljanja (a, b)
    t.td[2] = Desc(0x9000, 2, d, 4 * d, fp.FP32)             # radni bafer
    t.td[4] = Desc(0x0, 1, d, 4 * d, fp.FP32)                # razbacivanje nazad u polje
    t.td[5] = Desc(0x8100, 1, 2, 8, fp.U32)
    ch.mem.write(Desc(0x0, N, d, 4 * d, fp.FP32), 0, field)
    ch.mem.write(t.td[1], 0, np.array([ia, ib]) * 4 * d)
    ch.mem.write(t.td[5], 0, np.array([ia, ib]) * 4 * d)
    ch.run()
    out = ch.mem.read(Desc(0x0, N, d, 4 * d, fp.FP32), 0)
    ref = field.copy()
    ref[ia] = (ma * field[ia] + mb * field[ib]) / (ma + mb)
    assert np.allclose(out, ref, rtol=1e-6)


# ---------------------------------------------------------------- 3. RoPE pri čitanju
ROPE_SRC = """
    li s0, 0
    li s1, {nk}
    li t1, 64
    VLD v4, td1, x0          # cos (64)
    VLD v5, td2, x0          # sin (64)
loop:
    slli t2, s0, 7           # pocetak kljuca s0 (d = 128 elemenata)
    add t3, t2, t1
    VLD v1, td0, t2          # x[0:64]
    VLD v2, td0, t3          # x[64:128]
    VMUL v3, v1, v4          # lo' = lo*cos - hi*sin
    VMUL v6, v2, v5
    VSUB v3, v3, v6
    VMUL v7, v2, v4          # hi' = hi*cos + lo*sin
    VFMA v7, v1, v5
    VST v3, td3, t2
    VST v7, td3, t3
    addi s0, s0, 1
    blt s0, s1, loop
    wfi
"""


def _rope_ref(K, pos, base=10000.0):
    d = K.shape[1]
    inv = base ** (-np.arange(d // 2) / (d // 2))
    ang = pos[:, None] * inv[None, :]
    c, s = np.cos(ang), np.sin(ang)
    lo, hi = K[:, : d // 2], K[:, d // 2:]
    return np.concatenate([lo * c - hi * s, hi * c + lo * s], 1)


def _run_rope(nk, p=37.0):
    d = 128
    K = rng.standard_normal((nk, d)).astype(np.float32)
    inv = 10000.0 ** (-np.arange(64) / 64)
    ch = _chip(ROPE_SRC.format(nk=nk))
    t = ch.tiles[0]
    t.td[0] = Desc(0x0, nk, d, 4 * d, fp.FP32)
    t.td[1] = Desc(0x20000, 1, 64, 256, fp.FP32)
    t.td[2] = Desc(0x20100, 1, 64, 256, fp.FP32)
    t.td[3] = Desc(0x40000, nk, d, 4 * d, fp.FP32)
    ch.mem.write(t.td[0], 0, K)
    ch.mem.write(t.td[1], 0, np.cos(p * inv).astype(np.float32))
    ch.mem.write(t.td[2], 0, np.sin(p * inv).astype(np.float32))
    cyc = ch.run()
    return ch.mem.read(t.td[3], 0), _rope_ref(K, np.full(nk, p)), cyc


def test_rope_at_read_on_vpu_matches_reference():
    got, ref, _ = _run_rope(4)
    assert np.allclose(got, ref, rtol=1e-5, atol=1e-6)


def test_rope_at_read_cycles_per_key():
    """Mera za Q-027: taktovi po ključu (d = 128, jedna pozicija za ceo blok; ista pozicija je najbolji slučaj)."""
    _, _, c8 = _run_rope(8)
    _, _, c24 = _run_rope(24)
    per_key = (c24 - c8) / 16
    print(f"RoPE na VPU: {per_key:.1f} taktova po kljucu (d = 128)")
    assert per_key < 64          # granica za regresiju; vrednost se upisuje u step2/P012_KV_SAZIMANJE.md
