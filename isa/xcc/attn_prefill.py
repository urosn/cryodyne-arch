"""Causal attention prefill (FlashAttention style) for one tile, xcc 0.3.2.

O = softmax(Q K^T / sqrt(d) + causal mask) V for one head, T tokens, head size d (Qwen3-Next full
attention: d = 256). Blocks of 64 query rows; for every block i the key chunks j = 0..i stream
through the array:
  S  = Q_i K_j^T            d/64 x (MX.LDW K_j^T block, MX.MM)      -> acc0 / acc2 (alternating)
  P  = OSM epilogue         MX.ST with rowop = OSM, scale 1/sqrt(d), mask 1 on the diagonal chunk;
                            m, l, alpha land in the block's statistics (FP32, 64 x 4)
  O *= alpha                MX.RSCALE on the d/64 output tiles (acc1, acc3, acc5, acc7)
  O += P V_j                d/64 x (MX.LDW V_j block, MX.MM)
and at the end of the block MX.ST with rowop = NORM divides by l. No VPU work at all.

The two arrays work on different query blocks (snake order 0,1,1,0,0,1,1,0, ... so both get the
same number of chunk steps); the core interleaves their instructions step by step.
Semaphores per array a (base 1 + 4a): SP (P and statistics written), PF (P buffer free, 2 buffers),
SD (block output stored); sem 9 = statistics initialised (one DMA.2D with source stride 0).
"""
import numpy as np

from gdn_prefill import Gen, BF16, FP32

BLK = 64


BANK_SKEW = {"Q": 128, "O": 512, "P11": 512}   # 0.3.7 (task 40): tune_banks() with the per-cycle bank model


