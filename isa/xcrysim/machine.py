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
from . import isa_def

SRAM_SIZE = 0x280000
REMOTE_BASE = 0x01_0000_0000
REMOTE_STRIDE = 0x0100_0000
DRAM_BASE = 0x80_0000_0000
CHIP_TILE_BASE = 0x02_0000_0000      # 0.3: tiles of chip c at CHIP_TILE_BASE + c * CHIP_TILE_STRIDE + tile * 16 MB
CHIP_TILE_STRIDE = 0x2000_0000
CHIP_DRAM_BASE = 0x90_0000_0000      # 0.3: LPDDR5X of chip c at CHIP_DRAM_BASE + c * 64 GB
CHIP_DRAM_STRIDE = 0x10_0000_0000
T = YAML["timing"]
ISA_CSR = isa_def.isa_csr_value(YAML, "D")     # 0.4 (P-009): xcry_isa of rev D (0.4.3: Chip(rev=...) has its own)
TPROF_CSR = isa_def.tprof_value(YAML)     # 0.4 (P-009): xcry_tprof (T1)
TRAPS = {"ILLEGAL": 0x01, "RANGE": 0x02, "PROT": 0x03, "ALIGN": 0x04, "SHAPE": 0x05, "ECC_UE": 0x06,
         "SEM_OVF": 0x07, "WDOG": 0x08, "NOC_ERR": 0x09, "LINK_ERR": 0x0A,   # spec section 8
         "ECALL": 0x0B, "EBREAK": 0x0C}   # 0.4.2: ecall / ebreak (precizan izuzetak jezgra, domacin ga obradjuje)


class HazardError(Exception):
    pass


class DeadlockError(Exception):
    pass


class SimError(Exception):
    pass


