import os
import sys
import random
import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "examples"))
import xcrysim as X                     # noqa: E402
from xcrysim import fp, isa_def          # noqa: E402
from xcrysim.machine import Desc         # noqa: E402
import run_examples as RE                # noqa: E402

rng = np.random.default_rng(7)


# ---------------- kodiranje
def test_codes_unique():
    assert isa_def.check_unique(X.TABLE)


def test_roundtrip_all_instructions():
    r = random.Random(1)
    for name, d in X.TABLE.items():
        for _ in range(50):
            if d.fmt == "A":
                f = dict(w=r.randrange(16), s=r.randrange(16), rs1=r.randrange(32), rs2=r.randrange(32))
            elif d.fmt == "R":
                f = dict(rd=r.randrange(32), rs1=r.randrange(32), rs2=r.randrange(32))
            else:
                f = dict(rd=r.randrange(32), rs1=r.randrange(32), arg=r.randrange(256))
            w = isa_def.encode(d, f)
            d2, f2 = isa_def.decode(w, X.TABLE)
            assert d2.name == name and all(f2[k] == v for k, v in f.items())


def test_opcode_spaces_are_custom():
    for d in X.TABLE.values():
        assert d.opcode in (0x0B, 0x2B, 0x5B)


# ---------------- formati
def test_fp8_saturates():
    assert fp.round_to(np.array([1000.0, -1000.0]), fp.FP8E4M3).tolist() == [448.0, -448.0]


@pytest.mark.parametrize("dt", [fp.MXFP4, fp.NVFP4])
def test_fp4_roundtrip_error(dt):
    x = rng.standard_normal(256).astype(np.float32)
    y = fp.round_to(x, dt)
    blk = fp.BLOCK[dt]
    # greska po bloku je najvise pola koraka E2M1 na skali bloka
    for b in range(0, 256, blk):
        amax = np.max(np.abs(x[b:b + blk]))
        assert np.max(np.abs(x[b:b + blk] - y[b:b + blk])) <= amax / 3 + 1e-6


# ---------------- jedinice
def _chip(src, consts=None, n=1):
    progs = [X.assemble(s, consts) for s in (src if isinstance(src, list) else [src])]
    return X.Chip(progs + [None] * (n - len(progs)))


@pytest.mark.parametrize("dt", [fp.FP8E4M3, fp.MXFP4, fp.NVFP4])
def test_mx_formats(dt):
    ch = _chip("MX0.LDW td1\nMX0.SWAP\nMX0.MM acc0, td0\nMX0.ST td2, acc0, s=1\nSEM.WAIT sem1\nwfi")
    t = ch.tiles[0]
    A = fp.round_to(rng.standard_normal((32, 64)), fp.FP8E4M3)
    W = rng.standard_normal((64, 64)).astype(np.float32)
    t.td[0] = Desc(0x0, 32, 64, 64, fp.FP8E4M3)
    stride = 32 if fp.is_packed(dt) else 64
    t.td[1] = Desc(0x10000, 64, 64, stride, dt, layout=int(fp.is_packed(dt)), scaleoff=0x4000)   # FP4: N x K (D-013)
    t.td[2] = Desc(0x20000, 32, 64, 256, fp.FP32)
    ch.mem.write(t.td[0], 0, A)
    ch.mem.write(t.td[1], 0, W)
    Wq = ch.mem.read(t.td[1], 0)
    ch.run()
    C = ch.mem.read(t.td[2], 0)
    assert np.allclose(C, A @ Wq, rtol=1e-5, atol=1e-5)
    Wr = fp.round_to(np.ascontiguousarray(W.T), dt).T if fp.is_packed(dt) else fp.round_to(W, dt)   # FP4: blocks along K (D-013)
    assert np.max(np.abs(Wq - Wr)) == 0


def test_vquant_nv4_matches_pack():
    ch = _chip("VLD v0, td0, x0\nVQUANT.NV4 v0, td1, x0\nwfi")
    t = ch.tiles[0]
    x = rng.standard_normal(16).astype(np.float32)
    t.td[0] = Desc(0x0, 1, 16, 64, fp.FP32)
    t.td[1] = Desc(0x100, 1, 16, 8, fp.NVFP4, scaleoff=0x40)
    ch.mem.write(t.td[0], 0, x)
    ch.run()
    assert np.array_equal(ch.mem.read(t.td[1], 0).reshape(-1), fp.round_to(x, fp.NVFP4))


