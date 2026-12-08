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
        for a, b in self.span(d):
            if b <= a:
                continue
            key, _, off = self.resolve(a, tile)
            out.append((key, off, off + (b - a)))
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


def _overlap(ra, rb):
    for ka, a0, a1 in ra:
        for kb, b0, b1 in rb:
            if ka == kb and a0 < b1 and b0 < a1:
                return (ka, max(a0, b0), min(a1, b1))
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
        self.v = np.zeros((32, 16), np.float32)
        self.td = [Desc() for _ in range(8)]
        self.sem = [0] * 16
        self.queues = {"DMA": [], "MX0": [], "MX1": []}
        self.res_free = {"DMA": 0, "MX0.load": 0, "MX0.pipe": 0, "MX1.load": 0, "MX1.pipe": 0}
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
        self.stats = dict(instr=0, mx_busy=[0, 0], mx_macs=[0, 0], dma_busy=0, dma_bytes=0, vpu=0, stu=0)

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
    def __init__(self, programs, dram_bytes=32 << 20, ntiles=None, trace=False):
        """programs: lista (instrukcije, labele) po polju; None = polje ne radi."""
        n = ntiles or len(programs)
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
        if o.unit == "DMA":
            return ["DMA"]
        a = o.unit
        if n.endswith(".LDW"):
            return [a + ".load"]
        if n.endswith(".SWAP"):
            return [a + ".load", a + ".pipe"]
        if n.endswith(".CFG"):
            return []
        return [a + ".pipe"]

    def _try_start(self, tl, unit, o):
        res = self._resources(o)
        if any(tl.res_free[r] > self.t for r in res):
            return False
        if o.w and tl.sem[o.w] <= 0:
            return False
        if o.w:
            tl.sem[o.w] -= 1
        o.start = self.t
        dur = self._execute_async(tl, o)
        o.end = self.t + max(1, dur)
        for r in res:
            tl.res_free[r] = o.end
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
            o.apply = lambda: mx.__setitem__("shadow", W)
            st["mx_busy"][arr] += T["mx_ldw_cycles"]
            return T["mx_ldw_cycles"]
        if n.endswith(".SWAP"):
            o.apply = lambda: (mx.__setitem__("active", mx["shadow"]), mx.__setitem__("shadow", mx["active"]))
            return 1
        if n.endswith(".MM"):
            d, acc = S["rs1"], f["rs2"]
            M, K = d.rows, d.cols
            if M > 256 or K > 64:
                raise SimError(f"{o}: blok aktivacija je najvise 256x64, dobijeno {M}x{K}")
            A = mem.read(d, i)
            o.reads = mem.regions(d, i)
            Wa = mx["active"]
            prod = (A.astype(np.float32) @ Wa[:K, :]).astype(np.float32)

            def ap():
                mx["acc"][acc][:M] = (mx["acc"][acc][:M] + prod).astype(np.float32)
            o.apply = ap
            cyc = M + 127
            st["mx_busy"][arr] += cyc
            st["mx_macs"][arr] += M * K * 64
            return cyc
        if n.endswith(".ZERO"):
            acc = f["rs2"]
            o.apply = lambda: mx["acc"][acc].fill(0)
            return 1
        if n.endswith(".ST"):
            d, acc = S["rs1"], f["rs2"]
            cfg = mx["cfg"]
            Y = mx["acc"][acc][:d.rows, :d.cols] * np.float32(cfg["scale"])
            if cfg["bias"] is not None:
                Y = Y + mem.read(cfg["bias"], i).reshape(1, -1)[:, :d.cols]
            Y = fp.ACT[cfg["act"]](Y.astype(np.float32))
            o.writes = mem.regions(d, i)
            o.apply = lambda: mem.write(d, i, Y)
            st["mx_busy"][arr] += d.rows
            return max(1, d.rows)
        raise SimError(f"nepodrzan nalog {n}")

    def _tile_of(self, d, tile):
        key, _, _ = self.mem.resolve(d.base, tile)
        return key[1] if key[0] == "sram" else tile

    def _dma_time(self, tl, o, nbytes):
        keys = {k[0] for k, _, _ in o.reads + o.writes}
        tiles = {k[1] for k, _, _ in o.reads + o.writes if k[0] == "sram"}
        if "dram" in keys:
            bw = T["dram_bytes_per_cycle"]
        elif len(tiles) > 1 or (tiles and tl.idx not in tiles):
            bw = T["noc_bytes_per_cycle"]
        else:
            bw = T["sram_bytes_per_cycle"]
        hops = 0
        for t in tiles:
            if t != tl.idx:   # mreza 6x4, XY rutiranje
                hops = max(hops, abs(t % 6 - tl.idx % 6) + abs(t // 6 - tl.idx // 6))
        cyc = T["dma_setup_cycles"] + math.ceil(nbytes / bw) + hops * T["noc_hop_latency"]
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
        cost = T["core_cpi"]
        mem, i = self.mem, tl.idx
        if ins.xcry:
            f = a["_f"]
            d = ins.idef
            if not d.sync:
                unit = "DMA" if d.unit == "DMA" else f"MX{d.array}"
                q = tl.queues[unit]
                if len(q) >= T["issue_queue_depth"]:
                    tl.stall = f"pun red {unit}"
                    return False
                o = Op(i, unit, ins, self.t)
                for k in ("rs1", "rs2"):
                    if k in f:
                        o.snap[k] = tl.td[f[k]].copy() if f[k] < 8 else None
                if op in ("DMA.GATHER",):
                    o.snap["rs1+1"] = tl.td[f["rs1"] + 1].copy()
                if op in ("DMA.SCATTER",):
                    o.snap["rs2+1"] = tl.td[f["rs2"] + 1].copy()
                if op == "NOC.MCAST":
                    o.snap["mcast"] = tl.mcast
                if op.endswith(".CFG"):
                    c = tl.xr(f["rs1"])
                    o.snap["cfg"] = dict(act=c & 3, bias=tl.td[(c >> 3) & 7].copy() if c & 4 else None,
                                         scale=float(tl.f[f["rs2"]]) if c & 64 else 1.0)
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
            tl.td[f["rd"]] = Desc(base=w & ((1 << 40) - 1), rows=(w >> 40) & 0xFFFF, cols=(w >> 56) & 0xFFFF,
                                  stride=(w >> 72) & 0xFFFFFF, dt=(w >> 96) & 0xF, layout=(w >> 100) & 0xF,
                                  scaleoff=(w >> 104) & 0xFFFF)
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
            return 1 + T["noc_hop_latency"]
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
        if op in ("VADD", "VSUB", "VMUL", "VFMA", "VMAX", "VMIN"):
            x, y = V[f["rs1"]], V[f["rs2"]]
            V[f["rd"]] = {"VADD": x + y, "VSUB": x - y, "VMUL": x * y, "VFMA": V[f["rd"]] + x * y,
                          "VMAX": np.maximum(x, y), "VMIN": np.minimum(x, y)}[op]
            tl.stats["vpu"] += 1
            return T["vpu_cycles"]
        if op in ("VADD.F", "VSUB.F", "VMUL.F", "VFMA.F"):
            x, y = V[f["rs1"]], np.float32(tl.f[f["rs2"]])
            V[f["rd"]] = {"VADD.F": x + y, "VSUB.F": x - y, "VMUL.F": x * y, "VFMA.F": V[f["rd"]] + x * y}[op]
            tl.stats["vpu"] += 1
            return T["vpu_cycles"]
        if op in ("VEXP", "VRSQRT", "VRCP", "VSILU", "VGELU"):
            x = V[f["rs1"]]
            with np.errstate(all="ignore"):
                V[f["rd"]] = {"VEXP": np.exp(x), "VRSQRT": 1 / np.sqrt(x), "VRCP": 1 / x,
                              "VSILU": fp.silu(x), "VGELU": fp.gelu(x)}[op]
            tl.stats["vpu"] += 1
            return T["vpu_transcendental_cycles"]
        if op in ("VLD", "VST"):
            d = tl.td[f["rs1"]]
            idx0 = tl.xr(f["rs2"])
            if fp.is_packed(d.dt):
                raise SimError("VLD/VST ne rade sa FP4; za upis koristi VQUANT.NV4")
            eb = int(fp.elem_bytes(d.dt))
            addrs = [mem.elem_addr(d, idx0 + k) for k in range(16)]
            regs = []
            for ad in addrs:
                key, buf, off = mem.resolve(ad, i)
                if key != ("sram", i):
                    raise SimError("VLD/VST rade samo nad lokalnim SRAM-om")
                regs.append((key, off, off + eb))
            if op == "VLD":
                self._core_access(tl, reads=regs, what=ins.text)
                buf = mem.sram[i]
                V[f["rd"]] = np.array([fp.from_bytes(buf[o:o + eb], d.dt, 1)[0] for _, o, _ in regs], np.float32)
            else:
                self._core_access(tl, writes=regs, what=ins.text)
                buf = mem.sram[i]
                q = fp.quantize(V[f["rd"]], d.dt).tobytes()
                for k, (_, o, _) in enumerate(regs):
                    buf[o:o + eb] = q[k * eb:(k + 1) * eb]
            tl.stats["vpu"] += 1
            return T["vpu_cycles"]
        if op == "VQUANT.NV4":
            d = tl.td[f["rs1"]]
            if d.dt != fp.NVFP4 or d.T:
                raise SimError("VQUANT.NV4 trazi deskriptor tipa NVFP4")
            idx0 = tl.xr(f["rs2"])
            if idx0 % 16:
                raise SimError("VQUANT.NV4: element mora biti poravnat na blok od 16")
            r, c = divmod(idx0, d.cols)
            e, s = fp.pack_fp4(V[f["rd"]], fp.NVFP4)
            key, buf, off = mem.resolve(d.base, i)
            eo = off + r * d.stride + c // 2
            so = off + d.scaleoff + (r * d.cols + c) // 16
            self._core_access(tl, writes=[(key, eo, eo + 8), (key, so, so + 1)], what=ins.text)
            buf[eo:eo + 8] = e
            buf[so:so + 1] = s
            tl.stats["vpu"] += 1
            return 2
        if op in ("VREDMAX", "VREDSUM"):
            x = V[f["rs1"]]
            tl.f[f["rd"]] = np.max(x) if op == "VREDMAX" else np.float32(np.sum(x, dtype=np.float32))
            tl.stats["vpu"] += 1
            return 2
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
        per = T["stu_elems_per_cycle"]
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

    # ---------------- izvestaj
    def report(self):
        cyc = max(self.t, 1)
        out = dict(cycles=self.t, us=self.t / (T["clock_ghz"] * 1e3), tiles=[])
        for tl in self.tiles:
            s = tl.stats
            macs = sum(s["mx_macs"])
            out["tiles"].append(dict(tile=tl.idx, instr=s["instr"], dma_bytes=s["dma_bytes"],
                                     mx_util=[s["mx_macs"][k] / (64 * 64 * cyc) for k in range(2)],
                                     macs=macs))
        return out
