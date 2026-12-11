"""Funkcionalni i vremenski simulator cipa D-48 (K1-22rD-48) za ISA Xcry 0.2.

Model:
  - svako polje ima jezgro (1 instrukcija po taktu), DMA, dva sistolicka niza (MX0, MX1),
    VPU i STU (sinhroni: jezgro ceka), 15 semafora (sem0 je nulti), 2,5 MB SRAM-a;
  - asinhroni nalog (format A) ulazi u red svoje jedinice; krece kad je na celu reda,
    kad je jedinica slobodna i kad semafor w > 0 (pa ga umanji); ulaze cita na pocetku,
    izlaze pise na kraju i tada uvecava semafor s;
  - detektor trka: dok je nalog u letu, nijedan drugi nalog ni pristup jezgra ne sme
    da pise ono sto on cita ni da dira ono sto on pise (HazardError);
  - zastoj: niko ne moze da napreduje, a posao nije gotov (DeadlockError).
Vremenski parametri su procene iz xcry.yaml (timing).
"""
import math
import numpy as np
from . import fp
from .asm import YAML

SRAM_SIZE = 0x280000
REMOTE_BASE = 0x01_0000_0000
REMOTE_STRIDE = 0x0100_0000
DRAM_BASE = 0x80_0000_0000
T = YAML["timing"]


class HazardError(Exception):
    pass


class DeadlockError(Exception):
    pass


class SimError(Exception):
    pass


# ------------------------------------------------------------ deskriptor
class Desc:
    __slots__ = ("base", "rows", "cols", "stride", "dt", "layout", "scaleoff")

    def __init__(self, base=0, rows=0, cols=0, stride=0, dt=0, layout=0, scaleoff=0):
        self.base, self.rows, self.cols, self.stride = base, rows, cols, stride
        self.dt, self.layout, self.scaleoff = dt, layout, scaleoff

    def copy(self):
        return Desc(self.base, self.rows, self.cols, self.stride, self.dt, self.layout, self.scaleoff)

    @property
    def T(self):
        return bool(self.layout & 1)

    def __repr__(self):
        return (f"Desc(base=0x{self.base:x}, {self.rows}x{self.cols}, stride={self.stride}, "
                f"{fp.NAMES.get(self.dt, self.dt)}{', T' if self.T else ''})")


# ------------------------------------------------------------ memorija
class Memory:
    def __init__(self, ntiles, dram_bytes):
        self.sram = [bytearray(SRAM_SIZE) for _ in range(ntiles)]
        self.dram = bytearray(dram_bytes)
        self.ntiles = ntiles

    def resolve(self, addr, tile):
        """40-bitna adresa -> (kljuc, bafer, pomeraj)."""
        if addr < SRAM_SIZE:
            return ("sram", tile), self.sram[tile], addr
        if REMOTE_BASE <= addr < REMOTE_BASE + self.ntiles * REMOTE_STRIDE:
            t = (addr - REMOTE_BASE) // REMOTE_STRIDE
            off = (addr - REMOTE_BASE) % REMOTE_STRIDE
            if off >= SRAM_SIZE:
                raise SimError(f"adresa 0x{addr:x} je izvan SRAM-a polja {t}")
            return ("sram", t), self.sram[t], off
        if addr >= DRAM_BASE:
            off = addr - DRAM_BASE
            if off >= len(self.dram):
                raise SimError(f"adresa 0x{addr:x} je izvan simulirane LPDDR5X")
            return ("dram",), self.dram, off
        raise SimError(f"adresa 0x{addr:x} ne pripada nijednoj oblasti")

    # --- tenzori po deskriptoru
    def span(self, d):
        """Granice oblasti koju deskriptor zauzima (konzervativno)."""
        eb = fp.elem_bytes(d.dt)
        if d.T:
            n = (d.cols - 1) * d.stride + math.ceil(d.rows * eb)
        else:
            n = (d.rows - 1) * d.stride + math.ceil(d.cols * eb)
        if d.rows == 0 or d.cols == 0:
            n = 0
        regs = [(d.base, d.base + n)]
        if fp.is_packed(d.dt):
            ns = d.rows * d.cols // fp.BLOCK[d.dt]
            regs.append((d.base + d.scaleoff, d.base + d.scaleoff + ns))
        return regs

    def regions(self, d, tile):
        out = []
        for k, (a, b) in enumerate(self.span(d)):
            if b <= a:
                continue
            key, _, off = self.resolve(a, tile)
            r = Region((key, off, off + (b - a)))
            if k == 0 and d.rows and d.cols:     # 0.3: exact row segments for strided blocks
                eb = fp.elem_bytes(d.dt)
                outer, inner = (d.cols, d.rows) if d.T else (d.rows, d.cols)
                w = math.ceil(inner * eb)
                if d.stride > w and outer > 1:
                    r.rows = (off + np.arange(outer, dtype=np.int64) * d.stride, w)
            out.append(r)
        return out

    def read(self, d, tile):
        key, buf, off = self.resolve(d.base, tile)
        R, C = d.rows, d.cols
        if R == 0 or C == 0:
            return np.zeros((R, C), np.float32)
        if fp.is_packed(d.dt):
            if d.T:
                raise SimError("FP4 ne podrzava raspored T")
            rb = C // 2
            e = b"".join(bytes(buf[off + r * d.stride: off + r * d.stride + rb]) for r in range(R))
            ns = R * C // fp.BLOCK[d.dt]
            s = bytes(buf[off + d.scaleoff: off + d.scaleoff + ns])
            return fp.unpack_fp4(e, s, R * C, d.dt).reshape(R, C)
        eb = int(fp.elem_bytes(d.dt))
        outer, inner = (C, R) if d.T else (R, C)
        rows = [fp.from_bytes(buf[off + i * d.stride: off + i * d.stride + inner * eb], d.dt, inner) for i in range(outer)]
        a = np.stack(rows)
        return a.T.copy() if d.T else a

    def write(self, d, tile, arr):
        arr = np.asarray(arr, np.float32).reshape(d.rows, d.cols)
        key, buf, off = self.resolve(d.base, tile)
        if d.rows == 0 or d.cols == 0:
            return
        if fp.is_packed(d.dt):
            e, s = fp.pack_fp4(arr.reshape(-1), d.dt)
            rb = d.cols // 2
            for r in range(d.rows):
                buf[off + r * d.stride: off + r * d.stride + rb] = e[r * rb:(r + 1) * rb]
            buf[off + d.scaleoff: off + d.scaleoff + len(s)] = s
            return
        eb = int(fp.elem_bytes(d.dt))
        a = arr.T if d.T else arr
        for i in range(a.shape[0]):
            o = off + i * d.stride
            buf[o:o + a.shape[1] * eb] = fp.to_bytes(a[i], d.dt)

    def elem_addr(self, d, idx):
        r, c = divmod(idx, d.cols)
        eb = int(fp.elem_bytes(d.dt))
        return d.base + (c * d.stride + r * eb if d.T else r * d.stride + c * eb)

    # pomocno za domacina
    def put(self, addr, data, tile=0):
        _, buf, off = self.resolve(addr, tile)
        buf[off:off + len(data)] = data

    def get(self, addr, n, tile=0):
        _, buf, off = self.resolve(addr, tile)
        return bytes(buf[off:off + n])


