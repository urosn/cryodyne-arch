"""Pokrece primere iz odeljka 9 ISA dokumenta na simulatoru i poredi ih sa NumPy referencom.

    python3 examples/run_examples.py          # tabela rezultata + results/examples.md

Svaki primer vraca recnik: ime, takt, iskoriscenje niza, najveca greska, prosao/pao.
"""
import os
import sys
import json
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import xcrysim as X                                   # noqa: E402
from xcrysim import fp                                # noqa: E402
from xcrysim.machine import Desc                       # noqa: E402

SEEDS = dict(matmul=11, attention=12, gdn=13, moe=14)
TIMING = {}          # npr. dict(mx_pipelined=False) za vremenski model 0.2


def _src(name):
    with open(os.path.join(HERE, name), encoding="utf8") as f:
        return f.read()


def _put(chip, addr, arr, dt, tile=0):
    chip.mem.put(addr, fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt), tile)


def _get(chip, addr, shape, dt, tile=0):
    n = int(np.prod(shape))
    return fp.from_bytes(chip.mem.get(addr, int(n * fp.elem_bytes(dt)), tile), dt, n).reshape(shape)


def _rel(a, b):
    return float(np.max(np.abs(a - b)) / max(np.max(np.abs(b)), 1e-30))


# ---------------------------------------------------------------- 9.1
def ex_matmul(M=256, K=256, N=128, prog_name="matmul.s"):
    RNG = np.random.default_rng(SEEDS['matmul'])   # svaki primer ima svoje seme: rezultat je isti u svakom pokretanju
    consts = dict(M=M, K=K, N=N)
    prog = X.assemble(_src(prog_name), consts)
    chip = X.Chip([prog], trace=True, timing=TIMING)
    A = fp.round_to(RNG.standard_normal((M, K)), fp.FP8E4M3)
    W = fp.round_to(RNG.standard_normal((K, N)) * 0.1, fp.FP8E4M3)
    a0, a3, a4, a2 = 0x00000, 0x10000, 0x11000, 0x20000
    _put(chip, a0, A, fp.FP8E4M3)
    _put(chip, X.DRAM_BASE, W, fp.FP8E4M3)
    t = chip.tiles[0]
    t.x[10], t.x[11], t.x[12], t.x[13], t.x[14] = a0, 0, a2, a3, a4
    cyc = chip.run()
    C = _get(chip, a2, (M, N), fp.BF16)
    ref = fp.round_to(fp.silu((A.astype(np.float64) @ W).astype(np.float32)), fp.BF16)
    err = _rel(C, ref)
    rep = chip.report()
    ideal = M * K * N / (64 * 64)
    return dict(name="9.1 mnozenje matrica (dvostruki bafer)" + (" v0.3" if prog_name != "matmul.s" else ""), shape=f"{M}x{K} x {K}x{N}, FP8 -> BF16",
                cycles=cyc, mx_util=ideal / cyc, err=err, tol=1e-6, ok=err <= 1e-6, chip=chip,
                note="greska meri razliku od NumPy-ja posle zaokruzivanja na BF16")


