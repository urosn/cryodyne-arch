"""Whole Gated DeltaNet layer (Qwen3-Next-80B-A3B linear-attention block) on 24 K1 tiles (xcc 0.3.2).

Recurrent part: 32 value heads (d_k = d_v = 128). Each head runs the pipelined chunked schedule
of gdn_prefill with every input streamed from LPDDR5X by DMA.2D (prefetch 2 chunks ahead) and O and
the final state written back. 32 heads on 24 tiles: tiles 0-7 run two heads one after the other,
tiles 8-23 one head, so the layer time is set by the two-head tiles.

Projections (in_proj_qkvz 2048 -> 12288, in_proj_ba 2048 -> 64, out_proj 4096 -> 2048) are
measured with the xcc GEMM generator (FP8, all tiles) and added; conv1d, gated RMSNorm and
the gate math are VPU work that this file estimates rather than simulates.
"""
import re

import numpy as np

from gdn_prefill import gen_prefill, reference, C, D, BF16, FP32, _peer_base

DRAM = 0x80_0000_0000
HIDDEN, NV, NK = 2048, 32, 16


def head_io(h, T):
    """LPDDR5X addresses of head h (each head in its own 4 MB window)."""
    base = DRAM + h * (4 << 20)
    io, off = {}, 0
    for nm, nb in (("K", T * D * 2), ("V", T * D * 2), ("Q", T * D * 2), ("g", T * 4), ("beta", T * 4),
                   ("S0", D * D * 2), ("O", T * D * 4), ("Sout", D * D * 4)):
        off = (off + 255) // 256 * 256
        io[nm] = base + off
        off += nb
    assert off <= 4 << 20
    return io


def assign(heads=NV, tiles=24, split=False):
    """Work items per tile: a head number (whole head) or (head, half) for half of its value dimension.
    0.3.3 (task 17), split=True: every tile takes one whole head; the remaining heads are split in two
    halves (dv = 64) over the tiles that come last, so no tile runs two whole heads."""
    per = [[] for _ in range(tiles)]
    if not split or heads <= tiles:
        for h in range(heads):
            per[h % tiles].append(h)
        return per
    for h in range(tiles):
        per[h].append(h)
    halves = [(h, x) for h in range(tiles, heads) for x in (0, 1)]
    for i, it in enumerate(halves):
        per[tiles - 1 - i % tiles].append(it)
    return per


def item_io(it, T):
    """LPDDR5X addresses for a work item; a half head reads its V columns and S0 rows and writes its O
    columns and Sout rows (0.3.3)."""
    if isinstance(it, int):
        return head_io(it, T), D
    h, x = it
    io = dict(head_io(h, T))
    io["V"] += x * 128; io["O"] += x * 256; io["S0"] += x * 64 * D * 2; io["Sout"] += x * 64 * D * 4
    return io, 64