class Trap(SimError):
    """0.3.2: an exception of section 8 (raised with Chip(traps=True))."""
    def __init__(self, name, msg=""):
        super().__init__(f"{name}: {msg}")
        self.name = name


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
    def __init__(self, ntiles, dram_bytes, chips=1):
        self.sram = [bytearray(SRAM_SIZE) for _ in range(ntiles)]
        self.drams = [bytearray(dram_bytes) for _ in range(chips)]
        self.dram = self.drams[0]
        self.ntiles = ntiles
        self.chips = chips
        self.tpc = ntiles // chips          # tiles per chip

    def resolve(self, addr, tile):
        """40-bitna adresa -> (kljuc, bafer, pomeraj)."""
        chip = tile // self.tpc
        if addr < SRAM_SIZE:
            return ("sram", tile), self.sram[tile], addr
        if REMOTE_BASE <= addr < REMOTE_BASE + self.tpc * REMOTE_STRIDE:
            t = (addr - REMOTE_BASE) // REMOTE_STRIDE
            off = (addr - REMOTE_BASE) % REMOTE_STRIDE
            if off >= SRAM_SIZE:
                raise Trap("RANGE", f"adresa 0x{addr:x} je izvan SRAM-a polja {t}")
            g = chip * self.tpc + t
            return ("sram", g), self.sram[g], off
        if CHIP_TILE_BASE <= addr < CHIP_TILE_BASE + self.chips * CHIP_TILE_STRIDE:   # 0.3: other chips
            c, rem = divmod(addr - CHIP_TILE_BASE, CHIP_TILE_STRIDE)
            t, off = divmod(rem, REMOTE_STRIDE)
            if t >= self.tpc or off >= SRAM_SIZE:
                raise Trap("RANGE", f"adresa 0x{addr:x} je izvan SRAM-a polja {t} cipa {c}")
            g = c * self.tpc + t
            return ("sram", g), self.sram[g], off
        if CHIP_DRAM_BASE <= addr < CHIP_DRAM_BASE + self.chips * CHIP_DRAM_STRIDE:
            c, off = divmod(addr - CHIP_DRAM_BASE, CHIP_DRAM_STRIDE)
            if off >= len(self.drams[c]):
                raise Trap("RANGE", f"adresa 0x{addr:x} je izvan simulirane LPDDR5X cipa {c}")
            return ("dram", c), self.drams[c], off
        if DRAM_BASE <= addr < CHIP_DRAM_BASE:
            off = addr - DRAM_BASE
            if off >= len(self.drams[chip]):
                raise Trap("RANGE", f"adresa 0x{addr:x} je izvan simulirane LPDDR5X")
            return ("dram", chip), self.drams[chip], off
        raise Trap("RANGE", f"adresa 0x{addr:x} ne pripada nijednoj oblasti")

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
            # 0.3.6 (D-013): layout T stores the block transposed (C rows of R codes), so the scale blocks run
            # along R; an FP4 weight block for MX.LDW is K x 64 stored as 64 rows of K (N x K, blocks along K)
            outer, inner = (C, R) if d.T else (R, C)
            rb = inner // 2
            e = b"".join(bytes(buf[off + r * d.stride: off + r * d.stride + rb]) for r in range(outer))
            ns = R * C // fp.BLOCK[d.dt]
            s = bytes(buf[off + d.scaleoff: off + d.scaleoff + ns])
            a = fp.unpack_fp4(e, s, R * C, d.dt).reshape(outer, inner)
            return a.T.copy() if d.T else a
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
            st = arr.T if d.T else arr                  # 0.3.6 (D-013): T stores the transpose, blocks along rows
            e, s = fp.pack_fp4(np.ascontiguousarray(st).reshape(-1), d.dt)
            rb = st.shape[1] // 2
            for r in range(st.shape[0]):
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
        self.pc = None          # 0.3.2: issue PC (xcry_epc on an imprecise exception)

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
        self.sem = [0] * 32          # 0.3.2: 32 semaphores (A-format w reaches sem0-15, s and SEM.* all 32)
        self.queues = {"DMA": [], "MX0": [], "MX1": [], "MX0.D": [], "MX1.D": [], "STU": []}
        self.res_free = {"DMA": 0, "MX0.load": 0, "MX0.pipe": 0, "MX0.drain": 0, "MX1.load": 0, "MX1.pipe": 0,
                         "MX1.drain": 0, "STU": 0}
        self.res_last = {}      # poslednji nalog koji drzi resurs (za MX.SWAP)
        self.mx = [dict(active=np.zeros((128, 64), np.float32), shadow=np.zeros((128, 64), np.float32),
                        acc=[np.zeros((256, 64), np.float32) for _ in range(2)],
                        cfg=dict(act=0, bias=None, scale=1.0)) for _ in range(2)]
        self.stu = None
        self.stu_td = None
        self.busy_until = 0
        self.halted = prog is None or len(prog) == 0
        self.stall = ""
        self.mcast = 0
        self.csr = {}                # 0.3.2: xcry_wdog, xcry_trap, xcry_epc, xcry_part
        self.trap = None             # 0.3.2: last exception (dict) when Chip(traps=True)
        self.wait_since = None       # 0.3.2: cycle the current wait began (watchdog)
        self.in_reset = False        # 0.3.2: held in reset by the chip controller
        self.windows = None          # 0.3.2: DMA windows [(key, lo, hi, writable)]; None = no check
        self.stats = dict(instr=0, mx_busy=[0, 0], mx_macs=[0, 0], dma_busy=0, dma_bytes=0, vpu=0, stu=0, stu_busy=0,
                          bank_conflict=0)
        self.bank_act = []      # 0.3.3: (start, per-cycle bank masks) of running orders that stream tile SRAM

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
    def __init__(self, programs, dram_bytes=32 << 20, ntiles=None, trace=False, timing=None, mesh_cols=None,
                 chips=1, traps=False, rev="D"):
        """programs: lista (instrukcije, labele) po polju; None = polje ne radi.
        timing: zamene za YAML timing (npr. dict(mx_pipelined=False) daje vremenski model 0.2).
        0.3.2: chips > 1 = several chips joined by chip links (programs are listed chip after chip);
        traps=True = exceptions of section 8 stop the tile (record in tile.trap) instead of SimError.
        0.4.3: rev = chip revision from xcry.yaml revisions ("D" = K1-22rD, no extensions; "E" = K1-14rE-96 with
        Xcry_Zsparse, Xcry_Zdgate, Xcry_Zdelta); an instruction of an extension the revision lacks traps ILLEGAL."""
        self.T = dict(T, **(timing or {}))
        self.rev = rev
        self.exts = isa_def.revision_extensions(YAML, rev)
        self.isa_csr = isa_def.isa_csr_value(YAML, rev)
        n = ntiles or len(programs)
        tpc = n // chips
        self.mesh_cols = mesh_cols or (self.T["mesh_cols"] if tpc <= 24 else 8)
        self.mem = Memory(n, dram_bytes, chips)
        self.chips, self.tpc, self.traps = chips, tpc, traps
        self.trap_log = []
        self.link_up = {}            # (chip a, chip b) -> False when the link is down
        self.fabric = None
        if self.T.get("noc_model") == "mesh":
            from .noc import Fabric
            self.fabric = Fabric(self.T, tpc, self.mesh_cols, chips)
        self.tiles = []
        for i in range(n):
            p = programs[i] if i < len(programs) else None
            self.tiles.append(Tile(self, i, *(p if p else (None, {}))))
        self.t = 0
        self.inflight = []
        self.barriers = {}
        self.trace = trace
        self.log = []
        self.text_log = []   # (start, end, source line) for profile-guided scheduling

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
            cands += [tl.wait_since + self._wdog(tl) for tl in self.tiles             # 0.3.2: watchdog
                      if not tl.halted and tl.wait_since is not None and self._wdog(tl)]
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
            if o.s and not getattr(o, "failed", False):
                for t in (o.signal_tiles if o.signal_tiles is not None else [o.tile]):
                    if self.tiles[t].in_reset:
                        continue                       # 0.3.2: packets to a tile in reset are dropped
                    self.tiles[t].sem[o.s] += 1
                    if self.tiles[t].sem[o.s] > 255:   # 0.3.2: SEM_OVF saturates and stops the tile
                        self.tiles[t].sem[o.s] = 255
                        if self.traps:
                            self._trap(self.tiles[t], "SEM_OVF", o.unit, o.pc, f"sem{o.s}", stop_queue=False)
            if self.trace:
                self.log.append((o.start, o.end, o.tile, o.unit, o.ins.op))
                self.text_log.append((o.start, o.end, o.ins.text))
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
        try:
            dur = self._execute_async(tl, o)
            self._check_windows(tl, o)
        except Trap as e:
            if not self.traps:
                raise
            if e.name == "NOC_ERR" or e.name == "LINK_ERR":   # completes with error, no write
                o.apply, o.failed = None, True
                self._trap(tl, e.name, unit, o.pc, str(e), stop_queue=False)
                dur = 1
            else:                                         # order not started; its queue stops
                if o.w:
                    tl.sem[o.w] += 1
                self._trap(tl, e.name, unit, o.pc, str(e))
                return False                              # the queue was cleared, nothing to pop
        except SimError as e:
            if not self.traps:
                raise
            if o.w:
                tl.sem[o.w] += 1
            self._trap(tl, "SHAPE" if o.unit.startswith("MX") else "RANGE", unit, o.pc, str(e))
            return False
        if self.T.get("bank_model"):             # 0.3.3: SRAM bank conflicts stretch the order (xcry_hpm7)
            extra = self._bank_stall(tl, o, max(1, dur))
            if extra:
                dur = max(1, dur) + extra
                if o.hold is not None:
                    o.hold += extra
                tl.stats["bank_conflict"] += extra
        o.end = self.t + max(1, dur)
        for r in res:
            tl.res_free[r] = self.t + o.hold if (o.hold is not None and r.endswith(".pipe")) else o.end
        self._check_hazard(o.reads, o.writes, o, f"{o}")
        self.inflight.append(o)
        return True

    def _bank_masks(self, tl, o, dur):
        """Per-cycle sets of SRAM banks (32 x 64-byte interleave) an order touches on its own tile: one row per
        cycle for strided blocks, the whole transfer spread evenly over its duration otherwise."""
        nb, line = self.T.get("sram_banks", 32), 64
        out = None
        for r in list(o.reads) + list(o.writes):
            key = r[0]
            if key[0] != "sram" or key[1] != tl.idx:
                continue
            if r.rows is not None:
                offs, w = r.rows
            else:
                lines = -(-(r[2] - r[1]) // line)
                per = max(1, -(-lines // dur))
                offs = r[1] + np.arange(0, lines, per, dtype=np.int64) * line
                w = per * line
            m = np.zeros(len(offs), np.int64)
            for k in range(-(-w // line)):
                m |= np.left_shift(np.int64(1), ((offs + k * line) // line) % nb)
            if out is None:
                out = m
            else:                                # several regions of one order are streamed side by side
                n = max(len(out), len(m))
                out = np.pad(out, (0, n - len(out))) | np.pad(m, (0, n - len(m)))
        return out

    def _bank_stall(self, tl, o, dur):
        m = self._bank_masks(tl, o, dur)
        t = self.t
        tl.bank_act = [(s, x) for s, x in tl.bank_act if s + len(x) > t]
        if m is None:
            return 0
        if self.T.get("bank_arb", "cycle") == "overlap":      # 0.3.3-0.3.6 estimate: overlap at aligned starts
            extra = 0
            for s, x in tl.bank_act:
                a0, b0 = (0, t - s) if t >= s else (s - t, 0)
                n = min(len(m) - a0, len(x) - b0)
                if n > 0:
                    extra += int(np.count_nonzero(m[a0:a0 + n] & x[b0:b0 + n]))
            tl.bank_act.append((t + extra, m))
            return extra
        # 0.3.7 (task 40): per-cycle arbitration as in rtl/xcry_sram.v. Orders already running keep their banks;
        # the new order waits a cycle whenever one of its banks is taken, so it can shift out of lockstep with
        # another stream (a stall delays the rest of the stream, it does not repeat every cycle).
        # Round robin per bank: a waiting order wins the bank after the other contenders had one turn each, so it
        # waits at most (number of running orders that hold one of its banks) cycles in a row.
        L = max((s + len(x) - t for s, x in tl.bank_act), default=0)
        live = []
        for s, x in tl.bank_act:
            a = max(s, t)
            row = np.zeros(max(L, 0), np.int64)
            row[a - t:s + len(x) - t] = x[a - s:]
            live.append(row.tolist())
        real, c, extra, run = [], 0, 0, 0
        ml = m.tolist()
        i, n = 0, len(ml)
        while i < n:
            if c >= L:                                   # past every running order: the rest goes through
                real.extend(ml[i:])
                break
            k = sum(1 for r in live if r[c] & ml[i])
            if k and run < k:
                real.append(0)
                extra += 1
                run += 1
            else:
                if k:                                    # won by round robin: the order it overtook loses this cycle;
                    extra += 1                           # running orders keep their end, so charge it here
                real.append(ml[i])
                i += 1
                run = 0
            c += 1
        tl.bank_act.append((t, np.array(real, np.int64)))
        return extra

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
                base = (i // mem.tpc) * mem.tpc
                targets = [base + t for t in range(mem.tpc) if S["mcast"] >> t & 1]
                dsts = []
                for t in targets:
                    d = dst.copy(); d.base = REMOTE_BASE + (t - base) * REMOTE_STRIDE + dst.base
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
        if n == "DMA.NET":                                   # 0.3.9 (D-018): K1-link transfer to another node
            src, dst, nd = S["rs1"], S["rs2"], S["netdst"]
            node, t = nd & 0xFFFF, (nd >> 16) & 31
            if node >= self.chips or t >= mem.tpc:
                raise Trap("RANGE", f"DMA.NET: node {node} tile {t} does not exist")
            if dst.base >= SRAM_SIZE and not (DRAM_BASE <= dst.base < CHIP_DRAM_BASE):
                raise Trap("RANGE", f"DMA.NET: destination 0x{dst.base:x} must be local to the target (SRAM or DRAM_BASE)")
            if (src.dt, src.layout, src.rows, src.cols) != (dst.dt, dst.layout, dst.rows, dst.cols):
                raise Trap("ILLEGAL", "DMA.NET: source and destination need the same shape, type and layout")
            g = node * mem.tpc + t
            data = mem.read(src, i)
            o.reads = mem.regions(src, i)
            o.writes = mem.regions(dst, g)
            o.signal_tiles = [g]
            o.net_node = node
            nbytes = int(src.rows * src.cols * fp.elem_bytes(src.dt))
            o.apply = lambda: mem.write(dst, g, data)
            return self._net_time(tl, node, nbytes)
        if n == "DMA.GATHER":
            src, tab, dst = S["rs1"], S["rs1+1"], S["rs2"]
            offs = self._table_offsets(tab, src, i)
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
            offs = self._table_offsets(tab, dst, i)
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
        if n in ("DMA.ROPE", "DMA.ROPE2"):
            return self._dma_rope(tl, o)
        if n in ("STU.GDN", "STU.GDN.V"):
            return self._stu_gdn(tl, o, vec=n == "STU.GDN.V")
        # ---- sistolicki niz
        arr = int(o.unit[2])
        mx = tl.mx[arr]
        st = tl.stats
        if n.endswith(".CFG"):
            mx["cfg"] = S["cfg"]
            return 1
        if n.endswith(".LDW"):
            d = S["rs1"]
            # 0.3.5 (task 28, D-011): an FP4 cell holds two weights, so an FP4 block may be 128 x 64
            # 0.3.7 (D-014): two weights per cell only for MXFP4; NVFP4 is converted to MXFP4 by the compiler
            kmax = 128 if (self.T.get("mx_fp4_x2", True) and d.dt == fp.MXFP4) else 64
            # 0.3.6 (D-013): FP4 weight scale blocks run along K, so the block is stored N x K (layout T)
            if fp.is_packed(d.dt) and self.T.get("mx_fp4_kblocks", True) and not d.T:
                raise SimError(f"{o}: FP4 tezine idu u rasporedu T (N x K, blokovi skala duz K, D-013)")
            if d.rows > kmax or d.cols > 64:
                raise SimError(f"{o}: blok tezina je najvise {kmax}x64, dobijeno {d.rows}x{d.cols}")
            W = np.zeros((128, 64), np.float32)
            W[:d.rows, :d.cols] = mem.read(d, i)
            o.reads = mem.regions(d, i)
            def ap_ldw():
                mx["shadow"] = W
                mx["shadow_dt"] = d.dt
            o.apply = ap_ldw
            # 0.3.3 (D-010): a 16-bit weight block is two FP8 blocks (hi, lo), so it loads twice
            lc = self.T["mx_ldw_cycles"] * (self.T.get("mx_16bit_ldw_loads", 1) if d.dt in (fp.BF16, fp.FP16, fp.FP32) else 1)
            st["mx_busy"][arr] += lc
            return lc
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
            # 0.3.5 (task 28): FP4 x FP4 runs two MACs per cell per cycle, so K <= 128 in the same cycles
            kmax = 128 if (self.T.get("mx_fp4_x2", True) and d.dt == fp.MXFP4 and mx.get("active_dt", 3) == fp.MXFP4) else 64   # D-014
            if M > 256 or K > kmax or off + M > 256:
                raise SimError(f"{o}: blok aktivacija je najvise 256x{kmax} od reda {off} akumulatora, dobijeno {M}x{K}")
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
            if cfg.get("resid"):                         # 0.3.3 (D-010): low part of an FP8 hi/lo pair
                Y = (Y - fp.round_to(Y, d.dt)).astype(np.float32)
            full = None
            if stat_out is not None:
                full = mem.read(sd, i).astype(np.float32)
                full[:d.rows] = stat_out

            def ap_st():
                mem.write(d, i, Y)
                if full is not None:
                    mem.write(sd, i, full)
            o.apply = ap_st
            # 0.3.8 (task 48, D-015 / D-016): exp / 1/x are shared by 32 of the 64 lanes, so a row that needs them
            # (online softmax, NORM, SiLU, GELU) takes epi_shared_cycles (2) cycles in the drain instead of 1
            slow = rowop in (1, 2) or cfg["act"] in (1, 2)
            per = self.T.get("epi_shared_cycles", 2) if slow else 1
            # task 50 (RTL stage 1): one drain port of mx_drain_port_bytes (64 B) per array writes a row of
            # cols x element size in ceil(bytes / port) cycles: FP32 x 64 is 4 cycles per row, BF16 2, FP8 1
            port = self.T.get("mx_drain_port_bytes", 0)
            if port:
                per = max(per, math.ceil(d.cols * fp.elem_bytes(d.dt) / port))
            st["mx_busy"][arr] += 0 if self.T["mx_pipelined"] else d.rows * per
            return max(1, d.rows * per) + (self.T["mx_drain_latency"] if (self.T["mx_pipelined"] and rowop) else 0)
        raise SimError(f"nepodrzan nalog {n}")

    def _dma_rope(self, tl, o):
        """0.4.4 (Xcry_Zkvrot, P-012 / Q-027): DMA.ROPE, RoPE of the first R columns (rotate-half) in the transfer.
        Position per row from td[rs1+1] (U32), cos / sin rows from td[rs1+2]; arithmetic in FP32 as in the pseudo.
        0.4.5: DMA.ROPE2 reads the source once and writes two destinations: the rotated rows into td[rs2]
        (its first cols columns, R <= cols <= source cols) and the raw rows into td[rs2+1] (source shape)."""
        mem, i = self.mem, tl.idx
        two = o.ins.op == "DMA.ROPE2"
        src, pos_d, cs_d, dst = o.snap["rs1"], o.snap["rs1+1"], o.snap["rs1+2"], o.snap["rs2"]
        raw = o.snap["rs2+1"] if two else None
        nm = o.ins.op
        if two:
            if ((src.layout | dst.layout | raw.layout) & 1 or dst.rows != src.rows or dst.cols > src.cols
                    or (raw.rows, raw.cols) != (src.rows, src.cols)):
                raise Trap("ILLEGAL", f"{nm}: td_raw needs the source shape, td_dst the source rows and at most its columns, layout bit0 = 0")
        elif (src.layout | dst.layout) & 1 or (src.rows, src.cols) != (dst.rows, dst.cols):
            raise Trap("ILLEGAL", f"{nm}: source and destination need the same shape and layout bit0 = 0")
        if pos_d.dt != fp.U32 or cs_d.dt not in (fp.BF16, fp.FP32):
            raise Trap("ILLEGAL", f"{nm}: positions are U32, the cos / sin table BF16 or FP32")
        R = cs_d.cols
        if R % 2 or R > dst.cols or pos_d.rows * pos_d.cols != src.rows:
            raise Trap("SHAPE", f"{nm}: R = {R} (even, <= {dst.cols}), {pos_d.rows * pos_d.cols} positions for {src.rows} rows")
        pos = mem.read(pos_d, i).astype(np.uint64).reshape(-1)
        if pos.size and int(pos.max()) >= cs_d.rows:
            raise Trap("RANGE", f"{nm}: position {int(pos.max())} past the table ({cs_d.rows} rows)")
        xs = mem.read(src, i)
        x = xs.astype(np.float32)
        cs = mem.read(cs_d, i).astype(np.float32)[pos.astype(np.int64)]
        h = R // 2
        c, sn = cs[:, :h], cs[:, h:]
        lo, hi = x[:, :h], x[:, h:R]
        y = x[:, :dst.cols].copy()
        y[:, :h] = (lo * c).astype(np.float32) - (hi * sn).astype(np.float32)
        y[:, h:R] = (hi * c).astype(np.float32) + (lo * sn).astype(np.float32)
        o.reads = mem.regions(src, i) + mem.regions(pos_d, i) + mem.regions(cs_d, i)
        o.writes = mem.regions(dst, i) + (mem.regions(raw, i) if two else [])
        if two:
            def apply():
                mem.write(dst, i, y.astype(np.float32))
                mem.write(raw, i, x)
            o.apply = apply
        else:
            o.apply = lambda: mem.write(dst, i, y.astype(np.float32))
        nbytes = int(src.rows * src.cols * fp.elem_bytes(src.dt))
        cyc = self._dma_time(tl, o, nbytes)
        base = cyc - self.T["dma_setup_cycles"]
        # rotation lanes (16 in rev E, D-019): a stream that is faster than kvrot_pairs_per_cycle pairs per cycle waits for them
        need = math.ceil(src.rows * h / self.T.get("kvrot_pairs_per_cycle", 16))
        if two:     # 0.4.5: both destinations go through the tile's DMA write port (estimate)
            wb = int(dst.rows * dst.cols * fp.elem_bytes(dst.dt) + raw.rows * raw.cols * fp.elem_bytes(raw.dt))
            wpc = self.T.get("kvrot_write_bytes_per_cycle", 64)
            wcyc = math.ceil(wb / wpc)
            if self.T.get("kvrot_write_banks", True):     # 0.4.5 §6 (task 85): the two write streams share the 32 SRAM banks
                wcyc, conf = self._rope2_write_cycles(tl, o.writes[:len(mem.regions(dst, i))],
                                                      o.writes[len(mem.regions(dst, i)):], wpc)
                tl.stats["rope2_write_conflict"] = tl.stats.get("rope2_write_conflict", 0) + conf
            need = max(need, wcyc)
        model = "passes" if self.T.get("kvrot_overlap") is False else self.T.get("kvrot_model", "eq3")
        if model == "passes":
            return self._rope_serial(tl, o, src, dst, two, R, h, cyc)
        if model == "eq3":
            return self._rope_eq3(tl, o, src, dst, two, R, h, cyc, pos_d, cs_d, wcyc if two else 0)
        if model != "eq2":
            raise ValueError(f"kvrot_model = {model!r}: eq3, eq2 or passes")
        extra = max(0, need - base)
        tl.stats["dma_busy"] += extra
        return cyc + extra

    def _rope_row_cycles(self, src, dst, h, pos_d, cs_d):
        """Equation (3) (task 85, model of the rotation engine as built in rtl/xcry_rope.v, PR 51): cycles per row
        e = max(c_r, ceil(h / L), w_r). c_r = ceil(l / P) + c_x reads the four streams of a row (x lo, x hi, cos,
        sin; l lines of 64 B through P = kvrot_read_ports SRAM read ports) plus c_x = kvrot_row_extra_cycles (SRAM
        latency and the hand-over to the lanes); ceil(h / L) are the lanes; w_r = 2 ceil(h e_dst / W) the two
        output chunks of a row through the W-byte port. Calibrated on 21 RTL runs (rtl/results/rope_model.md)."""
        line = 64
        ex, ec, ed = fp.elem_bytes(src.dt), fp.elem_bytes(cs_d.dt), fp.elem_bytes(dst.dt)
        lines = 2 * math.ceil(h * ex / line) + 2 * math.ceil(h * ec / line)
        c_r = math.ceil(lines / self.T.get("kvrot_read_ports", 3)) + self.T.get("kvrot_row_extra_cycles", 2)
        lanes = math.ceil(h / self.T.get("kvrot_pairs_per_cycle", 16))
        w_r = 2 * math.ceil(h * ed / self.T.get("kvrot_write_bytes_per_cycle", 64))
        return max(c_r, lanes, w_r)

    def _rope_eq3(self, tl, o, src, dst, two, R, h, cyc, pos_d, cs_d, wcyc):
        """Task 85, equation (3) of rtl/results/rope_model.md: DMA.ROPE / DMA.ROPE2 as the RTL of PR 51 does it.
        DMA.ROPE: start (setup + the positions, 4 B a row) + n e + fill; without the copy skip (see _rope_serial)
        the copy comes first. DMA.ROPE2: the rows come from the source in groups, several in flight, and the engine takes every
        group that has arrived when it is free (_rope2_groups). The
        columns [R, dst.cols) are then copied raw -> destination, and both destinations still share the write port
        of equation (2) (wcyc)."""
        T, i, n = self.T, tl.idx, src.rows
        setup = T["dma_setup_cycles"]
        e = self._rope_row_cycles(src, dst, h, pos_d, cs_d)
        fill = T.get("kvrot_fill_cycles", 10)
        posc = math.ceil(4 * n / T["sram_bytes_per_cycle"])
        if not two:
            local = all(k[0] == "sram" and k[1] == i for k, _, _ in self.mem.regions(src, i))
            span = lambda d: (d.base, d.base + (d.rows - 1) * d.stride + math.ceil(d.cols * fp.elem_bytes(d.dt)))
            (s0, s1), (d0, d1) = span(src), span(dst)
            apart = (src.base == dst.base and src.stride == dst.stride) or s1 <= d0 or d1 <= s0
            skip = local and R == dst.cols and src.dt == dst.dt and apart
            t = (setup if skip else cyc) + posc + n * e + fill
        else:
            t = setup + self._rope2_groups(n, e, cyc - setup, posc, fill)
            if dst.cols > R:
                t += math.ceil(n * (dst.cols - R) * fp.elem_bytes(dst.dt) / T["sram_bytes_per_cycle"])
            t = max(t, setup + wcyc)
        tl.stats["dma_busy"] += t - cyc
        return t

    def _rope2_groups(self, n, e, rd, posc, fill):
        """Task 85, DMA.ROPE2 of equation (3) as rtl/xcry_dma.v (several groups in flight) does it: the rows arrive
        in groups (the first of G0 = kvrot_first_group_rows rows, then G = kvrot_group_rows), at the rate of the whole
        read rd / n cycles a row, after the positions; pass A runs at most K = kvrot_groups_in_flight groups ahead of
        the engine (group j is issued once group j - K went to the engine). When the engine is free it takes every
        group that has arrived in one go: m rows cost m e + kvrot_group_bubble cycles, the last handover m e + fill.
        The read has no latency here, so the window K changes nothing; in the RTL it hides the LPDDR5X latency each
        group would otherwise wait (rtl/results/rope_groups.md). Returns the cycles after the setup."""
        T = self.T
        G0, G = T.get("kvrot_first_group_rows", 16), T.get("kvrot_group_rows", 16)
        K, bub = T.get("kvrot_groups_in_flight", 2), T.get("kvrot_group_bubble", 7)
        sz = [min(G0, n)]
        while sum(sz) < n:
            sz.append(min(G, n - sum(sz)))
        a = rd / n                                        # cycles a row of pass A
        arr, hand = [], []                                # arrival of group j, its handover to the engine
        def arrival(j):
            while len(arr) <= j:
                k = len(arr)
                go = max(arr[-1] if arr else posc, hand[k - K] if k >= K else 0)
                arr.append(go + a * sz[k])
            return arr[j]
        t, j = 0.0, 0
        while j < len(sz):
            t = max(t, arrival(j))
            m = 1
            while j + m < len(sz) and m < K and arrival(j + m) <= t:
                m += 1
            rows = sum(sz[j:j + m])
            hand += [t] * m
            j += m
            t += rows * e + (bub if j < len(sz) else fill)
        return math.ceil(t)

    def _rope_serial(self, tl, o, src, dst, two, R, h, cyc):
        """Task 85: DMA.ROPE / DMA.ROPE2 time in passes, as the rev E RTL prototype of PR 49 did (xcry_dma + xcry_rope,
        plus the copy skip of the cycle check), timing option kvrot_overlap = False. Equation (2) of CHANGES_v0.4.5 (the default) overlaps reading, rotating and writing;
        the RTL first moves the rows (pass A: source -> destination, or source -> raw for DMA.ROPE2; pass A2: raw
        columns [R, dst.cols) -> destination) and only then rotates (pass B, ceil(rows h / lanes) cycles, writes hidden
        under the lanes). DMA.ROPE skips pass A when the source is in this tile's SRAM, has the destination's shape and
        type, R = cols, and is the destination itself or apart from it. results/rope_cycles.md compares both."""
        i = tl.idx
        lanes = math.ceil(src.rows * h / self.T.get("kvrot_pairs_per_cycle", 16))
        eb = fp.elem_bytes(dst.dt)
        local = all(k[0] == "sram" and k[1] == i for k, _, _ in self.mem.regions(src, i))
        span = lambda d: (d.base, d.base + (d.rows - 1) * d.stride + math.ceil(d.cols * fp.elem_bytes(d.dt)))
        (s0, s1), (d0, d1) = span(src), span(dst)
        apart = (src.base == dst.base and src.stride == dst.stride) or s1 <= d0 or d1 <= s0
        if not two and local and R == dst.cols and src.dt == dst.dt and apart:
            t = self.T["dma_setup_cycles"] + lanes
            tl.stats["dma_busy"] += t - cyc
            return t
        t = cyc + lanes
        if two and dst.cols > R:
            t += math.ceil(src.rows * (dst.cols - R) * eb / self.T["sram_bytes_per_cycle"])
        tl.stats["dma_busy"] += t - cyc
        return t

    def _region_lines(self, tl, regs):
        """64-byte SRAM line numbers a list of regions writes, in order (row by row for strided blocks)."""
        out = []
        for r in regs:
            key = r[0]
            if key[0] != "sram" or key[1] != tl.idx:
                continue
            if r.rows is not None:
                offs, w = r.rows
                for a in offs.tolist():
                    out.extend(range(a // 64, (a + w - 1) // 64 + 1))
            else:
                out.extend(range(r[1] // 64, (r[2] - 1) // 64 + 1))
        return out

    def _rope2_write_cycles(self, tl, dregs, rregs, wpc):
        """0.4.5 §6 (task 85, measurement): cycles the DMA.ROPE2 write port needs when the rotated stream (td_dst) and
        the raw stream (td_raw) each write their lines in order and a bank (line mod sram_banks) takes one line per
        cycle, as in rtl/xcry_sram.v. The port takes wpc / 64 lines per cycle; the two streams take turns for the
        first line of a cycle. A stream whose next line hits a bank already written this cycle waits a cycle.
        Returns (cycles, cycles in which a bank clash cost a line). Destinations off the tile are not counted."""
        nb = self.T.get("sram_banks", 32)
        L = max(1, int(wpc) // 64)
        a, b = self._region_lines(tl, dregs), self._region_lines(tl, rregs)
        if not a and not b:
            return 0, 0
        ia = ib = cyc = conf = 0
        turn = 0
        while ia < len(a) or ib < len(b):
            used, n = set(), 0
            order = (0, 1) if turn == 0 else (1, 0)
            clash = False
            progress = True
            while n < L and progress:
                progress = False
                for s in order:
                    if n >= L:
                        break
                    if s == 0 and ia < len(a):
                        bk = a[ia] % nb
                        if bk in used:
                            clash = True
                            continue
                        used.add(bk); ia += 1; n += 1; progress = True
                    elif s == 1 and ib < len(b):
                        bk = b[ib] % nb
                        if bk in used:
                            clash = True
                            continue
                        used.add(bk); ib += 1; n += 1; progress = True
            if clash and n < L:
                conf += 1
            turn ^= 1
            cyc += 1
        return cyc, conf

    def _table_offsets(self, tab, blk, i):
        """DMA.GATHER / DMA.SCATTER table: U32 byte offsets, or 0.4.3 (Xcry_Zsparse) row indices when
        tab.layout bit1 is set (offset = index x stride of the block descriptor)."""
        offs = self.mem.read(tab, i).astype(np.uint64).reshape(-1)
        if tab.layout & 2:
            if "Xcry_Zsparse" not in self.exts:
                raise Trap("ILLEGAL", f"table layout bit1 (row indices) needs Xcry_Zsparse, rev {self.rev} lacks it")
            offs = offs * np.uint64(blk.stride)
        return offs

    def _tile_of(self, d, tile):
        key, _, _ = self.mem.resolve(d.base, tile)
        return key[1] if key[0] == "sram" else tile

    def _dma_time(self, tl, o, nbytes):
        if self.fabric is not None:
            return self._dma_time_mesh(tl, o, nbytes)
        keys = {k[0] for k, _, _ in o.reads + o.writes}
        tiles = {k[1] for k, _, _ in o.reads + o.writes if k[0] == "sram"}
        me = tl.idx // self.tpc
        if any(self._chip_of(k) != me for k, _, _ in o.reads + o.writes):     # 0.3.2: over the chip link
            cyc = (self.T["dma_setup_cycles"] + math.ceil(nbytes / (self.T["c2c_ports"] * self.T["c2c_bytes_per_cycle"]))
                   + self.T["c2c_latency"])
            tl.stats["dma_busy"] += cyc
            tl.stats["dma_bytes"] += nbytes
            return cyc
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

    def _card(self, chip):
        cc = self.T.get("card_chips", 0)
        return chip // cc if cc else 0

    def _net_time(self, tl, node, nbytes):
        """0.3.9 (D-018): DMA.NET time; inside a card the raw chip link (c2c_*), between cards the Ethernet port (net_*)."""
        me = tl.idx // self.tpc
        if node == me:
            bw, lat = self.T["noc_bytes_per_cycle"], self.T["noc_hop_latency"]
        elif self._card(node) == self._card(me):
            bw, lat = self.T["c2c_ports"] * self.T["c2c_bytes_per_cycle"], self.T["c2c_latency"]
        else:
            bw = self.T.get("net_ports", 1) * self.T.get("net_bytes_per_cycle", 27)
            lat = self.T.get("net_latency", 300) + self.T.get("net_switch_latency", 0)
        cyc = self.T["dma_setup_cycles"] + math.ceil(nbytes / bw) + 2 * lat    # data one way, last acknowledgement back
        tl.stats["dma_busy"] += cyc
        tl.stats["dma_bytes"] += nbytes
        return cyc

    def _dma_time_mesh(self, tl, o, nbytes):
        """0.3.2: transfer time from the NoC / LPDDR5X / chip-link contention model (xcrysim.noc)."""
        src = {k for k, _, _ in o.reads}
        dst = {k for k, _, _ in o.writes}
        s = next((k for k in src if k[0] == "dram"), None) or next(iter(src), ("sram", tl.idx))
        d = next((k for k in dst if k[0] == "dram"), None) or next(iter(dst), ("sram", tl.idx))
        if o.ins.op == "NOC.MCAST":
            cyc = max(self.fabric.transfer(self.t, s, k, nbytes) for k in dst)
        elif s == d and s[0] == "sram":
            cyc = math.ceil(nbytes / self.T["sram_bytes_per_cycle"])
        else:
            sh = None
            if self.T.get("dram_ctrl_model", "uniform") == "address":     # task 61: shares from the addresses
                from .noc import dram_shares
                sh = dram_shares([r for r in o.reads + o.writes if r[0][0] == "dram"], self.T)
            cyc = self.fabric.transfer(self.t, s, d, nbytes, sh)
        cyc += self.T["dma_setup_cycles"]
        tl.stats["dma_busy"] += cyc
        tl.stats["dma_bytes"] += nbytes
        return cyc

    # ---------------- 0.3.2: exceptions, watchdog, DMA windows, recovery
    def _wdog(self, tl):
        return tl.csr.get("xcry_wdog", 0) * 1024

    def _chip_of(self, key):
        return key[1] // self.tpc if key[0] == "sram" else key[1]

    def _check_windows(self, tl, o):
        keys = [k for k, _, _ in o.reads + o.writes]
        me = tl.idx // self.tpc
        net = o.ins.op == "DMA.NET"
        for k in keys:                                    # chip link state
            c = self._chip_of(k)
            if c != me and self.link_up.get((min(c, me), max(c, me)), True) is False:
                raise Trap("LINK_ERR", f"chip link {me}-{c} is down")
            if not net and self._card(c) != self._card(me):     # 0.3.9 (D-018): other cards only through DMA.NET
                raise Trap("RANGE", f"chip {c} is on another card: use DMA.NET")
        for k in [k for k, _, _ in o.writes] + [self.mem.resolve(0, t)[0] for t in (o.signal_tiles or [])]:
            if k[0] == "sram" and k[1] != tl.idx:
                tt = self.tiles[k[1]]
                if tt.halted and (tt.trap is not None or tt.in_reset):
                    raise Trap("NOC_ERR", f"tile {k[1]} is halted or in reset")
        if tl.windows is None:
            return
        for regs, write in ((o.reads, False),) + (() if net else ((o.writes, True),)):   # 0.3.9: DMA.NET writes: target node
            for k, a0, a1 in regs:
                if k == ("sram", tl.idx):
                    continue
                if not any(wk == k and lo <= a0 and a1 <= hi and (wr or not write) for wk, lo, hi, wr in tl.windows):
                    raise Trap("PROT", f"{k} [0x{a0:x}, 0x{a1:x}) is outside the DMA windows of tile {tl.idx}")

    def _amap(self, tl):
        """0.4.2: indeks instrukcije -> bajt-adresa, isto kao rtl/xcry_enc.py (li i fli mogu biti dve reci)."""
        if getattr(tl, "_amap", None) is None:
            import os as _os
            import sys as _sys
            rtl = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "rtl")
            if rtl not in _sys.path:
                _sys.path.insert(0, rtl)
            import xcry_enc
            _, amap = xcry_enc.encode(tl.prog)
            tl._amap = amap
            tl._rmap = {v: k for k, v in amap.items()}
        return tl._amap

    def _baddr(self, tl, idx):
        return self._amap(tl)[idx]

    def _bindex(self, tl, addr):
        self._amap(tl)
        if addr not in tl._rmap or tl._rmap[addr] >= len(tl.prog):
            raise Trap("ALIGN", f"skok na 0x{addr:x}, gde ne pocinje instrukcija")
        return tl._rmap[addr]

    def _trap(self, tl, name, unit, pc, msg="", stop_queue=True):
        """Imprecise unit exception or precise core trap: record, stop the queue, the core takes the
        interrupt and its handler executes WFI (spec section 8)."""
        rec = dict(tile=tl.idx, code=TRAPS[name], name=name, unit=unit, pc=pc, cycle=self.t, msg=msg)
        tl.trap = rec
        tl.csr["xcry_trap"] = TRAPS[name] | (hash(unit) & 0xF) << 8
        tl.csr["xcry_epc"] = pc if pc is not None else 0
        self.trap_log.append(rec)
        if stop_queue and unit in tl.queues:
            tl.queues[unit].clear()
            if unit + ".D" in tl.queues:
                tl.queues[unit + ".D"].clear()
        tl.halted = True
        tl.wait_since = None

    def recover(self, mask):
        """Chip controller recovery of one kernel (spec section 8): halt every tile in mask, drop
        their queues, clear semaphores, barrier state and accumulators, reset. Returns the error records."""
        recs = [dict(tl.trap) for tl in self.tiles if mask >> tl.idx & 1 and tl.trap]
        for tl in self.tiles:
            if not mask >> tl.idx & 1:
                continue
            tl.halted = True
            for q in tl.queues.values():
                q.clear()
            tl.sem = [0] * len(tl.sem)
            for m in tl.mx:
                for acc in m["acc"]:
                    acc[:] = 0
            tl.in_reset = True
            tl.trap = None
            tl.wait_since = None
        for o in list(self.inflight):                    # orders in flight from reset tiles are dropped
            if mask >> o.tile & 1:
                self.inflight.remove(o)
        for k in list(self.barriers):
            if k & mask:
                del self.barriers[k]
        return recs

    def restart(self, tile, program):
        """Load a new program into a reset tile and let it run (TILE_RESET released)."""
        tl = self.tiles[tile]
        tl.prog, tl.labels = program
        tl._amap = None
        tl.pc, tl.halted, tl.in_reset, tl.busy_until = 0, False, False, self.t
        tl.stall = ""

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
            if self.traps:                                # precise core trap
                self._trap(tl, e.name if isinstance(e, Trap) else "ILLEGAL", "core", tl.pc, str(e))
                return True
            raise SimError(f"polje {tl.idx}, red {ins.line} '{ins.text}': {e}")
        if r is False:
            if tl.wait_since is None:
                tl.wait_since = self.t
            lim = self._wdog(tl)
            if lim and self.t - tl.wait_since >= lim:    # 0.3.2: watchdog, precise, mepc = waiting PC
                if self.traps:
                    self._trap(tl, "WDOG", "core", tl.pc, f"{tl.stall} longer than {lim} cycles")
                    return True
                raise DeadlockError(f"watchdog: polje {tl.idx} {tl.stall} (pc={tl.pc}) duze od {lim} taktova")
            return False
        tl.wait_since = None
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
            if d.ext and d.ext not in self.exts:          # 0.4.3 (P-009, P6): extension missing in this revision
                raise Trap("ILLEGAL", f"{d.name} needs {d.ext}, which rev {self.rev} does not have")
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
                o.pc = tl.pc
                for k in ("rs1", "rs2"):
                    if k in f:
                        o.snap[k] = tl.td[f[k]].copy() if f[k] < 8 else None
                if op.endswith((".MM", ".MMZ", ".ST", ".RSCALE")) and o.snap.get("rs1") is not None:
                    o.acc_rows = o.snap["rs1"].rows       # 0.3.1: rows of the accumulator tile it touches
                if op in ("DMA.GATHER",):
                    o.snap["rs1+1"] = tl.td[f["rs1"] + 1].copy()
                if op in ("DMA.ROPE", "DMA.ROPE2"):       # 0.4.4: td_src, positions, cos / sin table
                    if f["rs1"] > 5:
                        raise SimError(f"{op}: td_src mora biti td0..td5 (koristi td_src..td_src+2)")
                    o.snap["rs1+1"] = tl.td[f["rs1"] + 1].copy()
                    o.snap["rs1+2"] = tl.td[f["rs1"] + 2].copy()
                    if op == "DMA.ROPE2":                 # 0.4.5: td_dst (rotated), td_dst+1 (raw)
                        if f["rs2"] > 6:
                            raise SimError(f"{op}: td_dst mora biti td0..td6 (koristi td_dst i td_dst+1)")
                        o.snap["rs2+1"] = tl.td[f["rs2"] + 1].copy()
                if op in ("STU.GDN", "STU.GDN.V"):
                    if f["rs1"] > 3:
                        raise SimError(f"{op}: td_n mora biti td0..td3 (koristi td_n..td_n+4)")
                    o.snap["gdn"] = [tl.td[f["rs1"] + k].copy() for k in range(5)]
                if op in ("DMA.SCATTER",):
                    o.snap["rs2+1"] = tl.td[f["rs2"] + 1].copy()
                if op == "NOC.MCAST":
                    o.snap["mcast"] = tl.mcast
                if op == "DMA.NET":                       # 0.3.9: target read at issue
                    o.snap["netdst"] = tl.csr.get("xcry_netdst", 0)
                if op.endswith(".CFG"):
                    c = tl.xr(f["rs1"])
                    o.snap["cfg"] = dict(act=c & 3, bias=tl.td[(c >> 3) & 7].copy() if c & 4 else None,
                                         scale=float(tl.f[f["rs2"]]) if c & 64 else 1.0,
                                         rowop=(c >> 7) & 3, stat=tl.td[(c >> 9) & 7].copy() if (c >> 7) & 3 else None,
                                         colscale=tl.td[(c >> 13) & 7].copy() if c >> 12 & 1 else None,
                                         mask=(c >> 16) & 3,   # 0.3.1: 1 keep col <= row, 2 keep col < row
                                         resid=(c >> 18) & 1)  # 0.3.3 (D-010): store the FP8 rounding remainder
                q.append(o)
            else:
                cost = self._exec_sync(tl, ins, f)
                if cost is False:
                    return False
        elif op in ("add", "sub", "mul", "mulh", "mulhsu", "mulhu", "and", "or", "xor", "sll", "srl", "sra", "slt",
                    "sltu", "div", "divu", "rem", "remu"):
            x1, x2 = tl.sx(a["rs1"]), tl.sx(a["rs2"])
            u1, u2 = tl.xr(a["rs1"]), tl.xr(a["rs2"])
            # 0.4.1: deljenje celim brojevima (ranije int(x1 / x2) i math.fmod u pokretnom zarezu, netacno za velike
            # kolicnike); kolicnik se zaokruzuje ka nuli, ostatak ima znak deljenika (RISC-V M)
            q = (abs(x1) // abs(x2)) * (1 if (x1 < 0) == (x2 < 0) else -1) if x2 else -1
            v = {"add": lambda: x1 + x2, "sub": lambda: x1 - x2, "mul": lambda: x1 * x2,
                 "mulh": lambda: (x1 * x2) >> 32, "mulhsu": lambda: (x1 * u2) >> 32, "mulhu": lambda: (u1 * u2) >> 32,
                 "and": lambda: u1 & u2, "or": lambda: u1 | u2, "xor": lambda: u1 ^ u2,
                 "sll": lambda: u1 << (u2 & 31), "srl": lambda: u1 >> (u2 & 31), "sra": lambda: x1 >> (u2 & 31),
                 "slt": lambda: int(x1 < x2), "sltu": lambda: int(u1 < u2), "div": lambda: q,
                 "divu": lambda: u1 // u2 if u2 else 0xFFFFFFFF,
                 "rem": lambda: x1 - q * x2 if x2 else x1, "remu": lambda: u1 % u2 if u2 else u1}[op]()
            tl.setx(a["rd"], v)
        elif op in ("addi", "andi", "ori", "xori", "slli", "srli", "srai", "slti", "sltiu"):
            x1, u1, im = tl.sx(a["rs1"]), tl.xr(a["rs1"]), a["imm"]
            v = {"addi": lambda: x1 + im, "andi": lambda: u1 & im, "ori": lambda: u1 | im,
                 "xori": lambda: u1 ^ im, "slli": lambda: u1 << (im & 31), "srli": lambda: u1 >> (im & 31),
                 "srai": lambda: x1 >> (im & 31), "slti": lambda: int(x1 < im),
                 "sltiu": lambda: int(u1 < (im & 0xFFFFFFFF))}[op]()   # 0.4.2: imm prosiren znakom, poredi se neoznaceno
            tl.setx(a["rd"], v)
        elif op == "li":
            tl.setx(a["rd"], a["imm"])
        elif op == "mv":
            tl.setx(a["rd"], tl.xr(a["rs1"]))
        elif op in ("lw", "sw", "flw", "fsw", "lb", "lh", "lbu", "lhu", "sb", "sh"):
            n = {"lb": 1, "lbu": 1, "sb": 1, "lh": 2, "lhu": 2, "sh": 2}.get(op, 4)
            addr = (tl.xr(a["rs1"]) + a["off"]) & 0xFFFFFFFF
            if addr % n:                                   # 0.4.2: neporavnat pristup je izuzetak (kao u RTL-u)
                raise Trap("ALIGN", f"{op} na adresi 0x{addr:x}")
            if addr + n > SRAM_SIZE:
                raise SimError(f"jezgro sme samo u lokalni SRAM, adresa 0x{addr:x}")
            reg = [(("sram", i), addr, addr + n)]
            buf = mem.sram[i]
            if op in ("lw", "flw", "lb", "lh", "lbu", "lhu"):
                self._core_access(tl, reads=reg, what=ins.text)
                raw = bytes(buf[addr:addr + n])
                if op == "flw":
                    tl.f[a["r"]] = np.frombuffer(raw, np.float32)[0]
                else:
                    tl.setx(a["r"], int.from_bytes(raw, "little", signed=op in ("lb", "lh")))
            else:
                self._core_access(tl, writes=reg, what=ins.text)
                buf[addr:addr + n] = (np.float32(tl.f[a["r"]]).tobytes() if op == "fsw"
                                      else (tl.xr(a["r"]) & ((1 << 8 * n) - 1)).to_bytes(n, "little"))
        elif op == "auipc":                                # 0.4.2: bajt-adrese kao u masinskom kodu (rtl/xcry_enc.py)
            tl.setx(a["rd"], self._baddr(tl, tl.pc) + a["imm"])
        elif op == "jal":
            tl.setx(a["rd"], self._baddr(tl, tl.pc + 1))
            nxt = a["target"]
        elif op == "jalr":
            t = (tl.xr(a["rs1"]) + a["off"]) & 0xFFFFFFFE
            tl.setx(a["rd"], self._baddr(tl, tl.pc + 1))
            nxt = self._bindex(tl, t)
        elif op == "fence":                                # 0.4.2: jezgro vec pristupa memoriji redom; ne ceka Xcry naloge
            pass
        elif op in ("ecall", "ebreak"):
            raise Trap(op.upper(), op)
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
        elif op == "illegal":                              # 0.4 (P-009, P6): nedodeljena rec u custom-0..3
            raise Trap("ILLEGAL", f"nedodeljena instrukcija 0x{a['word']:08x}")
        elif op == "nop":
            pass
        elif op == "wfi":
            tl.halted = True
            tl.pc = nxt
            return True
        elif op == "csrw":                                  # 0.3.2
            if a["csr"] in ("xcry_part", "xcry_trap", "xcry_epc", "xcry_node", "xcry_isa", "xcry_tprof"):
                raise Trap("ILLEGAL", f"{a['csr']} is read-only for the tile")
            tl.csr[a["csr"]] = tl.xr(a["rs1"])
            if a["csr"] == "xcry_mcast":                    # 0.3.4: the NOC.MCAST mask is this CSR
                tl.mcast = tl.xr(a["rs1"])
        elif op == "csrr":
            v = {"xcry_tileid": tl.idx % self.tpc | (tl.idx // self.tpc) << 5 | (self.tpc & 0xFF) << 8,   # task 69: [15:8] NTILES as the spec and the RTL
                 "xcry_cyc": self.t, "xcry_hpm7": tl.stats["bank_conflict"],
                 "xcry_node": tl.idx // self.tpc,
                 "xcry_isa": self.isa_csr, "xcry_tprof": TPROF_CSR}.get(a["csr"], tl.csr.get(a["csr"], 0))
            tl.setx(a["rd"], v)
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
            s = f["arg"] & 31
            if s == 0:
                return 1
            if tl.sem[s] <= 0:
                tl.stall = f"SEM.WAIT sem{s}"
                return False
            tl.sem[s] -= 1
            return 1
        if op == "SEM.SIGNAL":
            s = f["arg"] & 31
            if s:
                tl.sem[s] += 1
            return 1
        if op == "SEM.SIGNAL.R":
            s, t = f["arg"] & 31, tl.xr(f["rs1"])
            me = i // self.tpc
            c = (t >> 5) & 7 if t & 0x100 else me      # 0.3: x[8] = 1 selects chip x[7:5]
            g = c * self.tpc + (t & 31)
            if c != me and self.link_up.get((min(c, me), max(c, me)), True) is False:
                raise Trap("LINK_ERR", f"chip link {me}-{c} is down")
            if self._card(c) != self._card(me):                    # 0.3.9 (D-018)
                raise Trap("RANGE", f"chip {c} is on another card: use DMA.NET")
            if s:
                self.tiles[g].sem[s] += 1
            return 1 + self.T["noc_hop_latency"] + (self.T["c2c_latency"] if c != me else 0)
        if op == "FENCE.ACC":
            if not tl.idle():
                tl.stall = "FENCE.ACC"
                return False
            return 1
        if op == "BAR":
            mask = tl.xr(f["rs1"])
            base = (i // self.tpc) * self.tpc
            members = {base + t for t in range(self.tpc) if mask >> t & 1}
            mask = mask | (i // self.tpc) << 40               # barriers are per chip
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
        if op == "VABS":      # 0.4.1: brise bit znaka (i za -0, beskonacnost i NaN)
            V[f["rd"]] = (V[f["rs1"]].view(np.uint32) & np.uint32(0x7FFFFFFF)).view(np.float32)
            tl.stats["vpu"] += 1
            return self.T["vpu_cycles"]
        if op == "VQRES":     # 0.3.3 (D-010): remainder after rounding to FP8 E4M3
            x = V[f["rs1"]]
            V[f["rd"]] = (x - fp.round_to(x, fp.FP8E4M3)).astype(np.float32)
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
                raise SimError("VLD/VST ne rade sa FP4; za upis koristi VQUANT.NV4 / VQUANT.MX4")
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
        if op in ("VQUANT.NV4", "VQUANT.MX4"):     # 0.3.7 (task 39): MX4 writes MXFP4 (blocks of 32, E8M0 scales)
            dtq = fp.NVFP4 if op == "VQUANT.NV4" else fp.MXFP4
            bk = fp.BLOCK[dtq]
            d = tl.td[f["rs1"]]
            if d.dt != dtq or d.T:
                raise SimError(f"{op} trazi deskriptor tipa {fp.NAMES[dtq]}")
            idx0 = tl.xr(f["rs2"])
            if idx0 % bk:
                raise SimError(f"{op}: element mora biti poravnat na blok od {bk}")
            if tl.vl % bk:
                raise SimError(f"{op}: vl mora biti umnozak {bk}")
            for b in range(tl.vl // bk):
                r, c = divmod(idx0 + bk * b, d.cols)
                e, s = fp.pack_fp4(V[f["rd"]][bk * b:bk * b + bk], dtq)
                key, buf, off = mem.resolve(d.base, i)
                eo = off + r * d.stride + c // 2
                so = off + d.scaleoff + (r * d.cols + c) // bk
                self._core_access(tl, writes=[(key, eo, eo + bk // 2), (key, so, so + 1)], what=ins.text)
                buf[eo:eo + bk // 2] = e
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
        if op == "VHIST":      # 0.4.3 (Xcry_Zsparse): 64-bin histogram, counts accumulate in v[rd]
            if f["rs2"] > 30:
                raise Trap("ILLEGAL", "VHIST uses f[rs2] and f[rs2+1]")
            x = V[f["rs1"]][:tl.vl].astype(np.float32)
            off, sc = np.float32(tl.f[f["rs2"]]), np.float32(tl.f[f["rs2"] + 1])
            with np.errstate(all="ignore"):
                t = ((x - off).astype(np.float32) * sc).astype(np.float32)
            t = t[~np.isnan(t)]
            b = np.clip(np.floor(t), 0, 63).astype(np.int64)
            h = V[f["rd"]].astype(np.float32)
            np.add.at(h, b, np.float32(1))
            V[f["rd"]] = h
            tl.stats["vpu"] += 1
            return self.T.get("vpu_hist_cycles", 2)
        if op == "VCMPRS":     # 0.4.3 (Xcry_Zsparse): indices of the lanes where v0 != 0 -> U32 table
            d = tl.td[f["rs1"]]
            if d.dt != fp.U32:
                raise Trap("SHAPE", "VCMPRS writes a U32 table")
            pos, base = tl.xr(f["rd"]), tl.xr(f["rs2"])
            lanes = np.nonzero(V[0][:tl.vl] != 0)[0]
            n = len(lanes)
            if pos + n > d.rows * d.cols:
                raise Trap("RANGE", f"VCMPRS: {n} indices from element {pos} do not fit {d.rows} x {d.cols}")
            regs = []
            for k in range(n):
                key, buf, o2 = mem.resolve(mem.elem_addr(d, pos + k), i)
                if key != ("sram", i):
                    raise SimError("VCMPRS writes only to local SRAM")
                regs.append((key, o2, o2 + 4))
            self._core_access(tl, writes=regs, what=ins.text)
            buf = mem.sram[i]
            for k, (_, o2, _) in enumerate(regs):
                buf[o2:o2 + 4] = int((base + int(lanes[k])) & 0xFFFFFFFF).to_bytes(4, "little")
            tl.setx(f["rd"], pos + n)
            tl.stats["vpu"] += 1
            return 1 + math.ceil(n * 4 / self.T["vpu_sram_bytes_per_cycle"])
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
        if op == "STU.DSCALE":     # 0.4.3 (Xcry_Zdgate): S = S Diag(a), a per key channel (column of S)
            if ins.word is not None and (ins.word >> 7 & 31 or ins.word >> 20 & 31):   # P-013 for new codes
                raise Trap("ILLEGAL", "STU.DSCALE: rd and rs2 are reserved (0)")
            a = self._vec(tl, f["rs1"], ins.text).astype(np.float32)
            if a.size != S.shape[1]:
                raise Trap("SHAPE", f"STU.DSCALE: a has {a.size} values, the state has {S.shape[1]} columns")
            tl.stu = (S * a[None, :]).astype(np.float32)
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

    def _stu_gdn(self, tl, o, vec=False):
        """0.3 STU.GDN: T tokena jedne glave u jednom prolazu kroz redove stanja.
        Racuna se u FP32; stanje se cita i pise u tipu iz deskriptora (FP16).
        0.4.3 vec=True (STU.GDN.V, Xcry_Zdelta): g red t = [a (dk), b (dk), c (dv)], kapije po kanalu."""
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
        if vec and G.shape[1] != 2 * dk + dv:
            raise Trap("SHAPE", f"STU.GDN.V: g has {G.shape[1]} columns, needs 2 dk + dv = {2 * dk + dv}")
        for t in range(Tn if vec else 0):
            a, b, c = G[t, :dk], G[t, dk:2 * dk], G[t, 2 * dk:]
            S = (S * a[None, :]).astype(np.float32)
            u = (S @ (b * K[t]).astype(np.float32)).astype(np.float32)
            S = (S + np.outer((c * Vv[t]).astype(np.float32) - u, K[t])).astype(np.float32)
            out[t] = (S @ Q[t]).astype(np.float32)
        for t in range(0 if vec else Tn):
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
        # 0.4.3: STU.GDN.V also multiplies b * k and c * v per token (dk + dv more lanes); a is in the S pass
        cyc = Tn * math.ceil((3 * dv * dk + ((dk + dv) if vec else 0)) / W) + self.T["stu_latency"]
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