class Region(tuple):
    """(kljuc, od, do) + opciono tacni segmenti redova (0.3), da detektor ne javlja lazne trke."""
    rows = None


def _seg_overlap(x, y):
    xs, xw = x.rows if x.rows is not None else (np.array([x[1]], np.int64), x[2] - x[1])
    ys, yw = y.rows if y.rows is not None else (np.array([y[1]], np.int64), y[2] - y[1])
    ys = np.sort(ys)
    # za svaki segment iz x: najblizi y segment koji pocinje pre kraja x segmenta
    j = np.searchsorted(ys, xs + xw, side="left") - 1
    ok = j >= 0
    hit = ok & (ys[np.clip(j, 0, None)] + yw > xs)
    if hit.any():
        i = int(np.argmax(hit))
        return int(max(xs[i], ys[j[i]])), int(min(xs[i] + xw, ys[j[i]] + yw))
    return None


def _overlap(ra, rb):
    for ra_ in ra:
        ka, a0, a1 = ra_
        for rb_ in rb:
            kb, b0, b1 = rb_
            if ka == kb and a0 < b1 and b0 < a1:
                if getattr(ra_, "rows", None) is None and getattr(rb_, "rows", None) is None:
                    return (ka, max(a0, b0), min(a1, b1))
                ov = _seg_overlap(ra_ if isinstance(ra_, Region) else Region(ra_),
                                  rb_ if isinstance(rb_, Region) else Region(rb_))
                if ov:
                    return (ka, ov[0], ov[1])
    return None


# ------------------------------------------------------------ nalog u letu
class Op:
    _id = 0

    def __init__(self, tile, unit, ins, issue_t):
        Op._id += 1
        self.id, self.tile, self.unit, self.ins, self.issue_t = Op._id, tile, unit, ins, issue_t
        self.w = ins.args["_f"].get("w", 0)
        self.s = ins.args["_f"].get("s", 0)
        self.snap = {}          # deskriptori i registri uhvaceni pri izdavanju
        self.reads, self.writes = [], []
        self.start = self.end = None
        self.apply = None       # funkcija koja upisuje rezultat na kraju
        self.signal_tiles = None

    def __repr__(self):
        return f"[polje {self.tile}, {self.unit}, red {self.ins.line}: {self.ins.text}]"


# ------------------------------------------------------------ polje
class Tile:
    def __init__(self, chip, idx, prog, labels):
        self.chip, self.idx = chip, idx
        self.prog, self.labels = prog, labels
        self.pc = 0
        self.x = [0] * 32
        self.f = np.zeros(32, np.float32)
        self.v = np.zeros((32, 64), np.float32)
        self.vl = 64
        self.td = [Desc() for _ in range(8)]
        self.sem = [0] * 16
        self.queues = {"DMA": [], "MX0": [], "MX1": [], "MX0.D": [], "MX1.D": [], "STU": []}
        self.res_free = {"DMA": 0, "MX0.load": 0, "MX0.pipe": 0, "MX0.drain": 0, "MX1.load": 0, "MX1.pipe": 0,
                         "MX1.drain": 0, "STU": 0}
        self.res_last = {}      # poslednji nalog koji drzi resurs (za MX.SWAP)
        self.mx = [dict(active=np.zeros((64, 64), np.float32), shadow=np.zeros((64, 64), np.float32),
                        acc=[np.zeros((256, 64), np.float32) for _ in range(2)],
                        cfg=dict(act=0, bias=None, scale=1.0)) for _ in range(2)]
        self.stu = None
        self.stu_td = None
        self.busy_until = 0
        self.halted = prog is None or len(prog) == 0
        self.stall = ""
        self.mcast = 0
        self.stats = dict(instr=0, mx_busy=[0, 0], mx_macs=[0, 0], dma_busy=0, dma_bytes=0, vpu=0, stu=0, stu_busy=0)

    def xr(self, r):
        return self.x[r] & 0xFFFFFFFF

    def setx(self, r, val):
        if r:
            self.x[r] = val & 0xFFFFFFFF

    def sx(self, r):
        v = self.x[r] & 0xFFFFFFFF
        return v - (1 << 32) if v & 0x80000000 else v

    def idle(self):
        return all(not q for q in self.queues.values()) and not any(
            o.tile == self.idx for o in self.chip.inflight)


