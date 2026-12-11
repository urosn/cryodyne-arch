"""Causal GQA attention prefill with K / V streamed from LPDDR5X (xcc 0.3.3, task 18).

Qwen3-Next full attention: 16 query heads of d = 256 share 2 K/V heads (G = 8 query heads per K/V head).
The new T tokens follow a context of CTX tokens whose K / V are already in LPDDR5X; nothing of the
context has to fit in tile SRAM, so the context length is bounded by LPDDR5X only.

One tile takes one K/V head and a list of 64-row query blocks. For every query block i and every pair
of query heads (h on MX0, h + 1 on MX1) the K / V chunks j = 0 .. CTX/64 + i stream through a ring of
RING slots in tile SRAM, loaded by DMA.2D two chunks ahead; both arrays use the same chunk at the same
time, so one K/V load serves two query heads. The per-head step is the FlashAttention step of
attn_prefill.py (S = Q K^T, OSM epilogue, RSCALE, O += P V, NORM at the end).

Why pairs and not all G heads: the output of one head (64 x 256 FP32) takes four of the eight 64 x 64
accumulator tiles of an array; the scores take a fifth. Two heads at a time, one per array, is what the
accumulators hold, so K / V are read G / 2 = 4 times per query block instead of G = 8 times.

Semaphores: per array a: SP 1+4a (P written), PF 2+4a (P buffer free), SD 3+4a (block output stored),
OF 4+4a (output buffer free); 9 / 10 statistics initialised (per array), 11 K/V arrived, 12 / 13 K/V slot
free (per array), 14 Q arrived, 16 / 17 query block finished (per array).
"""
import numpy as np

from gdn_prefill import Gen, BF16, FP32

BLK = 64
DRAM = 0x80_0000_0000
RING = 4                     # K / V chunk slots in tile SRAM
AHEAD = 2                    # chunks loaded ahead


PAD = {"KV": 64, "Q": 64, "O": 64}   # 0.3.6 (task 34): extra bytes per row of the K/V ring ("KV"), Q ("Q") and O ("O") buffers
BANK_SKEW = {"V0": 192, "P00": 192, "P01": 192, "O01": 1024, "P10": 512, "P11": 192, "O11": 1024}   # 0.3.7 (task 40): tune_banks(pad=PAD) with the per-cycle bank model


def layout(G, d, skew=None, pad=None):
    A, off = {}, 0

    sk = BANK_SKEW if skew is None else skew
    pd = PAD if pad is None else pad
    kvs, qs, os_ = d * 2 + pd.get("KV", 0), d * 2 + pd.get("Q", 0), d * 4 + pd.get("O", 0)
    A["_kvs"], A["_qs"], A["_os"] = kvs, qs, os_

    def take(nm, nb):
        nonlocal off
        off = (off + 255) // 256 * 256 + sk.get(nm, 0)
        A[nm] = off
        off += nb
    for r in range(RING):
        take(f"K{r}", BLK * kvs)
        take(f"V{r}", BLK * kvs)
    for b in (0, 1):
        take(f"Q{b}", 2 * BLK * qs)          # Q of one work item: one query block, two heads (double buffer)
        take(f"STAT{b}", 2 * BLK * 16)
    for a in (0, 1):
        for p in (0, 1):
            take(f"P{a}{p}", BLK * BLK * 2)
            take(f"O{a}{p}", BLK * os_)
    take("STINIT", 16)
    A["_end"] = off
    return A


def lp_layout(T, ctx, d, G, kvh=2):
    """LPDDR5X layout: K, V of every K/V head ((ctx + T) x d BF16), Q and O of every query head (T x d)."""
    L, off = {}, 0
    for h in range(kvh):
        for nm in ("K", "V"):
            L[f"{nm}{h}"] = DRAM + off; off += (ctx + T) * d * 2
    for h in range(kvh * G):
        L[f"Q{h}"] = DRAM + off; off += T * d * 2
        L[f"O{h}"] = DRAM + off; off += T * d * 4
    L["_bytes"] = off
    return L


