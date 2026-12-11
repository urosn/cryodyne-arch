"""SRAM bank assignment for Xcry tiles (xcc 0.3.2).

Tile SRAM: 32 banks of 80 KB, interleaved on 64 bytes (spec 0.3.1), so bank(addr) = (addr >> 6) & 31.
A port that streams rows of a matrix touches ceil(row_bytes / 64) banks per cycle; with a row
stride that is a multiple of 2 KB every row starts in the same bank, and two ports that stream
in step with the same bank phase collide on every cycle.

conflicts() counts colliding bank accesses for ports that run concurrently (one row per cycle);
assign() picks for every buffer a skew (0..31 x 64 B, added to its base) and, if allowed, pads its
row stride by 64 B, greedily, to minimise collisions within every group of concurrent streams.
The simulator does not charge bank conflicts yet (the counter xcry_hpm7 is specified); this is
the compiler pass with its own cost model.
"""
NB, LINE = 32, 64


def bank(addr):
    return (addr >> 6) & (NB - 1)


def stream(base, rows, row_bytes, stride):
    """Bank sets touched per cycle by a port reading one row per cycle."""
    out = []
    for r in range(rows):
        a = base + r * stride
        out.append({bank(a + k * LINE) for k in range((row_bytes + LINE - 1) // LINE)})
    return out


def conflicts(streams):
    """streams: list of per-cycle bank sets (run in step). Returns extra cycles from collisions."""
    extra = 0
    for t in range(max(len(s) for s in streams)):
        use = [0] * NB
        for s in streams:
            if t < len(s):
                for b in s[t]:
                    use[b] += 1
        extra += max(0, max(use) - 1)
    return extra


def skew(off, idx, align=256):
    """Allocator helper: align, then rotate the start bank of buffer idx (7 lines apart)."""
    off = (off + align - 1) // align * align
    return off + ((idx * 7) % NB) * LINE


def assign(buffers, groups, pad=True):
    """buffers: {name: dict(base, rows, row_bytes, stride)}; groups: lists of names that stream
    concurrently. Returns ({name: (skew_bytes, new_stride)}, conflicts_before, conflicts_after)."""
    def cost(cfg):
        tot = 0
        for gr in groups:
            ss = []
            for nm in gr:
                b = buffers[nm]
                sk, st = cfg.get(nm, (0, b["stride"]))
                ss.append(stream(b["base"] + sk, b["rows"], b["row_bytes"], st))
            tot += conflicts(ss)
        return tot
    before = cost({})
    cfg = {}
    for nm in sorted(buffers, key=lambda n: -sum(n in g for g in groups)):
        b = buffers[nm]
        best = None
        for st in ([b["stride"], b["stride"] + LINE] if pad else [b["stride"]]):
            for k in range(NB):
                trial = dict(cfg)
                trial[nm] = (k * LINE, st)
                c = cost(trial)
                if best is None or c < best[0] or (c == best[0] and st == b["stride"] and best[2] != b["stride"]):
                    best = (c, k * LINE, st)
        cfg[nm] = (best[1], best[2])
    return cfg, before, cost(cfg)


def attention_example(d=256, T=512):
    """Concurrent streams of one attention chunk step on both arrays (attn_prefill layout)."""
    from attn_prefill import layout
    A = layout(T, d, skew={})                  # 0.3.2 example: the layout before the 0.3.5 bank pass
    rb = 128                                   # 64 BF16 per row
    bufs = {
        "K0": dict(base=A["K"], rows=64, row_bytes=rb, stride=d * 2),          # MX0.LDW K_j^T
        "Q0": dict(base=A["Q"] + 64 * d * 2, rows=64, row_bytes=rb, stride=d * 2),   # MX0.MM Q_i
        "K1": dict(base=A["K"] + 64 * d * 2, rows=64, row_bytes=rb, stride=d * 2),   # MX1.LDW K_j'^T
        "Q1": dict(base=A["Q"] + 128 * d * 2, rows=64, row_bytes=rb, stride=d * 2),  # MX1.MM Q_i'
        "V0": dict(base=A["V"], rows=64, row_bytes=rb, stride=d * 2),          # MX0.LDW V_j
        "P1": dict(base=A["P10"], rows=64, row_bytes=rb, stride=128),          # MX1.MM P
        "O0": dict(base=A["O"], rows=64, row_bytes=256, stride=d * 4),         # MX0.ST O (FP32)
    }
    groups = [["K0", "Q0", "K1", "Q1"], ["V0", "P1", "O0", "Q0"]]
    return assign(bufs, groups)


def tune_skew(names, score, cands=(0, 64, 128, 192, 256, 512, 1024), rounds=1):
    """0.3.5 (task 30): the bank pass of gdn_prefill.tune_banks for any kernel. score(skew) returns a
    tuple to minimise, e.g. (bank-conflict cycles from xcry_hpm7, cycles). For every buffer in turn keep the
    skew (bytes before it) that scores best. Returns (skew, score before, score after)."""
    best, sk = score({}), {}
    first = best
    for _ in range(rounds):
        for nm in names:
            for c in cands[1:]:
                trial = dict(sk, **{nm: c})
                sc = score(trial)
                if sc < best:
                    best, sk = sc, trial
    return sk, first, best
