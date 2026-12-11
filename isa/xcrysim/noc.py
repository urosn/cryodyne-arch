"""0.3.2: NoC, LPDDR5X controller and chip-link contention model for xcrysim (timing key noc_model = "mesh").

The 0.3.1 simulator gave every tile a fixed 50 B/cycle share of LPDDR5X and an uncongested NoC.
This model reserves every resource a transfer crosses:
  * mesh links, one per direction between neighbouring routers (noc_bytes_per_cycle, XY routing),
  * 8 LPDDR5X controllers, 4 on the north and 4 on the south edge (lpddr_bytes_per_cycle / 8 each),
    each attached to the router of its column by one port (mc_attach_bytes_per_cycle),
  * chip links between chips (c2c_ports x c2c_bytes_per_cycle, latency c2c_latency), entered at a
    port router on the west edge.
LPDDR addresses are hashed over the 8 controllers on 256-byte granules, so a streaming transfer puts
1/8 of its bytes on each controller and its path. Every resource serves transfers in order of
arrival: a transfer that needs b bytes of resource r finishes there at max(now, free[r]) + b / bw[r];
the transfer ends when its slowest resource is done, plus hop latency. This is an estimate (no
packet-level arbitration), meant to find bottlenecks, not to give cycle-exact numbers.
"""
import math


class Fabric:
    def __init__(self, T, tpc, cols, chips):
        self.T, self.tpc, self.cols, self.chips = T, tpc, cols, chips
        self.rows = math.ceil(tpc / cols)
        self.free = {}
        self.bytes = {}
        n = 4
        self.mc_cols = [min(cols - 1, int((k + 0.5) * cols / n)) for k in range(n)]   # 6 columns -> 0, 2, 3, 5
        self.port = (self.rows // 2, 0)                                              # chip-link port router

    def xy(self, t):
        return divmod(t, self.cols)

    def path(self, chip, a, b):
        """Directed mesh links from router a to router b (XY: first along the row, then the column)."""
        (r0, c0), (r1, c1) = a, b
        out = []
        c = c0
        while c != c1:
            n = c + (1 if c1 > c else -1)
            out.append(("L", chip, r0, c, r0, n)); c = n
        r = r0
        while r != r1:
            n = r + (1 if r1 > r else -1)
            out.append(("L", chip, r, c1, n, c1)); r = n
        return out

    def _bw(self, res):
        k = res[0]
        if k == "L":
            return self.T["noc_bytes_per_cycle"]
        if k == "MC":
            return self.T["lpddr_bytes_per_cycle"] / 8
        if k == "MA":
            return self.T["mc_attach_bytes_per_cycle"]
        if k == "C2C":
            return self.T["c2c_ports"] * self.T["c2c_bytes_per_cycle"]
        raise KeyError(res)

    def _dram_legs(self, chip, router, to_dram, shares=None):
        """Resources and byte shares (1/8 each, or the address shares of task 61) between a router and the 8
        controllers of a chip."""
        legs = []
        for k in range(8):
            north = k < 4
            col = self.mc_cols[k % 4]
            edge = (0 if north else self.rows - 1, col)
            p = self.path(chip, router, edge) if to_dram else self.path(chip, edge, router)
            sh = 1 / 8 if shares is None else shares[k]
            if sh:
                legs.append((p + [("MA", chip, k, to_dram), ("MC", chip, k)], sh, len(p) + 1))
        return legs

    def legs(self, src, dst, shares=None):
        """src / dst: ("sram", global_tile) or ("dram", chip). Returns [(resources, share, hops)].
        shares: bytes per LPDDR5X controller / total (task 61), None = 1/8 each."""
        def where(x):
            return x[1] // self.tpc if x[0] == "sram" else x[1]
        cs, cd = where(src), where(dst)
        if cs != cd:                                   # over the chip link
            a = self.legs(src, ("port", cs))
            b = self.legs(("port", cd), dst)
            out = []
            for ra, sa, ha in a:
                for rb, sb, hb in b:
                    out.append((ra + [("C2C", cs, cd)] + rb, sa * sb, ha + hb + 1))
            return out
        chip = cs
        def router(x):
            if x[0] == "port":
                return self.port
            return self.xy(x[1] % self.tpc)
        if src[0] == "dram" and dst[0] == "dram":
            return [([("MC", chip, k)], 1 / 8, 0) for k in range(8)]
        if src[0] == "dram":
            return self._dram_legs(chip, router(dst), False, shares)
        if dst[0] == "dram":
            return self._dram_legs(chip, router(src), True, shares)
        p = self.path(chip, router(src), router(dst))
        return [(p, 1.0, len(p))]

    def transfer(self, now, src, dst, nbytes, shares=None):
        """Reserve resources for nbytes from src to dst starting at cycle now; returns duration in cycles."""
        need = {}
        hops = 0
        for res, share, h in self.legs(src, dst, shares):
            hops = max(hops, h)
            for r in res:
                need[r] = need.get(r, 0) + nbytes * share
        end = now
        for r, b in need.items():
            e = max(now, self.free.get(r, 0)) + b / self._bw(r)
            self.free[r] = e
            self.bytes[r] = self.bytes.get(r, 0) + b
            end = max(end, e)
        lat = hops * self.T["noc_hop_latency"]
        if any(r[0] == "C2C" for r in need):
            lat += self.T["c2c_latency"]
        return math.ceil(end - now) + lat

    def hottest(self, cycles, k=5):
        """Most loaded resources: (resource, bytes, utilisation over the run)."""
        out = [(r, b, b / (self._bw(r) * max(1, cycles))) for r, b in self.bytes.items()]
        return sorted(out, key=lambda x: -x[2])[:k]


def dram_controller(off, T):
    """Task 61: LPDDR5X controller of a 256-byte granule at chip DRAM offset off. dram_hash "none": off[10:8]
    (8 x 256 B interleave, as rtl/xcry_mc_stub.v); "xor": off[10:8] ^ off[13:11] ^ off[16:14], so rows with a
    2-KB (or 16-KB) stride spread over the 8 controllers."""
    k = (off >> 8) & 7
    if T.get("dram_hash", "none") == "xor":
        k ^= ((off >> 11) & 7) ^ ((off >> 14) & 7)
    return k


def dram_shares(regions, T):
    """Byte share per controller of the DRAM regions of a transfer (row segments when the region has them)."""
    import numpy as np
    cnt = np.zeros(8)
    for r in regions:
        segs = list(zip(r.rows[0].tolist(), [r.rows[1]] * len(r.rows[0]))) if r.rows is not None else [(r[1], r[2] - r[1])]
        for a, w in segs:
            g = a
            while g < a + w:
                e = min(a + w, (g // 256 + 1) * 256)
                cnt[dram_controller(g, T)] += e - g
                g = e
    tot = cnt.sum()
    return (cnt / tot).tolist() if tot else None