def test_stu_rank1_and_query():
    ch = _chip("STU.LD td0\nSTU.SCALE f1\nSTU.RANK1 f2, td1, td2\nSTU.QRY td3, td2\nSTU.ST td0\nwfi")
    t = ch.tiles[0]
    S = rng.standard_normal((64, 32)).astype(np.float32)
    a, b = rng.standard_normal(64).astype(np.float32), rng.standard_normal(32).astype(np.float32)
    t.td[0] = Desc(0x0, 64, 32, 128, fp.FP32)
    t.td[1] = Desc(0x10000, 1, 64, 256, fp.FP32)
    t.td[2] = Desc(0x11000, 1, 32, 128, fp.FP32)
    t.td[3] = Desc(0x12000, 1, 64, 256, fp.FP32)
    for k, arr in ((0, S), (1, a), (2, b)):
        ch.mem.write(t.td[k], 0, arr)
    t.f[1], t.f[2] = 0.9, 0.5
    ch.run()
    S2 = 0.9 * S + 0.5 * np.outer(a, b)
    assert np.allclose(ch.mem.read(t.td[0], 0), S2, rtol=1e-5, atol=1e-5)
    assert np.allclose(ch.mem.read(t.td[3], 0).reshape(-1), S2 @ b, rtol=1e-4, atol=1e-4)


def test_gather_scatter_roundtrip():
    src = "DMA.GATHER td2, td0, s=1\nSEM.WAIT sem1\nDMA.SCATTER td4, td2, s=1\nSEM.WAIT sem1\nwfi"
    ch = _chip(src)
    t = ch.tiles[0]
    data = rng.standard_normal((8, 16)).astype(np.float32)
    perm = rng.permutation(8)
    t.td[0] = Desc(0x0, 1, 16, 64, fp.FP32)                  # blok = jedan red
    t.td[1] = Desc(0x1000, 1, 8, 32, fp.U32)                 # tabela sakupljanja
    t.td[2] = Desc(0x2000, 8, 16, 64, fp.FP32)               # sakupljeno
    t.td[4] = Desc(0x3000, 1, 16, 64, fp.FP32)               # blok odredista
    t.td[5] = Desc(0x1100, 1, 8, 32, fp.U32)                 # tabela razbacivanja
    ch.mem.write(Desc(0x0, 8, 16, 64, fp.FP32), 0, data)
    ch.mem.write(t.td[1], 0, perm * 64)
    ch.mem.write(t.td[5], 0, perm * 64)
    ch.run()
    assert np.array_equal(ch.mem.read(t.td[2], 0), data[perm])
    assert np.array_equal(ch.mem.read(Desc(0x3000, 8, 16, 64, fp.FP32), 0), data)


def test_barrier_three_tiles():
    prog = "li t0, 7\nBAR t0\nli t1, 1\nsw t1, 0(zero)\nwfi"
    slow = "li t2, 50\nl: addi t2, t2, -1\nbnez t2, l\n" + prog
    ch = _chip([prog, slow, prog], n=3)
    ch.run()
    assert ch.t >= 100   # brza polja cekaju sporo


def test_mcast():
    ch = _chip("li t0, 6\nNOC.MCAST td1, td0, s=2\nwfi", n=3)
    t = ch.tiles[0]
    t.mcast = 0b110
    data = rng.standard_normal((4, 16)).astype(np.float32)
    t.td[0] = Desc(0x0, 4, 16, 64, fp.FP32)
    t.td[1] = Desc(0x5000, 4, 16, 64, fp.FP32)
    ch.mem.write(t.td[0], 0, data)
    ch.run()
    for k in (1, 2):
        assert np.array_equal(ch.mem.read(Desc(0x5000, 4, 16, 64, fp.FP32), k), data)
        assert ch.tiles[k].sem[2] == 1


# ---------------- primeri i detektor
@pytest.mark.parametrize("f", RE.EXAMPLES, ids=lambda f: f.__name__)
def test_examples(f):
    r = f()
    assert r["ok"], r


@pytest.mark.parametrize("f", RE.CHECKS, ids=lambda f: f.__name__)
def test_detectors(f):
    assert f()["ok"]


def test_matmul_without_free_semaphore_races():
    """Ako se iz ispravnog primera 9.1 ukloni cekanje na 'bafer slobodan', mora da se javi trka."""
    src = RE._src("matmul.s").replace("DMA.2D td2, td1, s=1, w=3", "DMA.2D td2, td1, s=1")
    prog = X.assemble(src, dict(M=256, K=256, N=128))
    ch = X.Chip([prog])
    t = ch.tiles[0]
    t.x[10], t.x[11], t.x[12], t.x[13], t.x[14] = 0, 0, 0x20000, 0x10000, 0x11000
    with pytest.raises(X.HazardError):
        ch.run()


def test_ldw_overlaps_mm():
    """U ispravnom 9.1 ucitavanje tezina mora da se preklapa sa mnozenjem (inace nema dvostrukog bafera)."""
    r = RE.ex_matmul()
    log = r["chip"].log
    mm = [(s, e) for s, e, _, u, op in log if op == "MX0.MM"]
    ldw = [(s, e) for s, e, _, u, op in log if op == "MX0.LDW"]
    assert any(a < d and c < b for a, b in mm for c, d in ldw)