def gen_tile(T, hs, prio=None, prio_half=None, masks=None, tile=0):
    """masks (0.3.4): head -> NOC.MCAST mask of the two tiles of a split head; given, the halves share the inverse."""
    parts, A, As = [], None, []
    for i, it in enumerate(hs):
        io, dv = item_io(it, T)
        sh = None
        if masks and dv != D:                    # 0.3.5 (task 29): the partner tile receives the slot credits
            peer = [t for t in range(32) if masks[it[0]] >> t & 1 and t != tile % 32][0]
            sh = dict(h=it[1], mask=masks[it[0]], peer_base=_peer_base(tile // 32 * 32 + peer))
        src, A = gen_prefill(T, prio=prio if dv == D else prio_half, io=io, dv=dv, share=sh)
        As.append(A)
        for lab in set(re.findall(r"^(\w+):", src, re.M)):      # labels are per head
            src = re.sub(rf"\b{lab}\b", f"h{i}_{lab}", src)
        lines = src.splitlines()
        if i < len(hs) - 1:
            lines = [ln for ln in lines if ln.strip() != "wfi"]
        parts += lines
    if not hs:
        parts = ["    wfi"]
    return "\n".join(parts) + "\n", As


def tune_head(T, iters=4, timing=None):
    """Profile-guided merge order for one streamed head (same program shape on every tile)."""
    from gdn_prefill import profile
    best, prio, pr = None, None, None
    for _ in range(iters + 1):
        r = run_layer(T, heads=1, tiles=1, timing=timing, prio=pr, check=False)
        if best is None or r["cycles"] < best:
            best, prio = r["cycles"], pr
        pr = profile(r["chip"])
    return prio, best


def run_layer(T=512, heads=NV, tiles=24, seed=7, timing=None, check=True, prio=None, split=False, prio_half=None,
              share=False):
    import xcrysim as X
    from xcrysim import fp
    rng = np.random.default_rng(seed)
    per = assign(heads, tiles, split)
    masks = {}
    if share:                                    # 0.3.4: the two halves of a head share its inverse
        for t, hs in enumerate(per):
            for it in hs:
                if isinstance(it, tuple):
                    masks[it[0]] = masks.get(it[0], 0) | 1 << (t % 32)
    progs, As = [], []
    for t, hs in enumerate(per):
        src, A_ = gen_tile(T, hs, prio, prio_half, masks, t)
        As.append(A_)
        progs.append(X.assemble(src))
    chip = X.Chip(progs, dram_bytes=heads * (4 << 20), ntiles=tiles, timing=timing, trace=prio is None and heads == 1)
    data = {}
    for h in range(heads):
        io = head_io(h, T)
        S0 = fp.round_to(rng.standard_normal((D, D)) * 0.05, fp.BF16)
        k = rng.standard_normal((T, D)); k /= np.linalg.norm(k, axis=1, keepdims=True); k = fp.round_to(k, fp.BF16)
        v = fp.round_to(rng.standard_normal((T, D)), fp.BF16)
        q = fp.round_to(rng.standard_normal((T, D)) / np.sqrt(D), fp.BF16)
        gl = np.log(rng.uniform(0.85, 0.999, T)).astype(np.float32)
        beta = rng.uniform(0.1, 0.9, T).astype(np.float32)
        data[h] = (S0, k, v, q, gl, beta)
        for nm, arr, dt in (("K", k, fp.BF16), ("V", v, fp.BF16), ("Q", q, fp.BF16), ("S0", S0, fp.BF16),
                            ("g", gl, fp.FP32), ("beta", beta, fp.FP32)):
            chip.mem.put(io[nm], fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt))
    for t, hs in enumerate(per):                 # per-tile constants (identity, -1/0), loaded once per layer
        for A in As[t]:                          # (a whole head and a half head have different layouts)
            for nm, arr, dt in (("I", np.eye(C), fp.BF16), ("cst", np.array([-1.0, 0.0]), fp.FP32)):
                chip.mem.put(X.machine.REMOTE_BASE + t * X.machine.REMOTE_STRIDE + A[nm],
                             fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt))
    cyc = chip.run()
    err, errs = 0.0, []
    if check:
        for h in range(heads):
            io = head_io(h, T)
            S0, k, v, q, gl, beta = data[h]
            O = fp.from_bytes(chip.mem.get(io["O"], T * D * 4), fp.FP32, T * D).reshape(T, D)
            S = fp.from_bytes(chip.mem.get(io["Sout"], D * D * 4), fp.FP32, D * D).reshape(D, D)
            Or, Sr = reference(S0, k, v, q, gl, beta)
            e_h = max(float(np.max(np.abs(O - Or)) / np.max(np.abs(Or))),
                      float(np.max(np.abs(S - Sr)) / np.max(np.abs(Sr))))
            errs.append(e_h)
            err = max(err, e_h)
    tiles_cyc = [tl.stats.get("cycles", None) for tl in chip.tiles]
    dma = sum(tl.stats["dma_bytes"] for tl in chip.tiles)
    return dict(T=T, cycles=cyc, per_token=cyc / T, err=err, errs=errs, dma_bytes=dma, chip=chip, per=per)