def gen_gqa(T, ctx, d, G, kv, items, L, skew=None, pad=None):
    """items: work items (query block i, head pair hp) of K/V head kv, in order."""
    assert d % 64 == 0 and d // 64 <= 4 and G % 2 == 0 and ctx % BLK == 0
    A = layout(G, d, skew, pad)
    KS, QS, OS = A["_kvs"], A["_qs"], A["_os"]
    nb, cc = d // 64, ctx // BLK
    g = Gen()
    TD = {0: dict(ldw=0, mm=1, st=2, stat=3), 1: dict(ldw=4, mm=5, st=6, stat=7)}
    SP, PF, SD, OF = {0: 1, 1: 5}, {0: 2, 1: 6}, {0: 3, 1: 7}, {0: 4, 1: 8}
    SI, SKV, SFREE, SQ = {0: 9, 1: 10}, 11, {0: 12, 1: 13}, 14
    e = g.e
    g.L.append(f"# xcc attn_gqa: K/V head {kv}, {G} query heads, d = {d}, context {ctx} + {T} new tokens, "
               f"items (block, head pair) {items}")
    e(f"fli f1, 1/sqrt({d})")
    for a in (0, 1):
        e(f"SEM.SIGNAL sem{PF[a]}"); e(f"SEM.SIGNAL sem{PF[a]}")
        e(f"SEM.SIGNAL sem{OF[a]}"); e(f"SEM.SIGNAL sem{OF[a]}")
    n_dma = [0]
    # DMA descriptors use td0 / td4 (dst / src); the arrays use their own registers, so they are re-set each time

    def dma(dst, src, rows, cols, sd, ss, dt, s=None, w=None):
        t = f"DMA.2D {g.desc(0, dst, rows, cols, sd, dt)}, {g.desc(4, src, rows, cols, ss, dt)}"
        if s:
            t += f", s={s}"
        if w:
            t += f", w={w}"
        e(t)
        n_dma[0] += 1
        g.td[0] = {}; g.td[4] = {}              # td0 / td4 are also array registers: force re-set

    seq = []                                     # (i, pair, j, slot) in issue order
    for bi, (i, hp) in enumerate(items):
        for j in range(cc + i + 1):
            seq.append((bi, i, hp, j))
    loads = []                                   # (j, slot) per entry of seq
    for k, (bi, i, hp, j) in enumerate(seq):
        loads.append((j, k % RING))

    def load(k):                                 # K/V chunk for seq[k] into its slot
        j, r = loads[k]
        prev = k - RING
        if prev >= 0:                            # slot was used by seq[prev]: both arrays must release it
            e(f"SEM.WAIT sem{SFREE[0]}"); e(f"SEM.WAIT sem{SFREE[1]}")
        for nm in ("K", "V"):
            dma(A[f"{nm}{r}"], L[f"{nm}{kv}"] + j * BLK * d * 2, BLK, d, KS, d * 2, BF16, s=SKV)

    def load_q(bi, i, hp):
        b = bi % 2
        for a in (0, 1):
            q = kv * G + 2 * hp + a
            dma(A[f"Q{b}"] + a * BLK * QS, L[f"Q{q}"] + i * BLK * d * 2, BLK, d, QS, d * 2, BF16, s=SQ)
        for a in (0, 1):                         # statistics of head 2 hp + a on array a: m = -inf, l = 0
            dma(A[f"STAT{b}"] + a * BLK * 16, A["STINIT"], BLK, 4, 16, 0, FP32, s=SI[a])

    QFREE = {0: 16, 1: 17}                       # array a has finished every read of a query block
    nblk = len(items)
    load_q(0, *items[0])
    for k in range(min(AHEAD, len(seq))):
        load(k)
    out_n = {0: 0, 1: 0}
    for k, (bi, i, hp, j) in enumerate(seq):
        b = bi % 2
        if j == 0:
            e(f"SEM.WAIT sem{SQ}"); e(f"SEM.WAIT sem{SQ}")
            if bi + 1 < nblk:                    # prefetch the next item's Q; its buffer was used by item bi - 1
                if bi >= 1:
                    e(f"SEM.WAIT sem{QFREE[0]}"); e(f"SEM.WAIT sem{QFREE[1]}")
                load_q(bi + 1, *items[bi + 1])
        if k + AHEAD < len(seq):
            load(k + AHEAD)
        e(f"SEM.WAIT sem{SKV}"); e(f"SEM.WAIT sem{SKV}")
        r = loads[k][1]
        last_j = cc + i
        g.L.append(f"# block {i}, heads {2 * hp}/{2 * hp + 1}, chunk {j} (slot {r})")
        for a in (0, 1):
            h = 2 * hp + a
            stat = (A[f"STAT{b}"] + a * BLK * 16, BLK, 4, 16, FP32)
            sacc = 2 * (j % 2)
            pb = A[f"P{a}{j % 2}"]
            for c in range(nb):                  # S = Q K_j^T
                e(f"MX{a}.LDW {g.desc(TD[a]['ldw'], A[f'K{r}'] + c * 128, BLK, 64, KS, BF16, 1)}")
                e(f"MX{a}.SWAP")
                e(f"MX{a}.{'MMZ' if c == 0 else 'MM'} acc{sacc}, "
                  f"{g.desc(TD[a]['mm'], A[f'Q{b}'] + a * BLK * QS + c * 128, BLK, 64, QS, BF16)}")
            tds = g.desc(TD[a]["stat"], *stat)
            e(f"li t1, {64 | (1 << 7) | (TD[a]['stat'] << 9) | ((1 if j == last_j else 0) << 16)}")
            e(f"MX{a}.CFG t1, f1" + (f", w={SI[a]}" if j == 0 else ""))   # statistics initialised
            e(f"MX{a}.ST {g.desc(TD[a]['st'], pb, BLK, BLK, BLK * 2, BF16)}, acc{sacc}, s={SP[a]}, w={PF[a]}")
            if j > 0:
                for c in range(nb):              # O *= alpha
                    e(f"MX{a}.RSCALE {tds}, acc{2 * c + 1}" + (f", w={SP[a]}" if c == 0 else ""))
            for c in range(nb):                  # O += P V_j
                e(f"MX{a}.LDW {g.desc(TD[a]['ldw'], A[f'V{r}'] + c * 128, BLK, 64, KS, BF16)}")
                e(f"MX{a}.SWAP")
                sem = ""
                if c == 0 and j == 0:
                    sem += f", w={SP[a]}"
                if c == nb - 1:
                    sem += f", s={PF[a]}"
                e(f"MX{a}.{'MMZ' if j == 0 else 'MM'} acc{2 * c + 1}, {g.desc(TD[a]['mm'], pb, BLK, BLK, BLK * 2, BF16)}{sem}")
            if j == last_j:                      # O / l of head h, block i -> output buffer -> LPDDR5X
                ob = A[f"O{a}{out_n[a] % 2}"]
                e(f"li t1, {(2 << 7) | (TD[a]['stat'] << 9)}")
                e(f"MX{a}.CFG t1, f0")
                for c in range(nb):
                    s_ = f", s={SD[a]}" if c == nb - 1 else ""
                    w_ = f", w={OF[a]}" if c == 0 else ""
                    e(f"MX{a}.ST {g.desc(TD[a]['st'], ob + c * 256, BLK, 64, OS, FP32)}, acc{2 * c + 1}{s_}{w_}")
                dma(L[f"O{kv * G + h}"] + i * BLK * d * 4, ob, BLK, d, d * 4, OS, FP32, s=OF[a], w=SD[a])
                out_n[a] += 1
        for a in (0, 1):                         # MX queues run in order: these complete after the reads above
            e("li t1, 0")
            e(f"MX{a}.CFG t1, f0, s={SFREE[a]}")
            if j == cc + i:
                e(f"MX{a}.CFG t1, f0, s={QFREE[a]}")
    e("FENCE.ACC")
    e("wfi")
    return "\n".join(g.L) + "\n", A