# ---------------------------------------------------------------- 9.2
def ex_attention(G=8, D=64, L=256, prog_name="attn_decode.s"):
    RNG = np.random.default_rng(SEEDS['attention'])   # svaki primer ima svoje seme: rezultat je isti u svakom pokretanju
    P, CH = 16, 64
    nch, npage = L // CH, L // P
    A = dict(Q=0x0000, KTAB=0x1000, VTAB=0x1100, BUFK=0x2000, BUFV=0x3000, SBUF=0x4000, PBUF=0x5000,
             OBUF=0x6000, OACC=0x7000, MROW=0x8000, LROW=0x8100, AROW=0x8200, OUT=0x9000,
             KPOOL=0x0, VPOOL=0x100000, G=G, D=D, NCH=nch, STAT=0xA000)
    prog = X.assemble(_src(prog_name), A)
    chip = X.Chip([prog], trace=True, timing=TIMING)
    Q = fp.round_to(RNG.standard_normal((G, D)), fp.FP8E4M3)
    Kc = fp.round_to(RNG.standard_normal((L, D)), fp.FP8E4M3)
    Vc = fp.round_to(RNG.standard_normal((L, D)), fp.FP8E4M3)
    # stranice su rasute po bazenu, u nasumicnom redu
    slots = RNG.permutation(64)[:npage]
    for p in range(npage):
        _put(chip, X.DRAM_BASE + A["KPOOL"] + slots[p] * P * D, Kc[p * P:(p + 1) * P], fp.FP8E4M3)
        _put(chip, X.DRAM_BASE + A["VPOOL"] + slots[p] * P * D, Vc[p * P:(p + 1) * P], fp.FP8E4M3)
    _put(chip, A["KTAB"], slots * P * D, fp.U32)
    _put(chip, A["VTAB"], slots * P * D, fp.U32)
    _put(chip, A["Q"], Q, fp.FP8E4M3)
    _put(chip, A["MROW"], np.full(G, -np.inf), fp.FP32)
    st = np.zeros((G, 4), np.float32); st[:, 0] = -np.inf      # 0.3: statistika redova (m, l, alfa, -)
    _put(chip, A["STAT"], st, fp.FP32)
    cyc = chip.run()
    O = _get(chip, A["OUT"], (G, D), fp.BF16)

    # (a) referenca istim postupkom (P se zaokruzuje na FP8 kao na cipu)
    s = 1.0 / np.sqrt(D)
    m = np.full(G, -np.inf, np.float32); l = np.zeros(G, np.float32); o = np.zeros((G, D), np.float32)
    for c in range(nch):
        S = ((Q @ Kc[c * CH:(c + 1) * CH].T).astype(np.float32) * np.float32(s)).astype(np.float32)
        mn = np.maximum(m, S.max(1)); al = np.exp(m - mn)
        p = np.exp(S - mn[:, None]).astype(np.float32)
        l = l * al + p.sum(1, dtype=np.float32); m = mn
        o = o * al[:, None] + fp.round_to(p, fp.FP8E4M3) @ Vc[c * CH:(c + 1) * CH]
    ref_a = fp.round_to(o / l[:, None], fp.BF16)
    # (b) tacna atencija u float64 (bez zaokruzivanja P)
    Sx = (Q.astype(np.float64) @ Kc.T) * s
    Px = np.exp(Sx - Sx.max(1, keepdims=True)); Px /= Px.sum(1, keepdims=True)
    ref_b = Px @ Vc
    err_a, err_b = _rel(O, ref_a), _rel(O, ref_b)
    return dict(name="9.2 korak dekodiranja atencije" + (" v0.3" if prog_name != "attn_decode.s" else ""), shape=f"G={G}, d={D}, kontekst {L}, stranice po 16",
                cycles=cyc, mx_util=(2 * G * L * D / 4096) / cyc, err=err_a, tol=1e-2, ok=err_a <= 1e-2,
                err_exact=err_b, chip=chip,
                note=f"prema tacnoj atenciji u float64: {err_b:.2%} (P u FP8)")