# ------------------------------------------------------------ cip
class Chip:
    def __init__(self, programs, dram_bytes=32 << 20, ntiles=None, trace=False, timing=None, mesh_cols=None):
        """programs: lista (instrukcije, labele) po polju; None = polje ne radi.
        timing: zamene za YAML timing (npr. dict(mx_pipelined=False) daje vremenski model 0.2)."""
        self.T = dict(T, **(timing or {}))
        n = ntiles or len(programs)
        self.mesh_cols = mesh_cols or (self.T["mesh_cols"] if n <= 24 else 8)
        self.mem = Memory(n, dram_bytes)
        self.tiles = []
        for i in range(n):
            p = programs[i] if i < len(programs) else None
            self.tiles.append(Tile(self, i, *(p if p else (None, {}))))
        self.t = 0
        self.inflight = []
        self.barriers = {}
        self.trace = trace
        self.log = []

    # ---------------- glavna petlja
    def run(self, max_cycles=5_000_000):
        while True:
            progress = self._finish_ops()
            progress |= self._start_ops()
            for tl in self.tiles:
                if not tl.halted and self.t >= tl.busy_until:
                    if self._step(tl):
                        progress = True
                        # nalog izdat u ovom taktu moze odmah da krene
            progress |= self._start_ops()
            if all(tl.halted and tl.idle() for tl in self.tiles) and not self.inflight:
                return self.t
            if self.t > max_cycles:
                raise SimError("prekoracen broj taktova")
            if progress:
                self.t += 1
                continue
            cands = [o.end for o in self.inflight] + [tl.busy_until for tl in self.tiles
                                                    if not tl.halted and tl.busy_until > self.t]
            cands += [v for tl in self.tiles for v in tl.res_free.values() if v > self.t]   # 0.3: resource freed before op end
            if not cands:
                waits = [f"polje {tl.idx}: {tl.stall or 'stoji'} (pc={tl.pc})" for tl in self.tiles if not tl.halted]
                qs = [f"polje {tl.idx} {u}: {q[0]} ceka sem{q[0].w}={tl.sem[q[0].w]}"
                      for tl in self.tiles for u, q in tl.queues.items() if q]
                raise DeadlockError("zastoj u taktu %d:\n  " % self.t + "\n  ".join(waits + qs))
            self.t = max(self.t + 1, min(cands))

    # ---------------- zavrsetak naloga
    def _finish_ops(self):
        done = [o for o in self.inflight if o.end <= self.t]
        for o in sorted(done, key=lambda o: o.end):
            if o.apply:
                o.apply()
            self.inflight.remove(o)
            tl = self.tiles[o.tile]
            if o.s:
                for t in (o.signal_tiles if o.signal_tiles is not None else [o.tile]):
                    self.tiles[t].sem[o.s] += 1
            if self.trace:
                self.log.append((o.start, o.end, o.tile, o.unit, o.ins.op))
        return bool(done)

    # ---------------- pokretanje naloga sa cela reda
    def _start_ops(self):
        any_started = False
        changed = True
        while changed:
            changed = False
            for tl in self.tiles:
                for u, q in tl.queues.items():
                    if q and self._try_start(tl, u, q[0]):
                        q.pop(0)
                        changed = any_started = True
        return any_started

    def _resources(self, o):
        n = o.ins.op
        if o.unit in ("DMA", "STU"):
            return [o.unit]
        a = o.unit
        if n.endswith(".LDW"):
            return [a + ".load"]
        if n.endswith(".SWAP"):
            return [a + ".load", a + ".pipe"]
        if n.endswith(".CFG"):
            return []
        if self.T["mx_pipelined"] and n.endswith((".ST", ".RSCALE")):
            return [a + ".drain"]     # 0.3: accumulator port, does not hold the array
        return [a + ".pipe"]

    def _acc_span(self, e):
        """0.3.1: accumulator tile used by an order = (accumulator, first row, end row)."""
        a = e.ins.args["_f"].get("rs2", 0)
        off = (a >> 1) * 64
        if e.ins.op.endswith(".ZERO"):
            return a & 1, off, 256
        d = getattr(e, "acc_rows", None)
        return a & 1, off, off + (d if d is not None else 256 - off)

    def _acc_blocked(self, o):
        """0.3: hardware interlock per accumulator (pipelined mode only). MX.MM after MX.MM on the same
        accumulator streams; anything else waits for in-flight users of that accumulator to finish.
        0.3.1: accumulators are addressed in 64-row tiles; only overlapping rows interlock."""
        if not self.T["mx_pipelined"] or o.unit not in ("MX0", "MX1"):
            return False
        n = o.ins.op
        ACC = (".MM", ".MMZ", ".ST", ".RSCALE", ".ZERO")
        if not n.endswith(ACC):
            return False
        pa, r0, r1 = self._acc_span(o)
        tl = self.tiles[o.tile]
        older = [e for e in self.inflight if e.tile == o.tile] + tl.queues[o.unit] + tl.queues[o.unit + ".D"]
        for e in older:
            if e is o or e.id > o.id or e.unit != o.unit:
                continue
            eop = e.ins.op
            if not eop.endswith(ACC):
                continue
            qa, q0, q1 = self._acc_span(e)
            if qa != pa or q1 <= r0 or r1 <= q0:
                continue
            if n.endswith(".MM") and eop.endswith((".MM", ".MMZ")):
                continue
            return True
        return False

    def _try_start(self, tl, unit, o):
        res = self._resources(o)
        if any(tl.res_free[r] > self.t for r in res):
            return False
        if self._acc_blocked(o):
            return False
        if o.w and tl.sem[o.w] <= 0:
            return False
        if o.w:
            tl.sem[o.w] -= 1
        o.start = self.t
        o.hold = None
        dur = self._execute_async(tl, o)
        o.end = self.t + max(1, dur)
        for r in res:
            tl.res_free[r] = self.t + o.hold if (o.hold is not None and r.endswith(".pipe")) else o.end
        self._check_hazard(o.reads, o.writes, o, f"{o}")
        self.inflight.append(o)
        return True

    def _check_hazard(self, reads, writes, me, who):
        for e in self.inflight:
            if e is me:
                continue
            for a, b, kind in ((reads, e.writes, "cita ono sto drugi nalog jos pise"),
                               (writes, e.writes, "pise ono sto drugi nalog jos pise"),
                               (writes, e.reads, "pise ono sto drugi nalog jos cita")):
                ov = _overlap(a, b)
                if ov:
                    raise HazardError(f"trka u taktu {self.t}: {who} {kind}: {e}\n"
                                      f"  oblast {ov[0]} [0x{ov[1]:x}, 0x{ov[2]:x})")

    # ---------------- semantika asinhronih naloga
    def _execute_async(self, tl, o):
        n, f, mem, i = o.ins.op, o.ins.args["_f"], self.mem, tl.idx
        S = o.snap
        if n in ("DMA.2D", "NOC.SEND", "NOC.MCAST"):
            src, dst = S["rs1"], S["rs2"]
            data = mem.read(src, i)
            o.reads = mem.regions(src, i)
            targets = [i]
            if n == "NOC.MCAST":
                targets = [t for t in range(mem.ntiles) if S["mcast"] >> t & 1]
                dsts = []
                for t in targets:
                    d = dst.copy(); d.base = REMOTE_BASE + t * REMOTE_STRIDE + dst.base
                    dsts.append(d)
            else:
                dsts = [dst]
            for d in dsts:
                o.writes += mem.regions(d, i)
            if n.startswith("NOC"):
                o.signal_tiles = targets if n == "NOC.MCAST" else [self._tile_of(dst, i)]
            nbytes = int(src.rows * src.cols * fp.elem_bytes(src.dt))
            o.apply = lambda: [mem.write(d, i, data) for d in dsts]
            return self._dma_time(tl, o, nbytes)
        if n == "DMA.GATHER":
            src, tab, dst = S["rs1"], S["rs1+1"], S["rs2"]
            offs = mem.read(tab, i).astype(np.uint64).reshape(-1)
            o.reads = mem.regions(tab, i)
            blocks = []
            for k, off in enumerate(offs):
                b = src.copy(); b.base = src.base + int(off)
                blocks.append(mem.read(b, i)); o.reads += mem.regions(b, i)
            o.writes = mem.regions(dst, i)
            data = np.concatenate(blocks) if blocks else np.zeros((0, src.cols), np.float32)
            if data.shape != (dst.rows, dst.cols):
                raise SimError(f"{o}: sakupljeno {data.shape}, a odrediste je {dst.rows}x{dst.cols}")
            o.apply = lambda: mem.write(dst, i, data)
            return self._dma_time(tl, o, int(data.size * fp.elem_bytes(src.dt)))
        if n == "DMA.SCATTER":
            src, dst, tab = S["rs1"], S["rs2"], S["rs2+1"]
            offs = mem.read(tab, i).astype(np.uint64).reshape(-1)
            o.reads = mem.regions(tab, i) + mem.regions(src, i)
            data = mem.read(src, i)
            R = dst.rows
            if data.shape[0] != R * len(offs):
                raise SimError(f"{o}: izvor ima {data.shape[0]} redova, a tabela {len(offs)} x {R}")
            outs = []
            for k, off in enumerate(offs):
                b = dst.copy(); b.base = dst.base + int(off)
                outs.append((b, data[k * R:(k + 1) * R])); o.writes += mem.regions(b, i)
            o.apply = lambda: [mem.write(b, i, a) for b, a in outs]
            return self._dma_time(tl, o, int(data.size * fp.elem_bytes(dst.dt)))
        if n == "STU.GDN":
            return self._stu_gdn(tl, o)
        # ---- sistolicki niz
        arr = int(o.unit[2])
        mx = tl.mx[arr]
        st = tl.stats
        if n.endswith(".CFG"):
            mx["cfg"] = S["cfg"]
            return 1
        if n.endswith(".LDW"):
            d = S["rs1"]
            if d.rows > 64 or d.cols > 64:
                raise SimError(f"{o}: blok tezina je najvise 64x64, dobijeno {d.rows}x{d.cols}")
            W = np.zeros((64, 64), np.float32)
            W[:d.rows, :d.cols] = mem.read(d, i)
            o.reads = mem.regions(d, i)
            def ap_ldw():
                mx["shadow"] = W
                mx["shadow_dt"] = d.dt
            o.apply = ap_ldw
            st["mx_busy"][arr] += self.T["mx_ldw_cycles"]
            return self.T["mx_ldw_cycles"]
        if n.endswith(".SWAP"):
            def ap_swap():
                mx["active"], mx["shadow"] = mx["shadow"], mx["active"]
                mx["active_dt"], mx["shadow_dt"] = mx.get("shadow_dt", 3), mx.get("active_dt", 3)
            o.apply = ap_swap
            return 1
        if n.endswith((".MM", ".MMZ")):
            d, a_ = S["rs1"], f["rs2"]
            acc, off = a_ & 1, (a_ >> 1) * 64
            M, K = d.rows, d.cols
            if M > 256 or K > 64 or off + M > 256:
                raise SimError(f"{o}: blok aktivacija je najvise 256x64 od reda {off} akumulatora, dobijeno {M}x{K}")
            A = mem.read(d, i)
            o.reads = mem.regions(d, i)
            Wa = mx["active"]
            prod = (A.astype(np.float32) @ Wa[:K, :]).astype(np.float32)
            over = n.endswith(".MMZ")

            def ap():
                if over:     # 0.3.1: MX.MMZ overwrites the tile instead of accumulating
                    mx["acc"][acc][off:off + M] = prod
                else:
                    mx["acc"][acc][off:off + M] = (mx["acc"][acc][off:off + M] + prod).astype(np.float32)
            o.apply = ap
            o.acc = acc
            # 0.3.1: 16-bit operands (BF16, FP16) take mx_16bit_passes passes through the array
            wide = d.dt in (fp.BF16, fp.FP16, fp.FP32) or mx.get("active_dt", 3) in (fp.BF16, fp.FP16, fp.FP32)
            Me = M * (self.T.get("mx_16bit_passes", 1) if wide else 1)
            cyc = Me + 127
            if self.T["mx_pipelined"]:
                o.hold = max(1, Me)       # 0.3: the next MX.MM may enter after M cycles
            st["mx_busy"][arr] += o.hold if o.hold else cyc
            st["mx_macs"][arr] += M * K * 64
            return cyc
        if n.endswith(".ZERO"):
            acc, off = f["rs2"] & 1, (f["rs2"] >> 1) * 64
            o.acc = acc
            o.apply = lambda: mx["acc"][acc][off:].fill(0)
            return 1
        if n.endswith(".RSCALE"):
            d, acc, off = S["rs1"], f["rs2"] & 1, (f["rs2"] >> 1) * 64
            o.acc = acc
            stat = mem.read(d, i)
            o.reads = mem.regions(d, i)
            a = stat[:, 2].astype(np.float32)

            def ap_rs():
                mx["acc"][acc][off:off + d.rows] = (mx["acc"][acc][off:off + d.rows] * a[:, None]).astype(np.float32)
            o.apply = ap_rs
            return max(1, d.rows) + (self.T["mx_drain_latency"] if self.T["mx_pipelined"] else 0)
        if n.endswith(".ST"):
            d, acc, off = S["rs1"], f["rs2"] & 1, (f["rs2"] >> 1) * 64
            if off + d.rows > 256:
                raise SimError(f"{o}: {d.rows} redova od reda {off} ne staje u akumulator")
            o.acc = acc
            cfg = mx["cfg"]
            Y = mx["acc"][acc][off:off + d.rows, :d.cols] * np.float32(cfg["scale"])
            if cfg["bias"] is not None:
                Y = Y + mem.read(cfg["bias"], i).reshape(1, -1)[:, :d.cols]
            if cfg.get("colscale") is not None:          # 0.3: skala po izlaznom kanalu (koloni)
                cs = cfg["colscale"]
                Y = Y * mem.read(cs, i).reshape(1, -1)[:, :d.cols]
                o.reads = o.reads + mem.regions(cs, i)
            Y = Y.astype(np.float32)
            o.writes = mem.regions(d, i)
            rowop, sd = cfg.get("rowop", 0), cfg.get("stat")
            if cfg.get("mask"):                          # 0.3.1: causal / triangular mask in the epilogue
                r_, c_ = np.indices(Y.shape)
                keep = (c_ <= r_) if cfg["mask"] == 1 else (c_ < r_)
                Y = np.where(keep, Y, np.float32(-np.inf) if rowop == 1 else np.float32(0)).astype(np.float32)
            stat_out = None
            if rowop:
                if sd is None or sd.cols != 4 or sd.dt != fp.FP32 or sd.rows < d.rows:
                    raise SimError(f"{o}: rowop trazi deskriptor statistike FP32 sa 4 kolone i >= {d.rows} redova")
                stat = mem.read(sd, i)[:d.rows].astype(np.float32)
                o.reads += mem.regions(sd, i)
                o.writes += mem.regions(sd, i)
                if rowop == 1:      # online softmax
                    m_old, l_old = stat[:, 0], stat[:, 1]
                    m_new = np.maximum(m_old, Y.max(1))
                    P = np.exp(Y - m_new[:, None]).astype(np.float32)
                    with np.errstate(invalid="ignore"):
                        al = np.where(np.isneginf(m_old), np.float32(0), np.exp(m_old - m_new)).astype(np.float32)
                    l_new = (l_old * al + P.sum(1, dtype=np.float32)).astype(np.float32)
                    stat_out = np.stack([m_new, l_new, al, np.zeros_like(al)], 1)
                    Y = P
                elif rowop == 2:    # normalize by l
                    Y = (Y / stat[:, 1:2]).astype(np.float32)
                elif rowop == 3:    # 0.3: skala po redu (tokenu), kolona 2 statistike
                    Y = (Y * stat[:, 2:3]).astype(np.float32)
            Y = fp.ACT[cfg["act"]](Y.astype(np.float32))
            full = None
            if stat_out is not None:
                full = mem.read(sd, i).astype(np.float32)
                full[:d.rows] = stat_out

            def ap_st():
                mem.write(d, i, Y)
                if full is not None:
                    mem.write(sd, i, full)
            o.apply = ap_st
            st["mx_busy"][arr] += 0 if self.T["mx_pipelined"] else d.rows
            return max(1, d.rows) + (self.T["mx_drain_latency"] if (self.T["mx_pipelined"] and rowop) else 0)
        raise SimError(f"nepodrzan nalog {n}")

    def _tile_of(self, d, tile):
        key, _, _ = self.mem.resolve(d.base, tile)
        return key[1] if key[0] == "sram" else tile

    def _dma_time(self, tl, o, nbytes):
        keys = {k[0] for k, _, _ in o.reads + o.writes}
        tiles = {k[1] for k, _, _ in o.reads + o.writes if k[0] == "sram"}
        if "dram" in keys:
            bw = self.T["dram_bytes_per_cycle"]
        elif len(tiles) > 1 or (tiles and tl.idx not in tiles):
            bw = self.T["noc_bytes_per_cycle"]
        else:
            bw = self.T["sram_bytes_per_cycle"]
        hops = 0
        for t in tiles:
            if t != tl.idx:   # mreza 6x4, XY rutiranje
                mc = self.mesh_cols
                hops = max(hops, abs(t % mc - tl.idx % mc) + abs(t // mc - tl.idx // mc))
        cyc = self.T["dma_setup_cycles"] + math.ceil(nbytes / bw) + hops * self.T["noc_hop_latency"]
        tl.stats["dma_busy"] += cyc
        tl.stats["dma_bytes"] += nbytes
        return cyc

    # ---------------- jezgro
    def _core_access(self, tl, reads=(), writes=(), what=""):
        self._check_hazard(list(reads), list(writes), None, f"[polje {tl.idx}, jezgro: {what}]")

    def _step(self, tl):
        if tl.pc >= len(tl.prog):
            tl.halted = True
            return False
        ins = tl.prog[tl.pc]
        try:
            r = self._exec(tl, ins)
        except (HazardError, DeadlockError):
            raise
        except SimError as e:
            raise SimError(f"polje {tl.idx}, red {ins.line} '{ins.text}': {e}")
        if r is False:
            return False
        tl.stats["instr"] += 1
        tl.stall = ""
        return True

    def _exec(self, tl, ins):
        """Izvrsava jednu instrukciju; vraca False ako jezgro mora da ceka."""
        op, a = ins.op, ins.args
        nxt = tl.pc + 1
        cost = self.T["core_cpi"]
        mem, i = self.mem, tl.idx
        if ins.xcry:
            f = a["_f"]
            d = ins.idef
            if not d.sync:
                unit = d.unit if d.unit in ("DMA", "STU") else f"MX{d.array}"
                qkey = unit
                if unit.startswith("MX") and self.T["mx_pipelined"] and op.endswith((".ST", ".RSCALE", ".CFG")):
                    qkey = unit + ".D"       # 0.3: drain sub-queue (accumulator port), ordered by the acc scoreboard
                q = tl.queues[qkey]
                if len(q) >= self.T["issue_queue_depth"]:
                    tl.stall = f"pun red {unit}"
                    return False
                o = Op(i, unit, ins, self.t)
                for k in ("rs1", "rs2"):
                    if k in f:
                        o.snap[k] = tl.td[f[k]].copy() if f[k] < 8 else None
                if op.endswith((".MM", ".MMZ", ".ST", ".RSCALE")) and o.snap.get("rs1") is not None:
                    o.acc_rows = o.snap["rs1"].rows       # 0.3.1: rows of the accumulator tile it touches
                if op in ("DMA.GATHER",):
                    o.snap["rs1+1"] = tl.td[f["rs1"] + 1].copy()
                if op == "STU.GDN":
                    if f["rs1"] > 3:
                        raise SimError("STU.GDN: td_n mora biti td0..td3 (koristi td_n..td_n+4)")
                    o.snap["gdn"] = [tl.td[f["rs1"] + k].copy() for k in range(5)]
                if op in ("DMA.SCATTER",):
                    o.snap["rs2+1"] = tl.td[f["rs2"] + 1].copy()
                if op == "NOC.MCAST":
                    o.snap["mcast"] = tl.mcast
                if op.endswith(".CFG"):
                    c = tl.xr(f["rs1"])
                    o.snap["cfg"] = dict(act=c & 3, bias=tl.td[(c >> 3) & 7].copy() if c & 4 else None,
                                         scale=float(tl.f[f["rs2"]]) if c & 64 else 1.0,
                                         rowop=(c >> 7) & 3, stat=tl.td[(c >> 9) & 7].copy() if (c >> 7) & 3 else None,
                                         colscale=tl.td[(c >> 13) & 7].copy() if c >> 12 & 1 else None,
                                         mask=(c >> 16) & 3)   # 0.3.1: 1 keep col <= row, 2 keep col < row
                q.append(o)
            else:
                cost = self._exec_sync(tl, ins, f)
                if cost is False:
                    return False
        elif op in ("add", "sub", "mul", "and", "or", "xor", "sll", "srl", "sra", "slt", "sltu", "div", "divu", "rem", "remu"):
            x1, x2 = tl.sx(a["rs1"]), tl.sx(a["rs2"])
            u1, u2 = tl.xr(a["rs1"]), tl.xr(a["rs2"])
            v = {"add": x1 + x2, "sub": x1 - x2, "mul": x1 * x2, "and": u1 & u2, "or": u1 | u2, "xor": u1 ^ u2,
                 "sll": u1 << (u2 & 31), "srl": u1 >> (u2 & 31), "sra": x1 >> (u2 & 31), "slt": int(x1 < x2),
                 "sltu": int(u1 < u2), "div": int(x1 / x2) if x2 else -1, "divu": u1 // u2 if u2 else 0xFFFFFFFF,
                 "rem": int(math.fmod(x1, x2)) if x2 else x1, "remu": u1 % u2 if u2 else u1}[op]
            tl.setx(a["rd"], v)
        elif op in ("addi", "andi", "ori", "xori", "slli", "srli", "srai", "slti"):
            x1, u1, im = tl.sx(a["rs1"]), tl.xr(a["rs1"]), a["imm"]
            v = {"addi": lambda: x1 + im, "andi": lambda: u1 & im, "ori": lambda: u1 | im,
                 "xori": lambda: u1 ^ im, "slli": lambda: u1 << (im & 31), "srli": lambda: u1 >> (im & 31),
                 "srai": lambda: x1 >> (im & 31), "slti": lambda: int(x1 < im)}[op]()
            tl.setx(a["rd"], v)
        elif op == "li":
            tl.setx(a["rd"], a["imm"])
        elif op == "mv":
            tl.setx(a["rd"], tl.xr(a["rs1"]))
        elif op in ("lw", "sw", "flw", "fsw"):
            addr = (tl.xr(a["rs1"]) + a["off"]) & 0xFFFFFFFF
            if addr + 4 > SRAM_SIZE:
                raise SimError(f"jezgro sme samo u lokalni SRAM, adresa 0x{addr:x}")
            reg = [(("sram", i), addr, addr + 4)]
            buf = mem.sram[i]
            if op in ("lw", "flw"):
                self._core_access(tl, reads=reg, what=ins.text)
                raw = bytes(buf[addr:addr + 4])
                if op == "lw":
                    tl.setx(a["r"], int.from_bytes(raw, "little"))
                else:
                    tl.f[a["r"]] = np.frombuffer(raw, np.float32)[0]
            else:
                self._core_access(tl, writes=reg, what=ins.text)
                buf[addr:addr + 4] = (tl.xr(a["r"]).to_bytes(4, "little") if op == "sw"
                                      else np.float32(tl.f[a["r"]]).tobytes())
        elif op in ("beq", "bne", "blt", "bge", "bltu", "bgeu"):
            x1, x2, u1, u2 = tl.sx(a["rs1"]), tl.sx(a["rs2"]), tl.xr(a["rs1"]), tl.xr(a["rs2"])
            if {"beq": x1 == x2, "bne": x1 != x2, "blt": x1 < x2, "bge": x1 >= x2,
                "bltu": u1 < u2, "bgeu": u1 >= u2}[op]:
                nxt = a["target"]
        elif op in ("beqz", "bnez"):
            if (tl.xr(a["rs1"]) == 0) == (op == "beqz"):
                nxt = a["target"]
        elif op == "j":
            nxt = a["target"]
        elif op in ("fadd.s", "fsub.s", "fmul.s", "fdiv.s", "fmax.s", "fmin.s"):
            x1, x2 = tl.f[a["rs1"]], tl.f[a["rs2"]]
            with np.errstate(all="ignore"):
                tl.f[a["rd"]] = {"fadd.s": x1 + x2, "fsub.s": x1 - x2, "fmul.s": x1 * x2, "fdiv.s": x1 / x2,
                                 "fmax.s": max(x1, x2), "fmin.s": min(x1, x2)}[op]
        elif op in ("flt.s", "fle.s", "feq.s"):
            x1, x2 = tl.f[a["rs1"]], tl.f[a["rs2"]]
            tl.setx(a["rd"], int({"flt.s": x1 < x2, "fle.s": x1 <= x2, "feq.s": x1 == x2}[op]))
        elif op == "fmv.s":
            tl.f[a["rd"]] = tl.f[a["rs1"]]
        elif op == "fsqrt.s":
            tl.f[a["rd"]] = np.sqrt(tl.f[a["rs1"]])
        elif op == "fcvt.s.w":
            tl.f[a["rd"]] = np.float32(tl.sx(a["rs1"]))
        elif op == "fcvt.w.s":
            tl.setx(a["rd"], int(np.rint(tl.f[a["rs1"]])))
        elif op == "fli":
            tl.f[a["rd"]] = np.float32(a["val"])
        elif op == "nop":
            pass
        elif op == "wfi":
            tl.halted = True
            tl.pc = nxt
            return True
        else:
            raise SimError(f"nepodrzana instrukcija {op}")
        tl.pc = nxt
        tl.busy_until = self.t + cost
        return True

    def _exec_sync(self, tl, ins, f):
        op, mem, i = ins.op, self.mem, tl.idx
        if op == "TD.SET":
            d, val, fld = tl.td[f["rd"]], tl.xr(f["rs1"]), f["arg"]
            if fld == 0:
                d.base = (d.base & ~0xFFFFFFFF) | val
            elif fld == 1:
                d.base = (d.base & 0xFFFFFFFF) | ((val & 0xFF) << 32)
            else:
                name = ["base", "basehi", "rows", "cols", "stride", "dt", "layout", "scaleoff"][fld]
                if name == "scaleoff":      # 0.3: 24-bit signed byte offset
                    val &= 0xFFFFFF
                    val = val - (1 << 24) if val & 0x800000 else val
                setattr(d, name, val)
            return 1
        if op == "TD.ADV":
            d = tl.td[f["rd"]]
            d.base = (d.base + tl.sx(f["rs1"])) & ((1 << 40) - 1)
            return 1
        if op == "TD.LD":
            addr = tl.xr(f["rs1"])
            raw = mem.sram[i][addr:addr + 16]
            self._core_access(tl, reads=[(("sram", i), addr, addr + 16)], what=ins.text)
            w = int.from_bytes(raw, "little")
            so = (w >> 104) & 0xFFFFFF
            tl.td[f["rd"]] = Desc(base=w & ((1 << 40) - 1), rows=(w >> 40) & 0xFFFF, cols=(w >> 56) & 0xFFFF,
                                  stride=(w >> 72) & 0xFFFFFF, dt=(w >> 96) & 0xF, layout=(w >> 100) & 0xF,
                                  scaleoff=so - (1 << 24) if so & 0x800000 else so)
            return 1
        if op == "SEM.WAIT":
            s = f["arg"] & 15
            if s == 0:
                return 1
            if tl.sem[s] <= 0:
                tl.stall = f"SEM.WAIT sem{s}"
                return False
            tl.sem[s] -= 1
            return 1
        if op == "SEM.SIGNAL":
            s = f["arg"] & 15
            if s:
                tl.sem[s] += 1
            return 1
        if op == "SEM.SIGNAL.R":
            s, t = f["arg"] & 15, tl.xr(f["rs1"])
            if s:
                self.tiles[t].sem[s] += 1
            return 1 + self.T["noc_hop_latency"]
        if op == "FENCE.ACC":
            if not tl.idle():
                tl.stall = "FENCE.ACC"
                return False
            return 1
        if op == "BAR":
            mask = tl.xr(f["rs1"])
            members = {t for t in range(len(self.tiles)) if mask >> t & 1}
            b = self.barriers.setdefault(mask, dict(arrived=set(), gen=0))
            if getattr(tl, "bar_wait", None) is None:
                tl.bar_wait = b["gen"]
                b["arrived"].add(i)
                if members <= b["arrived"]:
                    b["gen"] += 1
                    b["arrived"] = set()
            if b["gen"] > tl.bar_wait:
                tl.bar_wait = None
                return 1
            tl.stall = f"BAR 0x{mask:x}"
            return False
        # ---- vektorska jedinica: 16 x FP32
        V = tl.v
        if op in ("VADD", "VSUB", "VMUL", "VFMA", "VMAX", "VMIN", "VCMPLT", "VCMPEQ", "VSEL"):
            x, y = V[f["rs1"]], V[f["rs2"]]
            V[f["rd"]] = {"VADD": lambda: x + y, "VSUB": lambda: x - y, "VMUL": lambda: x * y,
                          "VFMA": lambda: V[f["rd"]] + x * y, "VMAX": lambda: np.maximum(x, y),
                          "VMIN": lambda: np.minimum(x, y), "VCMPLT": lambda: (x < y).astype(np.float32),
                          "VCMPEQ": lambda: (x == y).astype(np.float32),
                          "VSEL": lambda: np.where(V[0] != 0, x, y)}[op]()
            tl.stats["vpu"] += 1
            return self.T["vpu_cycles"]
        if op in ("VADD.F", "VSUB.F", "VMUL.F", "VFMA.F"):
            x, y = V[f["rs1"]], np.float32(tl.f[f["rs2"]])
            V[f["rd"]] = {"VADD.F": x + y, "VSUB.F": x - y, "VMUL.F": x * y, "VFMA.F": V[f["rd"]] + x * y}[op]
            tl.stats["vpu"] += 1
            return self.T["vpu_cycles"]
        if op in ("VEXP", "VRSQRT", "VRCP", "VSILU", "VGELU"):
            x = V[f["rs1"]]
            with np.errstate(all="ignore"):
                V[f["rd"]] = {"VEXP": np.exp(x), "VRSQRT": 1 / np.sqrt(x), "VRCP": 1 / x,
                              "VSILU": fp.silu(x), "VGELU": fp.gelu(x)}[op]
            tl.stats["vpu"] += 1
            return self.T["vpu_transcendental_cycles"]
        if op in ("VLD", "VST"):
            d = tl.td[f["rs1"]]
            idx0 = tl.xr(f["rs2"])
            if fp.is_packed(d.dt):
                raise SimError("VLD/VST ne rade sa FP4; za upis koristi VQUANT.NV4")
            eb = int(fp.elem_bytes(d.dt))
            vl = tl.vl
            addrs = [mem.elem_addr(d, idx0 + k) for k in range(vl)]
            regs = []
            for ad in addrs:
                key, buf, off = mem.resolve(ad, i)
                if key != ("sram", i):
                    raise SimError("VLD/VST rade samo nad lokalnim SRAM-om")
                regs.append((key, off, off + eb))
            if op == "VLD":
                self._core_access(tl, reads=regs, what=ins.text)
                buf = mem.sram[i]
                V[f["rd"]][:vl] = np.array([fp.from_bytes(buf[o:o + eb], d.dt, 1)[0] for _, o, _ in regs], np.float32)
            else:
                self._core_access(tl, writes=regs, what=ins.text)
                buf = mem.sram[i]
                q = fp.quantize(V[f["rd"]][:vl], d.dt).tobytes()
                for k, (_, o, _) in enumerate(regs):
                    buf[o:o + eb] = q[k * eb:(k + 1) * eb]
            tl.stats["vpu"] += 1
            return max(1, math.ceil(vl * eb / self.T["vpu_sram_bytes_per_cycle"]))
        if op == "VQUANT.NV4":
            d = tl.td[f["rs1"]]
            if d.dt != fp.NVFP4 or d.T:
                raise SimError("VQUANT.NV4 trazi deskriptor tipa NVFP4")
            idx0 = tl.xr(f["rs2"])
            if idx0 % 16:
                raise SimError("VQUANT.NV4: element mora biti poravnat na blok od 16")
            if tl.vl % 16:
                raise SimError("VQUANT.NV4: vl mora biti umnozak 16")
            for b in range(tl.vl // 16):
                r, c = divmod(idx0 + 16 * b, d.cols)
                e, s = fp.pack_fp4(V[f["rd"]][16 * b:16 * b + 16], fp.NVFP4)
                key, buf, off = mem.resolve(d.base, i)
                eo = off + r * d.stride + c // 2
                so = off + d.scaleoff + (r * d.cols + c) // 16
                self._core_access(tl, writes=[(key, eo, eo + 8), (key, so, so + 1)], what=ins.text)
                buf[eo:eo + 8] = e
                buf[so:so + 1] = s
            tl.stats["vpu"] += 1
            return 2
        if op in ("VREDMAX", "VREDSUM"):
            x = V[f["rs1"]][:tl.vl]
            tl.f[f["rd"]] = np.max(x) if op == "VREDMAX" else np.float32(np.sum(x, dtype=np.float32))
            tl.stats["vpu"] += 1
            return 2
        if op == "VSETVL":
            tl.vl = max(0, min(tl.xr(f["rs1"]), self.T["vpu_lanes"]))
            tl.setx(f["rd"], tl.vl)
            return 1
        if op == "VREDARGMAX":
            tl.setx(f["rd"], int(np.argmax(V[f["rs1"]][:tl.vl])))
            tl.stats["vpu"] += 1
            return 2
        if op == "VTOPK":
            rd = f["rd"]
            if rd > 30:
                raise SimError("VTOPK koristi v[rd] i v[rd+1]")
            base = tl.xr(f["rs2"])
            vals = np.concatenate([V[rd][:16], V[f["rs1"]][:tl.vl]])
            idx = np.concatenate([V[rd + 1][:16].astype(np.int64),
                                  base + np.arange(tl.vl, dtype=np.int64)])
            order = np.lexsort((idx, -vals))[:16]          # descending value, ties -> lower index
            V[rd][:16] = vals[order]
            V[rd + 1][:16] = idx[order].astype(np.float32)     # indeksi kao tacni FP32 celi brojevi (< 2^24)
            tl.stats["vpu"] += 1
            return 4
        if op == "VBCAST":
            V[f["rd"]] = np.float32(tl.f[f["rs1"]])
            return 1
        # ---- jedinica stanja
        if op.startswith("STU."):
            return self._stu(tl, ins, f)
        raise SimError(f"nepodrzana sinhrona instrukcija {op}")

    def _vec(self, tl, k, what):
        d = tl.td[k]
        self._core_access(tl, reads=self.mem.regions(d, tl.idx), what=what)
        return self.mem.read(d, tl.idx).reshape(-1)

    def _stu(self, tl, ins, f):
        op, mem, i = ins.op, self.mem, tl.idx
        per = self.T["stu_elems_per_cycle"]
        if op == "STU.LD":
            d = tl.td[f["rs1"]]
            if d.rows > 128 or d.cols > 128:
                raise SimError("stanje je najvise 128 x 128")
            self._core_access(tl, reads=mem.regions(d, i), what=ins.text)
            tl.stu = mem.read(d, i).astype(np.float32)
            tl.stu_td = d.copy()
            return math.ceil(tl.stu.size / per)
        if tl.stu is None:
            raise SimError(f"{op} bez prethodnog STU.LD")
        S = tl.stu
        tl.stats["stu"] += 1
        if op == "STU.ST":
            d = tl.td[f["rs1"]]
            self._core_access(tl, writes=mem.regions(d, i), what=ins.text)
            mem.write(d, i, S)
            return math.ceil(S.size / per)
        if op == "STU.SCALE":
            tl.stu = (S * np.float32(tl.f[f["rs1"]])).astype(np.float32)
            return math.ceil(S.size / per)
        if op == "STU.RANK1":
            a = self._vec(tl, f["rs1"], ins.text)
            b = self._vec(tl, f["rs2"], ins.text)
            tl.stu = (S + np.float32(tl.f[f["rd"]]) * np.outer(a, b)).astype(np.float32)
            return math.ceil(S.size / per)
        if op == "STU.DELTA":
            k = self._vec(tl, f["rs1"], ins.text)
            v = self._vec(tl, f["rs2"], ins.text)
            if k.size != S.shape[1] or v.size != S.shape[0]:
                raise SimError(f"STU.DELTA: k ima {k.size}, v {v.size}, stanje je {S.shape}")
            u = (S @ k).astype(np.float32)
            tl.stu = (S + np.float32(tl.f[f["rd"]]) * np.outer(v - u, k)).astype(np.float32)
            return 2 * math.ceil(S.size / per)
        if op == "STU.QRY":
            q = self._vec(tl, f["rs1"], ins.text)
            o = (S @ q).astype(np.float32)
            d = tl.td[f["rd"]]
            self._core_access(tl, writes=mem.regions(d, i), what=ins.text)
            mem.write(d, i, o.reshape(d.rows, d.cols))
            return math.ceil(S.size / per)
        raise SimError(f"nepodrzana instrukcija {op}")

    def _stu_gdn(self, tl, o):
        """0.3 STU.GDN: T tokena jedne glave u jednom prolazu kroz redove stanja.
        Racuna se u FP32; stanje se cita i pise u tipu iz deskriptora (FP16)."""
        mem, i = self.mem, tl.idx
        Sd, Kd, Vd, Qd, Od = o.snap["gdn"]
        Gd = o.snap["rs2"]
        S = mem.read(Sd, i).astype(np.float32)
        K, Vv, Q = (mem.read(d, i).astype(np.float32) for d in (Kd, Vd, Qd))
        G = mem.read(Gd, i).astype(np.float32)
        Tn = Kd.rows
        dv, dk = S.shape
        if K.shape != (Tn, dk) or Q.shape != (Tn, dk) or Vv.shape != (Tn, dv) or G.shape[0] < Tn:
            raise SimError(f"{o}: oblici S {S.shape}, K {K.shape}, V {Vv.shape}, Q {Q.shape}, g {G.shape}")
        out = np.zeros((Tn, dv), np.float32)
        for t in range(Tn):
            a, b = np.float32(G[t, 0]), np.float32(G[t, 1])
            S = (a * S).astype(np.float32)
            u = (S @ K[t]).astype(np.float32)
            S = (S + b * np.outer(Vv[t] - u, K[t])).astype(np.float32)
            out[t] = (S @ Q[t]).astype(np.float32)
        o.reads = sum((mem.regions(d, i) for d in (Sd, Kd, Vd, Qd, Gd)), [])
        o.writes = mem.regions(Sd, i) + mem.regions(Od, i)

        def ap():
            mem.write(Sd, i, S)
            mem.write(Od, i, out.reshape(Od.rows, Od.cols))
        o.apply = ap
        W = self.T["stu_macs_per_cycle"]
        cyc = Tn * math.ceil(3 * dv * dk / W) + self.T["stu_latency"]
        tl.stats["stu"] += 1
        tl.stats["stu_busy"] += cyc
        return cyc

    # ---------------- izvestaj
    def report(self):
        cyc = max(self.t, 1)
        out = dict(cycles=self.t, us=self.t / (self.T["clock_ghz"] * 1e3), tiles=[])
        for tl in self.tiles:
            s = tl.stats
            macs = sum(s["mx_macs"])
            out["tiles"].append(dict(tile=tl.idx, instr=s["instr"], dma_bytes=s["dma_bytes"],
                                     mx_util=[s["mx_macs"][k] / (64 * 64 * cyc) for k in range(2)],
                                     macs=macs))
        return out