def reference(q, k, v, ctx):
    """q: T x d (new tokens at positions ctx..), k, v: (ctx + T) x d."""
    T, d = q.shape
    s = (q.astype(np.float64) @ k.astype(np.float64).T) / np.sqrt(d)
    pos = ctx + np.arange(T)[:, None]
    s = np.where(np.arange(ctx + T)[None, :] <= pos, s, -np.inf)
    p = np.exp(s - s.max(1, keepdims=True))
    return (p / p.sum(1, keepdims=True)) @ v.astype(np.float64)


def assign(T, ctx, tiles, G=8, kvh=2):
    """Work items (query block, head pair) of each K/V head over tiles // kvh tiles, balanced by chunk
    count (greedy, longest first); a tile runs its items in block order."""
    per = tiles // kvh
    nq, cc = T // BLK, ctx // BLK
    out = []
    for kv in range(kvh):
        load = [0] * per
        bl = [[] for _ in range(per)]
        for i, hp in sorted([(i, hp) for i in range(nq) for hp in range(G // 2)], key=lambda x: -(cc + x[0] + 1)):
            t = min(range(per), key=lambda t: load[t])
            bl[t].append((i, hp)); load[t] += cc + i + 1
        for t in range(per):
            out.append((kv, sorted(bl[t])))
    return out


def run_gqa(T=512, ctx=0, d=256, G=8, tiles=24, kvh=2, seed=3, timing=None, check=True, skew=None, pad=None):
    import xcrysim as X
    from xcrysim import fp
    rng = np.random.default_rng(seed)
    L = lp_layout(T, ctx, d, G, kvh)
    work = assign(T, ctx, tiles, G, kvh)
    progs = [X.assemble(gen_gqa(T, ctx, d, G, kv, qb, L, skew, pad)[0]) if qb else X.assemble("    wfi\n") for kv, qb in work]
    A = layout(G, d, skew, pad)
    chip = X.Chip(progs, dram_bytes=L["_bytes"], ntiles=tiles, timing=timing)

    def put(addr, arr, dt, tile=0):
        chip.mem.put(addr, fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt), tile)
    data = {}
    for h in range(kvh):
        k = fp.round_to(rng.standard_normal((ctx + T, d)), fp.BF16)
        v = fp.round_to(rng.standard_normal((ctx + T, d)), fp.BF16)
        put(L[f"K{h}"], k, fp.BF16); put(L[f"V{h}"], v, fp.BF16)
        data[h] = (k, v)
    qs = {}
    for qh in range(kvh * G):
        qs[qh] = fp.round_to(rng.standard_normal((T, d)), fp.BF16)
        put(L[f"Q{qh}"], qs[qh], fp.BF16)
    for t in range(tiles):
        put(X.machine.REMOTE_BASE + t * X.machine.REMOTE_STRIDE + A["STINIT"], np.array([-np.inf, 0, 0, 0]), fp.FP32)
    cyc = chip.run()
    err = 0.0
    if check:
        for qh in range(kvh * G):
            k, v = data[qh // G]
            O = fp.from_bytes(chip.mem.get(L[f"O{qh}"], T * d * 4), fp.FP32, T * d).reshape(T, d)
            ref = reference(qs[qh], k, v, ctx)
            err = max(err, float(np.max(np.abs(O - ref)) / np.max(np.abs(ref))))
    dma = sum(tl.stats["dma_bytes"] for tl in chip.tiles)
    busy = [tl.stats["mx_busy"] for tl in chip.tiles]
    return dict(T=T, ctx=ctx, cycles=cyc, err=err, dma_bytes=dma, mx_busy=busy, chip=chip, sram=A["_end"])


def tune_banks(T=256, ctx=256, d=256, G=4, tiles=2, timing=None, pad=None):
    """0.3.5 (task 30): bank pass for GQA prefill with streamed K/V (conflict cycles summed over tiles)."""
    from banks import tune_skew
    names = [k for k in layout(G, d) if not k.startswith("_")]

    def score(sk):
        r = run_gqa(T, ctx, d, G, tiles, timing=timing, check=False, skew=sk, pad=pad)
        return sum(tl.stats["bank_conflict"] for tl in r["chip"].tiles), r["cycles"]
    return tune_skew(names, score)


if __name__ == "__main__":
    for ctx in (0, 2048):
        r = run_gqa(512, ctx, tiles=4)
        print(ctx, r["cycles"], f"{r['err']:.2e}", r["dma_bytes"], r["sram"])