# ---------------------------------------------------------------- 9.3
def ex_gdn(T=16, D=128, prog_name="gdn.s"):
    RNG = np.random.default_rng(SEEDS['gdn'])   # svaki primer ima svoje seme: rezultat je isti u svakom pokretanju
    prog = X.assemble(_src(prog_name), dict(T=T, D=D))
    chip = X.Chip([prog], timing=TIMING)
    S0 = fp.round_to(RNG.standard_normal((D, D)) * 0.05, fp.FP16)
    k = RNG.standard_normal((T, D)); k /= np.linalg.norm(k, axis=1, keepdims=True)
    k = fp.round_to(k, fp.BF16)
    v = fp.round_to(RNG.standard_normal((T, D)), fp.BF16)
    q = fp.round_to(RNG.standard_normal((T, D)) / np.sqrt(D), fp.BF16)
    alpha = RNG.uniform(0.85, 0.999, T).astype(np.float32)
    beta = RNG.uniform(0.1, 0.9, T).astype(np.float32)
    a = dict(S=0x0, K=0x10000, V=0x12000, Q=0x14000, O=0x16000, AL=0x18000, BE=0x18100, G=0x18200)
    _put(chip, a["S"], S0, fp.FP16)
    for nm, arr in (("K", k), ("V", v), ("Q", q)):
        _put(chip, a[nm], arr, fp.BF16)
    _put(chip, a["AL"], alpha, fp.FP32); _put(chip, a["BE"], beta, fp.FP32)
    _put(chip, a["G"], np.stack([alpha, beta], 1), fp.FP32)   # 0.3: kapije za STU.GDN
    t = chip.tiles[0]
    t.td[0] = Desc(a["S"], D, D, D * 2, fp.FP16)
    t.td[1] = Desc(a["K"], 1, D, D * 2, fp.BF16)
    t.td[2] = Desc(a["V"], 1, D, D * 2, fp.BF16)
    t.td[3] = Desc(a["Q"], 1, D, D * 2, fp.BF16)
    t.td[4] = Desc(a["O"], 1, D, D * 4, fp.FP32)
    if prog_name != "gdn.s":                     # 0.3: STU.GDN vidi svih T tokena odjednom
        for kk, nm in ((1, "K"), (2, "V"), (3, "Q")):
            t.td[kk] = Desc(a[nm], T, D, D * 2, fp.BF16)
        t.td[4] = Desc(a["O"], T, D, D * 4, fp.FP32)
        t.td[5] = Desc(a["G"], T, 2, 8, fp.FP32)
    t.x[14], t.x[15] = a["AL"], a["BE"]
    cyc = chip.run()
    O = _get(chip, a["O"], (T, D), fp.FP32)
    S_end = _get(chip, a["S"], (D, D), fp.FP16)
    # referenca u float64, u obliku iz rada: S = alpha S (I - beta k k^T) + beta v k^T
    S = S0.astype(np.float64); outs = []
    for i in range(T):
        S = alpha[i] * S @ (np.eye(D) - beta[i] * np.outer(k[i], k[i])) + beta[i] * np.outer(v[i], k[i])
        outs.append(S @ q[i])
    err = _rel(O, np.array(outs))
    err_s = _rel(S_end, fp.round_to(S, fp.FP16))
    ok = err <= 1e-4 and err_s <= 1e-3
    return dict(name="9.3 Gated DeltaNet (STU)" + (" v0.3" if prog_name != "gdn.s" else ""), shape=f"{T} tokena, stanje {D}x{D} FP16",
                cycles=cyc, mx_util=None, err=max(err, err_s), tol=1e-3, ok=ok, chip=chip,
                note=f"izlaz {err:.1e}, stanje posle FP16 {err_s:.1e}; referenca u obliku S(I - b k k^T)")


# ---------------------------------------------------------------- 9.4
def ex_moe(T=16, prog_name="moe_router.s", rev="D"):
    """prog_name = moe_router_zsparse.s (0.4.3, Xcry_Zsparse): razvrstavanje VCMPRS-om, na reviziji E."""
    RNG = np.random.default_rng(SEEDS['moe'])   # svaki primer ima svoje seme: rezultat je isti u svakom pokretanju
    c = dict(T=T, X=0x0, WR=0x1000, SC=0x2000, TABX=0x3000, TABY=0x3400, SEND=0x4000, INBOX=0x8000,
             Y=0xA000, WE=0x0, OUTB=0x6000, REPLY=0x8000)
    router = X.assemble(_src(prog_name), c)
    expert = X.assemble(_src("moe_expert.s"), c)
    chip = X.Chip([router, expert, expert], trace=True, timing=TIMING, rev=rev)
    Xt = fp.round_to(RNG.standard_normal((T, 64)), fp.FP8E4M3)
    Wr = fp.round_to(RNG.standard_normal((64, 2)) * 0.2, fp.FP8E4M3)
    We = [fp.round_to(RNG.standard_normal((64, 64)) * 0.1, fp.FP8E4M3) for _ in range(2)]
    _put(chip, c["X"], Xt, fp.FP8E4M3)
    _put(chip, c["WR"], Wr, fp.FP8E4M3)
    for e in range(2):
        _put(chip, c["WE"], We[e], fp.FP8E4M3, tile=e + 1)
        chip.tiles[e + 1].x[17] = e
    cyc = chip.run()
    Y = _get(chip, c["Y"], (T, 64), fp.BF16)
    sc = (Xt @ Wr).astype(np.float32)
    pick = (sc[:, 0] < sc[:, 1]).astype(int)
    ref = np.stack([fp.round_to(fp.silu((Xt[t] @ We[pick[t]]).astype(np.float32)), fp.BF16) for t in range(T)])
    err = _rel(Y, ref)
    zs = prog_name != "moe_router.s"
    return dict(name="9.4 MoE na tri polja (top-1)" + (", VCMPRS (rev E)" if zs else ""),
                shape=f"{T} tokena, 2 eksperta, polja 0-2", router_instr=chip.tiles[0].stats["instr"],
                cycles=cyc, mx_util=None, err=err, tol=1e-6, ok=err <= 1e-6, chip=chip,
                note=f"ekspert 0: {int((pick == 0).sum())} tokena, ekspert 1: {int((pick == 1).sum())}")