def layout(T, d, skew=None):
    A, off = {}, 0

    sk = BANK_SKEW if skew is None else skew

    def take(nm, nb):
        nonlocal off
        off = (off + 255) // 256 * 256 + sk.get(nm, 0)
        A[nm] = off
        off += nb
    for nm in ("Q", "K", "V"):
        take(nm, T * d * 2)
    take("O", T * d * 4)
    for a in (0, 1):
        for p in (0, 1):
            take(f"P{a}{p}", BLK * BLK * 2)
    take("STAT", (T // BLK) * BLK * 16)
    take("STINIT", 16)
    take("BIAS", BLK * 4)                          # Q-030: red pomeraja za kljuceve (0 ili -1e30), FP32
    A["_end"] = off
    return A


def blocks_for(n):
    """Snake assignment of query blocks to arrays: equal chunk-step counts."""
    out = {0: [], 1: []}
    for i in range(n):
        out[[0, 1, 1, 0][i % 4]].append(i)
    return out


def gen_attn(T, d=256, skew=None, causal=True, valid=None):
    """Q-030 (16. dec 2026): causal=False daje dvosmernu atenciju (svaki blok upita prolazi sve blokove kljuceva,
    mask = 0). valid < T: kljucevi od valid do T su poravnanje (npr. kadar od 258 tokena u nizu od 320); u
    poslednjem bloku kljuceva iskljucuje ih pomeraj kolona u epilogu (CFG bias = -1e30), bez Xcry_Zmask-a."""
    assert T % BLK == 0 and d % 64 == 0 and d // 64 <= 4
    valid = T if valid is None else valid
    assert causal or T - BLK < valid <= T, "poravnanje mora biti unutar poslednjeg bloka"
    A = layout(T, d, skew)
    n, nb = T // BLK, d // 64
    g = Gen()
    TD = {0: dict(ldw=0, mm=1, st=2, stat=3), 1: dict(ldw=4, mm=5, st=6, stat=7)}
    SP = {0: 1, 1: 5}
    PF = {0: 2, 1: 6}
    SD = {0: 3, 1: 7}
    SI = 9
    pro = ["# xcc attn_prefill: %s attention, %d tokens, d = %d, blocks of %d"
           % ("causal" if causal else "bidirectional", T, d, BLK)]
    g.L = pro
    g.e(f"fli f1, 1/sqrt({d})")
    # statistics of every block: m = -inf, l = 0 (DMA from a 16-byte constant with source stride 0)
    g.e(f"DMA.2D {g.desc(0, A['STAT'], n * BLK, 4, 16, FP32)}, {g.desc(1, A['STINIT'], n * BLK, 4, 0, FP32)}, s={SI}")
    for a in (0, 1):
        g.e(f"SEM.SIGNAL sem{PF[a]}")
        g.e(f"SEM.SIGNAL sem{PF[a]}")
    steps = {0: [], 1: []}
    nsd = {0: 0, 1: 0}
    first_st = [True]
    for a in (0, 1):
        for i in blocks_for(n)[a]:
            stat = (A["STAT"] + i * BLK * 16, BLK, 4, 16, FP32)
            last = i if causal else n - 1
            for j in range(last + 1):
                g.L = []
                g.L.append(f"# MX{a}: block {i}, chunk {j}")
                sacc = 2 * (j % 2)
                pb = A[f"P{a}{j % 2}"]
                for b in range(nb):              # S = Q_i K_j^T
                    g.e(f"MX{a}.LDW {g.desc(TD[a]['ldw'], A['K'] + (j * BLK) * d * 2 + b * 128, BLK, 64, d * 2, BF16, 1)}")
                    g.e(f"MX{a}.SWAP")
                    g.e(f"MX{a}.{'MMZ' if b == 0 else 'MM'} acc{sacc}, "
                        f"{g.desc(TD[a]['mm'], A['Q'] + (i * BLK) * d * 2 + b * 128, BLK, 64, d * 2, BF16)}")
                tds = g.desc(TD[a]["stat"], *stat)
                c = 64 | (1 << 7) | (TD[a]["stat"] << 9) | ((1 if causal and j == i else 0) << 16)
                if not causal and valid < T and j == n - 1:  # pomeraj kolona: CFG ga uzima pri izdavanju
                    c |= 4 | (TD[a]["st"] << 3)
                    g.desc(TD[a]["st"], A["BIAS"], 1, BLK, BLK * 4, FP32)
                g.e(f"li t1, {c}")
                g.e(f"MX{a}.CFG t1, f1")
                if first_st[0]:
                    g.e(f"SEM.WAIT sem{SI}")
                    first_st[0] = False
                g.e(f"MX{a}.ST {g.desc(TD[a]['st'], pb, BLK, BLK, BLK * 2, BF16)}, acc{sacc}, s={SP[a]}, w={PF[a]}")
                if j > 0:
                    for cb in range(nb):         # O *= alpha
                        w = f", w={SP[a]}" if cb == 0 else ""
                        g.e(f"MX{a}.RSCALE {tds}, acc{2 * cb + 1}{w}")
                for cb in range(nb):             # O += P V_j
                    g.e(f"MX{a}.LDW {g.desc(TD[a]['ldw'], A['V'] + (j * BLK) * d * 2 + cb * 128, BLK, 64, d * 2, BF16)}")
                    g.e(f"MX{a}.SWAP")
                    sem = ""
                    if cb == 0 and j == 0:
                        sem += f", w={SP[a]}"
                    if cb == nb - 1:
                        sem += f", s={PF[a]}"
                    g.e(f"MX{a}.{'MMZ' if j == 0 else 'MM'} acc{2 * cb + 1}, "
                        f"{g.desc(TD[a]['mm'], pb, BLK, BLK, BLK * 2, BF16)}{sem}")
                if j == last:                    # O / l -> O rows of block i (FP32)
                    g.e(f"li t1, {(2 << 7) | (TD[a]['stat'] << 9)}")
                    g.e(f"MX{a}.CFG t1, f0")
                    for cb in range(nb):
                        s_ = f", s={SD[a]}" if cb == nb - 1 else ""
                        g.e(f"MX{a}.ST {g.desc(TD[a]['st'], A['O'] + (i * BLK) * d * 4 + cb * 256, BLK, 64, d * 4, FP32)}, "
                            f"acc{2 * cb + 1}{s_}")
                    nsd[a] += 1
                steps[a].append(g.L)
    # interleave the two arrays step by step (each step is a few hundred cycles of array work)
    out = list(pro)
    k = [0, 0]
    while k[0] < len(steps[0]) or k[1] < len(steps[1]):
        for a in (0, 1):
            if k[a] < len(steps[a]):
                out += steps[a][k[a]]
                k[a] += 1
    out.append("    FENCE.ACC")
    for a in (0, 1):
        out += [f"    SEM.WAIT sem{SD[a]}"] * nsd[a]
        out += [f"    SEM.WAIT sem{PF[a]}"] * 2
        # SP: every ST signals once; RSCALE (j > 0) or the first PV MM (j = 0) takes it
    out.append("    wfi")
    return "\n".join(out) + "\n", A


def reference(q, k, v, causal=True, valid=None):
    T, d = q.shape
    s = (q.astype(np.float64) @ k.astype(np.float64).T) / np.sqrt(d)
    keep = np.tril(np.ones((T, T), bool)) if causal else np.ones((T, T), bool)
    if valid is not None:
        keep[:, valid:] = False
    s = np.where(keep, s, -np.inf)
    p = np.exp(s - s.max(1, keepdims=True))
    return (p / p.sum(1, keepdims=True)) @ v.astype(np.float64)


def run_attn(T=512, d=256, seed=3, timing=None, skew=None, causal=True, valid=None):
    import xcrysim as X
    from xcrysim import fp
    rng = np.random.default_rng(seed)
    q = fp.round_to(rng.standard_normal((T, d)), fp.BF16)
    k = fp.round_to(rng.standard_normal((T, d)), fp.BF16)
    v = fp.round_to(rng.standard_normal((T, d)), fp.BF16)
    src, A = gen_attn(T, d, skew, causal, valid)
    chip = X.Chip([X.assemble(src)], timing=timing)

    def put(addr, arr, dt):
        chip.mem.put(addr, fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt))
    put(A["Q"], q, fp.BF16); put(A["K"], k, fp.BF16); put(A["V"], v, fp.BF16)
    put(A["STINIT"], np.array([-np.inf, 0, 0, 0]), fp.FP32)
    vb = T if valid is None else valid
    put(A["BIAS"], np.where(np.arange(BLK) + T - BLK < vb, 0.0, -1e30), fp.FP32)
    cyc = chip.run()
    O = fp.from_bytes(chip.mem.get(A["O"], T * d * 4), fp.FP32, T * d).reshape(T, d)
    ref = reference(q, k, v, causal, valid)
    use = slice(0, T if valid is None else valid)
    err = float(np.max(np.abs(O[use] - ref[use])) / np.max(np.abs(ref[use])))
    n = T // BLK
    blocks = sum((i + 1) for i in range(n)) if causal else n * n
    macs = 2 * blocks * BLK * BLK * d     # computed blocks (incl. masked half)
    st = chip.tiles[0].stats
    return dict(T=T, d=d, cycles=cyc, err=err, per_token=cyc / T, sram=A["_end"],
                util_bf16=macs / (cyc * 2 * 4096 / 2), mx_busy=st["mx_busy"], chip=chip)


def tune_banks(T=256, d=256, timing=None):
    """0.3.5 (task 30): bank pass for attention prefill (xcc.banks.tune_skew on xcry_hpm7)."""
    from banks import tune_skew
    names = [k for k in layout(T, d) if not k.startswith("_")]

    def score(sk):
        r = run_attn(T, d, timing=timing, skew=sk)
        return r["chip"].tiles[0].stats["bank_conflict"], r["cycles"]
    return tune_skew(names, score)