# ---------------------------------------------------------------- greske koje simulator mora da uhvati
def ex_bug_v01():
    prog = X.assemble(_src("bug_v01.s"))
    chip = X.Chip([prog], timing=TIMING)
    t = chip.tiles[0]
    t.td[1] = Desc(X.DRAM_BASE, 64, 64, 64, fp.FP8E4M3)
    t.td[2] = Desc(0x10000, 64, 64, 64, fp.FP8E4M3)
    try:
        chip.run()
        return dict(name="greska iz nacrta 0.1 (jedan bafer)", ok=False, msg="trka NIJE prijavljena")
    except X.HazardError as e:
        return dict(name="greska iz nacrta 0.1 (jedan bafer)", ok=True, msg=" ".join(str(e).splitlines()[0].split()))


def ex_deadlock():
    prog = X.assemble("MX0.ZERO acc0, w=5\nSEM.WAIT sem5\nwfi")
    try:
        X.Chip([prog]).run()
        return dict(name="zastoj (semafor koji niko ne javlja)", ok=False, msg="zastoj NIJE prijavljen")
    except X.DeadlockError as e:
        return dict(name="zastoj (semafor koji niko ne javlja)", ok=True, msg=" ".join(str(e).split()))


def v02(f):
    """Program iz nacrta 0.2 na vremenskom modelu 0.2 (niz ne radi protocno, MX.ST blokira niz)."""
    def g():
        saved = dict(TIMING); TIMING.clear(); TIMING.update(mx_pipelined=False)
        try:
            return f()
        finally:
            TIMING.clear(); TIMING.update(saved)
    g.__name__ = f.__name__ + "_v02"
    return g


EXAMPLES = [v02(ex_matmul), v02(ex_attention), v02(ex_gdn), v02(ex_moe),
            lambda: ex_matmul(prog_name="matmul_v03.s"), lambda: ex_attention(prog_name="attn_decode_v03.s"),
            lambda: ex_gdn(prog_name="gdn_v03.s"), ex_moe,
            lambda: ex_moe(prog_name="moe_router_zsparse.s", rev="E")]   # 0.4.3 / 0.4.4: VCMPRS, revision E
CHECKS = [ex_bug_v01, ex_deadlock]


def main():
    rows, out = [], []
    for f in EXAMPLES:
        r = f()
        rows.append(r)
        util = "-" if r["mx_util"] is None else f"{r['mx_util']:.0%}"
        print(f"{'PROSAO' if r['ok'] else 'PAO   '}  {r['name']:42s} {r['cycles']:8d} taktova  "
              f"({r['cycles'] / 900:.1f} us)  niz {util:>4s}  greska {r['err']:.1e}  {r['note']}")
    for f in CHECKS:
        r = f()
        rows.append(r)
        print(f"{'PROSAO' if r['ok'] else 'PAO   '}  {r['name']:42s} {r['msg']}")
    os.makedirs(os.path.join(HERE, "..", "results"), exist_ok=True)
    md = ["| Primer | Oblik | Taktova | us na 0,9 GHz | Iskoriscenje niza | Najveca relativna greska | Rezultat |",
          "| --- | --- | --- | --- | --- | --- | --- |"]
    js = []
    for r in rows:
        if "cycles" in r:
            util = "-" if r["mx_util"] is None else f"{r['mx_util']:.0%}"
            md.append(f"| {r['name']} | {r['shape']} | {r['cycles']} | {r['cycles'] / 900:.1f} | {util} | "
                      f"{r['err']:.1e} | {'prosao' if r['ok'] else 'PAO'} |")
            js.append({k: v for k, v in r.items() if k != "chip"})
        else:
            md.append(f"| {r['name']} | - | - | - | - | - | {'uhvaceno' if r['ok'] else 'NIJE UHVACENO'}: {r['msg']} |")
            js.append(r)
    with open(os.path.join(HERE, "..", "results", "examples.md"), "w", encoding="utf8") as f:
        f.write("\n".join(md) + "\n")
    with open(os.path.join(HERE, "..", "results", "examples.json"), "w", encoding="utf8") as f:
        json.dump(js, f, indent=1, default=float)
    return all(r["ok"] for r in rows), rows


if __name__ == "__main__":
    ok, _ = main()
    sys.exit(0 if ok else 1)
