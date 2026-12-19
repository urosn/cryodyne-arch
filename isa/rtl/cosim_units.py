"""Co-simulation of the 0.3.7 RTL units against xcrysim (task 20b and later units).

A test is a short Xcry program for tile 0. xcrysim runs it (trace on); every asynchronous order it issues is
captured with its descriptors as xcrysim snapshots them at issue. The RTL testbench gets the same SRAM image and
the same orders, runs them through the unit and dumps the SRAM, which is compared with xcrysim byte for byte
over the regions the program writes. Cycle counts are reported next to xcrysim's.

    python3 cosim_units.py mxu        # 20b MX unit tests
"""
import math
import os
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import xcrysim as X  # noqa: E402
from xcrysim import fp, machine  # noqa: E402

_built = {}
MXOPS = {"CFG": 0, "LDW": 1, "SWAP": 2, "MM": 3, "ZERO": 4, "ST": 5, "RSCALE": 6, "MMZ": 7}


def td_word(d):
    """Descriptor as 128 bits in the TD.LD layout."""
    if d is None:
        return 0
    return ((d.base & ((1 << 40) - 1)) | (d.rows << 40) | (d.cols << 56) | (d.stride << 72) | (d.dt << 96) |
            (d.layout << 100) | ((d.scaleoff & 0xFFFFFF) << 104))


def capture(src, setup, trace=True, timing=None, rev="D"):
    """Run src on xcrysim tile 0 after setup(chip); returns (chip, initial SRAM image, issued orders).
    rev = chip revision of xcrysim (task 85: "E" for the rev E instructions)."""
    ops = []
    orig = machine.Op.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        ops.append(self)
    machine.Op.__init__ = init
    try:
        ch = X.Chip([X.assemble(src)], trace=trace, timing=timing, rev=rev)
        setup(ch)
        img = bytes(ch.mem.sram[0])
        ch.run()
    finally:
        machine.Op.__init__ = orig
    return ch, img, ops


def cfg_x(c):
    """Rebuild the MX.CFG word from xcrysim's captured configuration."""
    x = c["act"] | 64 | (c.get("rowop", 0) << 7) | (c.get("mask", 0) << 16) | (c.get("resid", 0) << 18)
    if c["bias"] is not None:
        x |= 4
    if c.get("colscale") is not None:
        x |= 1 << 12
    return x


def mx_orders(ops, unit="MX0"):
    rows = []
    for o in ops:
        if o.unit != unit:
            continue
        name = o.ins.op.split(".", 1)[1]
        f = o.ins.args["_f"]
        op = MXOPS[name]
        acc = f.get("rs2", 0) if name in ("MM", "MMZ", "ZERO", "ST", "RSCALE") else 0
        x = fv = 0
        tb = tc = tdd = 0
        if name == "CFG":
            c = o.snap["cfg"]
            x = cfg_x(c)
            fv = int(np.float32(c["scale"]).view(np.uint32))
            tb, tc, tdd = td_word(c["bias"]), td_word(c.get("stat")), td_word(c.get("colscale"))
        td = td_word(o.snap.get("rs1")) if name not in ("CFG", "SWAP", "ZERO") else 0
        head = (op << 12) | (acc << 9) | (o.w << 5) | o.s
        rows.append([head, x, fv, td, tb, tc, tdd, 0])
    return rows


def write_img(path, img, nlines):
    with open(path, "w") as f:
        for i in range(nlines):
            f.write(img[i * 64:(i + 1) * 64][::-1].hex() + "\n")


def read_img(path):
    out = bytearray()
    for ln in open(path).read().split():
        out += bytes.fromhex(ln.translate(str.maketrans("xXzZ", "0000")))[::-1]
    return bytes(out)


def build(name, srcs, params):
    key = (name, tuple(sorted(params.items())))
    if key not in _built:
        out = os.path.join(tempfile.gettempdir(), f"xcry_{name}_{abs(hash(key)) % 10**8}.vvp")
        subprocess.run(["iverilog", "-g2012", "-o", out] + [f"-P{name}.{k}={v}" for k, v in params.items()] +
                       [os.path.join(HERE, s) for s in srcs], check=True)
        _built[key] = out
    return _built[key]


MXU_SRC = ["tb_mxu.v", "xcry_mxu.v", "xcry_mx.v", "xcry_pe.v", "fp32.v", "xcry_drain.v", "xcry_sram.v"]


def vbuild(top, srcs, params):
    """Verilator build (much faster runs, ~15 min compile for the 64 x 64 array); cached in $XCRY_VL_DIR."""
    root = os.environ.get("XCRY_VL_DIR", os.path.join(tempfile.gettempdir(), "xcry_vl"))
    tag = f"{top}_" + "_".join(f"{k}{v}" for k, v in sorted(params.items()))
    exe = os.path.join(root, tag, "obj_dir", "V" + top)
    newest = max(os.path.getmtime(os.path.join(HERE, s)) for s in srcs)
    if not os.path.exists(exe) or os.path.getmtime(exe) < newest:
        os.makedirs(os.path.join(root, tag), exist_ok=True)
        subprocess.run(["verilator", "--binary", "--timing", "-Wno-fatal", "-Wno-lint", "-Wno-style", "-O2",
                        "--top-module", top, "-j", str(os.cpu_count())] + [f"-G{k}={v}" for k, v in params.items()] +
                       [os.path.join(HERE, s) for s in srcs], cwd=os.path.join(root, tag), check=True,
                       capture_output=True)
    return [exe]


def runner(top, srcs, params):
    """Command that runs the testbench: Verilator when XCRY_SIM=verilator, Icarus Verilog otherwise."""
    if os.environ.get("XCRY_SIM") == "verilator":
        return vbuild(top, srcs, params)
    return ["vvp", "-n", build(top, srcs, params)]


def run_mxu(img, orders, nlines=4096):
    cmd = runner("tb_mxu", MXU_SRC, dict(NORD=max(64, len(orders)), LINES=nlines))
    d = tempfile.mkdtemp()
    write_img(os.path.join(d, "mem.hex"), img, nlines)
    with open(os.path.join(d, "ord.hex"), "w") as f:
        for r in orders:
            f.write("\n".join(f"{v:032x}" for v in r) + "\n")
    r = subprocess.run(cmd + [f"+NORD={len(orders)}", f"+LINES={nlines}"], cwd=d,
                       capture_output=True, text=True, check=True)
    info = {}
    for ln in r.stdout.splitlines():
        p = ln.split()
        if p and p[0] in ("CYCLES", "STBUSY", "HPM7"):
            info[p[0].lower()] = int(p[1])
        if p and p[0] == "TRAP":
            info.setdefault("traps", []).append(p[1])
    return read_img(os.path.join(d, "out.hex")), info


def tdset(td, **kv):
    out = []
    for k, v in kv.items():
        out += [f"li t0, {v}", f"TD.SET td{td}, t0, {k}"]
    return out


def compare(sim, rtl, regions, dt=None):
    """Byte comparison over regions [(addr, nbytes, dtype)]; returns dict with exact fraction and max rel err."""
    res = {}
    for a, n, d in regions:
        s, r = np.frombuffer(sim[a:a + n], np.uint8), np.frombuffer(rtl[a:a + n], np.uint8)
        res.setdefault("bytes", 0)
        res["bytes"] += n
        res.setdefault("diff_bytes", 0)
        res["diff_bytes"] += int(np.count_nonzero(s != r))
        if d is not None:
            k = int(fp.elem_bytes(d))
            sv = fp.from_bytes(sim[a:a + n], d, n // k).astype(np.float64)
            rv = fp.from_bytes(rtl[a:a + n], d, n // k).astype(np.float64)
            den = max(float(np.max(np.abs(sv))), 1e-30)
            res["max_rel"] = max(res.get("max_rel", 0.0), float(np.max(np.abs(rv - sv))) / den)
    return res


# ---------------------------------------------------------------- 20b tests
def mxu_case(name, M=64, K=64, fp4=False, odt=fp.FP32, cfg=None, nblocks=2, seed=1, rscale=False, zero=False):
    """nblocks weight blocks: LDW W0, SWAP, (LDW W1 while) MMZ A0 -> acc0, SWAP, MM A1 -> acc0 (accumulates)...,
    then MX.CFG + MX.ST. Covers the double buffer, MMZ / MM streaming, drain and the interlock."""
    rng = np.random.default_rng(seed)
    dt = fp.MXFP4 if fp4 else fp.FP8E4M3
    Kw = K
    Wb = 0x00000
    Ab = 0x10000
    Ob = 0x30000
    Bb, Cb, Sb, Fb = 0x38000, 0x38400, 0x38800, 0x3A000
    src = []
    for b in range(nblocks):
        if fp4:   # weights stored N x K (layout T), scales after the codes
            src += tdset(b, base=Wb + b * 0x2000, rows=Kw, cols=64, stride=64, dt=dt, layout=1, scaleoff=0x1000)
        else:
            src += tdset(b, base=Wb + b * 0x2000, rows=Kw, cols=64, stride=64, dt=dt)
    for b in range(nblocks):
        src += tdset(4, base=Ab + b * 0x4000, rows=M, cols=Kw, stride=64, dt=dt, scaleoff=0x3000) if b == 0 else []
    od = fp.elem_bytes(odt)
    src += tdset(5, base=Ob, rows=M, cols=64, stride=int(64 * od), dt=odt)
    src += tdset(6, base=Bb, rows=1, cols=64, stride=256, dt=fp.FP32)
    src += tdset(7, base=Sb, rows=M, cols=4, stride=16, dt=fp.FP32)
    prog = ["MX0.LDW td0", "MX0.SWAP"]
    for b in range(nblocks):
        if b + 1 < nblocks:
            prog += [f"MX0.LDW td{b + 1}"]
        prog += [f"li t1, {Ab + b * 0x4000}", "TD.SET td4, t1, base", f"MX0.{'MMZ' if b == 0 else 'MM'} acc0, td4"]
        if b + 1 < nblocks:
            prog += ["MX0.SWAP"]
    if zero:
        prog += ["MX0.ZERO acc5"]
    if rscale:
        prog += ["MX0.RSCALE td7, acc0"]
    c = dict(act=0, scale=1.0, bias=False, colscale=False, rowop=0, mask=0, resid=0)
    c.update(cfg or {})
    x = c["act"] | 64 | (c["rowop"] << 7) | (7 << 9) | (c["mask"] << 16) | (c["resid"] << 18)
    if c["bias"]:
        x |= 4 | (6 << 3)
    if c["colscale"]:
        x |= (1 << 12) | (3 << 13)
        src += tdset(3, base=Cb, rows=1, cols=64, stride=256, dt=fp.FP32)
    prog += [f"li a0, {Fb}", "flw f0, 0(a0)", f"li t1, {x}", "MX0.CFG t1, f0", "MX0.ST td5, acc0", "FENCE.ACC", "wfi"]
    text = "\n".join("    " + s for s in src + prog) + "\n"

    def setup(ch):
        for b in range(nblocks):
            W = rng.standard_normal((Kw, 64)) * 0.5
            A = rng.standard_normal((M, Kw))
            if fp4:
                e, s = fp.pack_fp4(np.ascontiguousarray(W.T).astype(np.float32).reshape(-1), dt)
                for r in range(64):
                    ch.mem.put(Wb + b * 0x2000 + r * 64, e[r * Kw // 2:(r + 1) * Kw // 2])
                ch.mem.put(Wb + b * 0x2000 + 0x1000, s)
                e, s = fp.pack_fp4(A.astype(np.float32).reshape(-1), dt)
                for r in range(M):
                    ch.mem.put(Ab + b * 0x4000 + r * 64, e[r * Kw // 2:(r + 1) * Kw // 2])
                ch.mem.put(Ab + b * 0x4000 + 0x3000, s)
            else:
                for r in range(Kw):
                    ch.mem.put(Wb + b * 0x2000 + r * 64, fp.to_bytes(W[r], dt))
                for r in range(M):
                    ch.mem.put(Ab + b * 0x4000 + r * 64, fp.to_bytes(A[r], dt))
        ch.mem.put(Bb, fp.to_bytes(rng.standard_normal(64), fp.FP32))
        ch.mem.put(Cb, fp.to_bytes(rng.random(64) + 0.5, fp.FP32))
        st = np.stack([rng.standard_normal(M) * 2, rng.random(M) * 50 + 1, rng.random(M) + 0.5, np.zeros(M)], 1)
        st[0, 0] = -np.inf
        ch.mem.put(Sb, fp.to_bytes(st, fp.FP32))
        ch.mem.put(Fb, fp.to_bytes(np.array([c["scale"]]), fp.FP32))

    ch, img, ops = capture(text, setup)
    sim = bytes(ch.mem.sram[0])
    orders = mx_orders(ops)
    rtl, info = run_mxu(img, orders)
    regions = [(Ob, int(M * 64 * od), odt), (Sb, M * 16, None)]
    res = compare(sim, rtl, regions)
    mm = [(s, e) for s, e, t, u, op in ch.log if u == "MX0"]
    out = dict(case=name, sim_cycles=max(e for s, e in mm) - min(s for s, e in mm), rtl_cycles=info.get("cycles"),
               traps=info.get("traps", []), **res)
    return out


MXU_CASES = [
    ("fp8 M64 FP32 out", dict()),
    ("fp8 M200 2 blocks + bias, colscale, scale, BF16 out", dict(M=200, odt=fp.BF16, cfg=dict(bias=True, colscale=True, scale=0.5))),
    ("fp8 M64 3 blocks, GELU, FP8 out", dict(nblocks=3, odt=fp.FP8E4M3, cfg=dict(act=2))),
    ("fp8 M64 online softmax + causal mask", dict(cfg=dict(rowop=1, mask=1))),
    ("fp8 M64 RSCALE, then NORM", dict(rscale=True, cfg=dict(rowop=2))),
    ("fp8 M64 resid FP8 (D-010 low part), ZERO of acc5", dict(odt=fp.FP8E4M3, cfg=dict(resid=1), zero=True)),
    ("fp4 K128 M64 (D-011, D-013)", dict(fp4=True, K=128)),
    ("fp4 K128 M200 2 blocks, SiLU", dict(fp4=True, K=128, M=200, cfg=dict(act=1))),
]


def mxu_all(cases=None):
    out = []
    for name, kw in (cases or MXU_CASES):
        r = mxu_case(name, **kw)
        print(r, flush=True)
        out.append(r)
    return out




# ---------------------------------------------------------------- 20f NoC
NOC_SRC = ["tb_noc.v", "xcry_noc.v"]
MC_COLS = [0, 2, 3, 5]


def mc_tile(k, cols=6, rows=4):
    """Router (tile index) of LPDDR5X controller k (xcrysim noc.py: k < 4 north edge, else south)."""
    return MC_COLS[k % 4] + (0 if k < 4 else (rows - 1) * cols)


def run_noc(tx, NX=16):
    """tx: {tile: [(mask, edge, nflits)]} -> (cycles, deliveries [(kind, where, id, seq, cycle)])."""
    cmd = runner("tb_noc", NOC_SRC, dict(NX=NX))
    d = tempfile.mkdtemp()
    ids = {}
    with open(os.path.join(d, "tx.hex"), "w") as f:
        for t in range(24):
            lst = tx.get(t, [])
            assert len(lst) < NX
            for i in range(NX):
                if i < len(lst):
                    mask, edge, n = lst[i]
                    tid = len(ids) + 1
                    ids[tid] = (t, mask, edge, n)
                    f.write(f"{(tid << 48) | (edge << 40) | (n << 24) | mask:016x}\n")
                else:
                    f.write("0" * 16 + "\n")
    r = subprocess.run(cmd, cwd=d, capture_output=True, text=True, check=True)
    cyc = int([ln for ln in r.stdout.splitlines() if ln.startswith("CYCLES")][0].split()[1])
    rx = [ln.split() for ln in open(os.path.join(d, "rx.txt")).read().splitlines()]
    return cyc, ids, [(k, int(w), int(i), int(s), int(c)) for k, w, i, s, c in rx]


def check_noc(ids, rx):
    """Every flit reaches every destination once, in order; returns (ok, last delivery cycle per transfer)."""
    got = {}
    for k, w, i, s, c in rx:
        got.setdefault((i, k, w), []).append((c, s))
    ok, end = True, {}
    for tid, (src, mask, edge, n) in ids.items():
        dests = [("E", (0 if t < 6 else 6) + t % 6) if edge else ("T", t) for t in range(24) if mask >> t & 1]
        for k, w in dests:
            lst = got.get((tid, k, w), [])
            if [s for _, s in sorted(lst)] != list(range(n)):
                ok = False
            if lst:
                end[tid] = max(end.get(tid, 0), max(c for c, _ in lst))
    return ok, end


def fabric_estimate(tx):
    """xcrysim mesh model (noc.py) for the same transfers, all started at cycle 0, in tile order."""
    from xcrysim.noc import Fabric
    T = dict(machine.T)
    fb = Fabric(T, 24, 6, 1)
    out = 0
    for t in range(24):
        now = 0
        for mask, edge, n in tx.get(t, []):
            dst = [k for k in range(24) if mask >> k & 1]
            if edge:
                cyc = fb.transfer(now, ("sram", t), ("dram", 0), n * 192 * 8)   # one controller's share of 1/8
                cyc = None
            else:
                cyc = max(fb.transfer(now, ("sram", t), ("sram", k), n * 192) for k in dst)
            if cyc is not None:
                now += cyc
                out = max(out, now)
    return out


def noc_scenarios():
    full = (1 << 24) - 1
    sc = {}
    sc["unicast 0 -> 23, 96 KB"] = {0: [(1 << 23, 0, 512)]}
    sc["permutation t -> t+7, 24 KB each"] = {t: [(1 << ((t + 7) % 24), 0, 128)] for t in range(24)}
    sc["hot spot: all -> tile 8, 6 KB each"] = {t: [(1 << 8, 0, 32)] for t in range(24) if t != 8}
    sc["multicast 0 -> all 24, 48 KB"] = {0: [(full, 0, 256)]}
    sc["multicast from 4 tiles to 6 each"] = {t: [(0x3F << (6 * (t // 6)), 0, 64)] for t in (0, 7, 14, 21)}
    # tile t starts at controller t mod 8 (the 256-byte interleave spreads a stream over all 8)
    sc["all tiles write LPDDR5X, 48 KB each (8 controllers)"] = {
        t: [(1 << mc_tile((t + k) % 8), 1, 32) for k in range(8)] for t in range(24)}
    sc["same, all tiles start at controller 0 (no interleave)"] = {
        t: [(1 << mc_tile(k), 1, 32) for k in range(8)] for t in range(24)}
    return sc


def noc_all():
    out = []
    for name, tx in noc_scenarios().items():
        cyc, ids, rx = run_noc(tx)
        ok, end = check_noc(ids, rx)
        nbytes = sum(n * 192 * bin(m).count("1") for lst in tx.values() for m, e, n in lst)
        est = fabric_estimate(tx)
        dram = all(e for lst in tx.values() for m, e, n in lst)
        if dram:      # xcrysim: all bytes over 8 controllers at lpddr_bytes_per_cycle
            est = math_ceil(nbytes / machine.T["lpddr_bytes_per_cycle"])
        r = dict(case=name, delivered_ok=ok, rtl_cycles=max(end.values()) if end else cyc, xcrysim_mesh=est,
                 bytes=nbytes, rtl_bytes_per_cycle=round(nbytes / max(1, max(end.values()) if end else cyc), 1))
        print(r, flush=True)
        out.append(r)
    return out


def math_ceil(x):
    import math
    return math.ceil(x)



# ---------------------------------------------------------------- 20e DMA (with xcry_nif, xcry_noc, controller stubs)
DMA_SRC = ["tb_dma.v", "xcry_dma.v", "xcry_rope.v", "xcry_drain.v", "xcry_vpu.v", "fp32.v", "xcry_nif.v", "xcry_noc.v", "xcry_mc_stub.v", "xcry_sram.v"]
DMAOPS = {"DMA.2D": 0, "DMA.GATHER": 1, "DMA.SCATTER": 2, "NOC.SEND": 4, "NOC.MCAST": 5, "DMA.ROPE": 6, "DMA.ROPE2": 7}
TILE_BYTES = 64 * 32 * 64            # tb_dma DEPTH = 64: 128 KB of SRAM per tile in the testbench
MC_SIZE = 65536                      # bytes per controller stub -> 512 KB of LPDDR5X


def dma_orders(ops, ntiles=24, NORD=16):
    per = {t: [] for t in range(ntiles)}
    for o in ops:
        if o.ins.op not in DMAOPS:
            continue
        S = o.snap
        tab = S.get("rs1+1") if o.ins.op == "DMA.GATHER" else S.get("rs2+1")
        head = (DMAOPS[o.ins.op] << (4 + 5 + 24)) | (o.w << 29) | (o.s << 24) | (S.get("mcast", 0) & 0xFFFFFF)
        rope = o.ins.op in ("DMA.ROPE", "DMA.ROPE2")       # task 85: positions td[rs1+1], cos / sin td[rs1+2]
        per[o.tile].append([head, td_word(S["rs1"]), td_word(S["rs2"]), td_word(tab),
                            td_word(S["rs1+1"]) if rope else 0, td_word(S["rs1+2"]) if rope else 0])
    for t in per:
        assert len(per[t]) <= NORD
        if per[t]:
            per[t][0][0] |= len(per[t]) << 96
    return per


def run_dma(srams, dram, per, ntiles=24, NORD=16, lat=0, want=None, rope=None):
    """srams: initial images per tile, dram: initial LPDDR5X bytes, want: per tile the lines to dump (default all).
    rope = (LANES, WB) builds the testbench with REV = 1 (task 85). Returns (final srams, final dram, info)."""
    par = dict(NORD=NORD, LAT=lat)
    if rope:
        par.update(REV=1, LANES=rope[0], WB=rope[1])
    d = tempfile.mkdtemp()
    init, dump = [], []
    for t in range(ntiles):
        img = srams[t][:TILE_BYTES]
        for ln in range(TILE_BYTES // 64):
            if want is None or ln in want[t]:
                dump.append((t << 24) | ln)
            if any(img[ln * 64:(ln + 1) * 64]):
                init.append((t, ln, img[ln * 64:(ln + 1) * 64]))
    if max(len(init), len(dump)) > 8192:     # task 85: the 24-tile rotation cases preload more than the default
        par["NINITMAX"] = 1 << (max(len(init), len(dump)) - 1).bit_length()
    cmd = runner("tb_dma", DMA_SRC, par)
    with open(os.path.join(d, "init.hex"), "w") as f:
        for t, ln, b in init:
            f.write(f"{t:02x}{ln:06x}" + b[::-1].hex() + "\n")
    with open(os.path.join(d, "dump.hex"), "w") as f:
        f.write("\n".join(f"{x:08x}" for x in dump) + "\n")
    with open(os.path.join(d, "ord.hex"), "w") as f:
        for t in range(ntiles):
            lst = per.get(t, [])
            for i in range(NORD):
                row = lst[i] if i < len(lst) else [0] * 6
                f.write("\n".join(f"{v:032x}" for v in row) + "\n")
    mc = [bytearray(MC_SIZE) for _ in range(8)]
    for o in range(0, min(len(dram), 8 * MC_SIZE), 256):
        k, la = (o >> 8) & 7, ((o >> 11) << 8)
        mc[k][la:la + 256] = dram[o:o + 256]
    for k in range(8):
        with open(os.path.join(d, f"mc{k}.hex"), "w") as f:
            f.write("\n".join(f"{b:02x}" for b in mc[k]) + "\n")
    r = subprocess.run(cmd + [f"+NINIT={len(init)}", f"+NDUMP={len(dump)}"], cwd=d, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stdout[-2000:] + r.stderr[-2000:])
    info = dict(ends={})
    for ln in r.stdout.splitlines():
        p = ln.split()
        if p and p[0] == "CYCLES":
            info["cycles"] = int(p[1])
        elif p and p[0] == "END":
            info["ends"][int(p[1])] = int(p[2])
        elif p and p[0] == "ROPE0":            # task 85: tile 0 pass A, engine, and the engine's read / lanes / write cycles
            info["rope0"] = dict(zip(("passA", "engine", "read", "lanes", "write", "start"), map(int, p[1:7])))
        elif p and p[0] == "TRAP":
            info.setdefault("traps", []).append(ln)
    lines = open(os.path.join(d, "out.hex")).read().split()
    out = [bytearray(TILE_BYTES) for _ in range(ntiles)]
    for x, ln in zip(dump, lines):
        out[x >> 24][(x & 0xFFFFFF) * 64:(x & 0xFFFFFF) * 64 + 64] = bytes.fromhex(ln.replace("x", "0"))[::-1]
    dr = bytearray(8 * MC_SIZE)
    for k in range(8):
        vals = [int(v.replace("x", "0"), 16) for v in open(os.path.join(d, f"mc{k}_out.hex")).read().splitlines()
                if v.strip() and not v.startswith("//")]
        b = bytes(vals)
        for la in range(0, MC_SIZE, 256):
            o = ((la >> 8) << 11) | (k << 8)
            dr[o:o + 256] = b[la:la + 256]
    return out, dr, info


def dma_case(name, progs, setup, timing=None, rev="D", rope=None):
    """progs: {tile: source}; runs xcrysim (24 tiles) and the RTL; compares all tile SRAM and LPDDR5X.
    rev / rope (task 85): xcrysim revision and the (LANES, WB) of the RTL rotation engine."""
    ops = []
    orig = machine.Op.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        ops.append(self)
    machine.Op.__init__ = init
    try:
        ch = X.Chip([X.assemble(progs[t]) if t in progs else None for t in range(24)], ntiles=24,
                    dram_bytes=8 * MC_SIZE, trace=True, timing=timing, rev=rev)
        setup(ch)
        srams0 = [bytes(s) for s in ch.mem.sram]
        dram0 = bytes(ch.mem.dram)
        ch.run()
    finally:
        machine.Op.__init__ = orig
    per = dma_orders(ops)
    want = []
    for t in range(24):      # lines that are not zero before or after (the rest must stay zero: checked by dumping them)
        a = np.frombuffer(srams0[t][:TILE_BYTES], np.uint8).reshape(-1, 64).any(1)
        b = np.frombuffer(bytes(ch.mem.sram[t][:TILE_BYTES]), np.uint8).reshape(-1, 64).any(1)
        want.append(set(np.nonzero(a | b)[0].tolist()))
    out, dr, info = run_dma(srams0, dram0, per, want=want, rope=rope)
    sd = sum(int(np.count_nonzero(np.frombuffer(bytes(ch.mem.sram[t][:TILE_BYTES]), np.uint8) !=
                                  np.frombuffer(bytes(out[t]), np.uint8))) for t in range(24))
    dd = int(np.count_nonzero(np.frombuffer(bytes(ch.mem.dram), np.uint8) != np.frombuffer(bytes(dr), np.uint8)))
    sim_end = max(e for s, e, t, u, op in ch.log)
    moved = sum(int(np.count_nonzero(np.frombuffer(srams0[t][:TILE_BYTES], np.uint8) !=
                                     np.frombuffer(bytes(ch.mem.sram[t][:TILE_BYTES]), np.uint8))) for t in range(24))
    sim_ops = {t: [(op, e - s) for s, e, t2, u, op in ch.log if t2 == t and op in DMAOPS] for t in progs}
    return dict(case=name, sram_diff_bytes=sd, dram_diff_bytes=dd, changed_bytes=moved, sim_cycles=sim_end,
                rtl_cycles=info.get("cycles"), traps=info.get("traps", []), rtl_end=info.get("ends", {}), sim_ops=sim_ops,
                rope0=info.get("rope0"))


def _desc(td, **kv):
    if kv.get("base", 0) >> 32:           # 40-bit address: low 32 bits in base, high 8 in basehi
        b = kv.pop("base")
        kv = dict(base=b & 0xFFFFFFFF, basehi=b >> 32, **kv)
    return "\n".join(f"    li t0, {v}\n    TD.SET td{td}, t0, {k}" for k, v in kv.items()) + "\n"


def _rnd(rng, n, dt):
    """n bytes of finite values of type dt (xcrysim DMA reads and writes through FP32, so NaN codes may change)."""
    eb = fp.elem_bytes(dt)
    if fp.is_packed(dt):
        return rng.integers(0, 256, n, dtype=np.uint8).tobytes()
    return fp.to_bytes(rng.standard_normal(int(n / eb)), dt)


def dma_cases():
    DR = machine.DRAM_BASE
    RB, RS = machine.REMOTE_BASE, machine.REMOTE_STRIDE
    rng = np.random.default_rng(5)
    cases = []
    # 1: LPDDR5X -> tile 0 (FP8 64 x 64), then tile 0 -> LPDDR5X elsewhere; strided, unaligned rows
    p0 = (_desc(1, base=DR + 0x1000, rows=64, cols=64, stride=64, dt=3) + _desc(2, base=0x2000, rows=64, cols=64, stride=64, dt=3) +
          "    DMA.2D td2, td1, s=1\n" +
          _desc(3, base=0x2010, rows=40, cols=40, stride=80, dt=1) + _desc(4, base=DR + 0x20030, rows=40, cols=40, stride=88, dt=1) +
          "    DMA.2D td4, td3, s=2, w=1\n    SEM.WAIT sem2\n    wfi\n")

    def s1(ch):
        ch.mem.dram[0x1000:0x1000 + 4096] = _rnd(rng, 4096, 3)
        ch.mem.dram[0x1000:0x1000 + 4096] = _rnd(rng, 4096, 3)
    cases.append(("LPDDR5X -> SRAM -> LPDDR5X (BF16 strided, unaligned)", {0: p0}, s1))
    # 2: NOC.SEND tile 5 -> tile 17, tile 17 copies it locally after sem1; NOC.MCAST tile 2 -> tiles 2, 3, 8, 9
    p5 = (_desc(1, base=0x4000, rows=32, cols=96, stride=96, dt=3) +
          _desc(2, base=RB + 17 * RS + 0x8000, rows=32, cols=96, stride=96, dt=3) + "    NOC.SEND td2, td1, s=1\n    wfi\n")
    p17 = (_desc(1, base=0x8000, rows=32, cols=96, stride=96, dt=3) + _desc(2, base=0xC000, rows=32, cols=96, stride=128, dt=3) +
           "    DMA.2D td2, td1, s=2, w=1\n    SEM.WAIT sem2\n    wfi\n")
    p2 = (_desc(1, base=0x1000, rows=16, cols=64, stride=256, dt=0) + _desc(2, base=0x10000, rows=16, cols=64, stride=256, dt=0) +
          "    li t1, 0x30C\n    csrw xcry_mcast, t1\n    NOC.MCAST td2, td1, s=3\n    wfi\n")

    def s2(ch):
        ch.mem.sram[5][0x4000:0x4000 + 3072] = _rnd(rng, 3072, 3)
        ch.mem.sram[2][0x1000:0x1000 + 4096] = _rnd(rng, 4096, 0)
    cases.append(("NOC.SEND 5 -> 17 + local copy on sem; NOC.MCAST 2 -> {2, 3, 8, 9}", {5: p5, 17: p17, 2: p2}, s2))
    # 3: GATHER of 4 pages from LPDDR5X into tile 10, SCATTER of tile 11 rows to LPDDR5X pages
    p10 = (_desc(0, base=0x200, rows=1, cols=4, stride=16, dt=8) + _desc(1, base=DR + 0x40000, rows=8, cols=64, stride=64, dt=3) +
           _desc(2, base=0x3000, rows=4, cols=1, stride=4, dt=8) + _desc(5, base=0x6000, rows=32, cols=64, stride=64, dt=3) +
           "    DMA.GATHER td5, td1, s=1\n    SEM.WAIT sem1\n    wfi\n")
    p11 = (_desc(0, base=0x1000, rows=24, cols=32, stride=64, dt=1) + _desc(1, base=DR + 0x50000, rows=8, cols=32, stride=64, dt=1) +
           _desc(2, base=0x3000, rows=3, cols=1, stride=4, dt=8) + "    DMA.SCATTER td1, td0, s=1\n    SEM.WAIT sem1\n    wfi\n")

    def s3(ch):
        ch.mem.dram[0x40000:0x40000 + 0x8000] = _rnd(rng, 0x8000, 3)
        ch.mem.sram[10][0x3000:0x3010] = np.array([0x0, 0x2000, 0x1000, 0x6000], np.uint32).tobytes()
        ch.mem.sram[11][0x1000:0x1000 + 24 * 64] = _rnd(rng, 24 * 64, 1)
        ch.mem.sram[11][0x3000:0x300C] = np.array([0x0, 0x4000, 0x1000], np.uint32).tobytes()
    cases.append(("GATHER 4 pages LPDDR5X -> tile 10; SCATTER tile 11 -> 3 pages", {10: p10, 11: p11}, s3))
    # 4: MXFP4 block with its scale table, LPDDR5X -> tile 20, and a layout T BF16 block tile 20 -> tile 21
    p20 = (_desc(1, base=DR + 0x60000, rows=64, cols=128, stride=64, dt=5, scaleoff=0x2000) +
           _desc(2, base=0x5000, rows=64, cols=128, stride=64, dt=5, scaleoff=0x1000) + "    DMA.2D td2, td1, s=1\n" +
           _desc(3, base=0x9000, rows=48, cols=32, stride=128, dt=1, layout=1) +
           _desc(4, base=RB + 21 * RS + 0x9100, rows=48, cols=32, stride=96, dt=1, layout=1) +
           "    DMA.2D td4, td3, s=2, w=1\n    SEM.WAIT sem2\n    wfi\n")

    def s4(ch):
        e, s = fp.pack_fp4(rng.standard_normal(64 * 128).astype(np.float32), fp.MXFP4)
        ch.mem.dram[0x60000:0x60000 + len(e)] = e
        ch.mem.dram[0x62000:0x62000 + len(s)] = s
        ch.mem.sram[20][0x9000:0x9000 + 32 * 128] = _rnd(rng, 32 * 128, 1)
    cases.append(("MXFP4 + scales LPDDR5X -> tile 20; layout T BF16 tile 20 -> tile 21", {20: p20}, s4))
    # 5: bandwidth, all 24 tiles read 16 KB from LPDDR5X at once
    progs = {t: _desc(1, base=DR + t * 0x4000, rows=64, cols=256, stride=256, dt=3) +
             _desc(2, base=0x8000, rows=64, cols=256, stride=256, dt=3) + "    DMA.2D td2, td1, s=1\n    SEM.WAIT sem1\n    wfi\n"
             for t in range(24)}

    def s5(ch):
        ch.mem.dram[0:24 * 0x4000] = _rnd(rng, 24 * 0x4000, 3)
    cases.append(("24 tiles read 16 KB each from LPDDR5X at once", progs, s5))
    return cases


def dma_all():
    out = []
    for name, progs, setup in dma_cases():
        r = dma_case(name, progs, setup)
        if name.startswith("24 tiles"):
            r["sim_cycles_mesh"] = dma_case(name, progs, setup, timing=dict(noc_model="mesh"))["sim_cycles"]
        print(r, flush=True)
        out.append(r)
    return out



# ---------------------------------------------------------------- task 85: cycles of DMA.ROPE / DMA.ROPE2 (RTL vs model)
def rope_cycle_cases(chip=False):
    """Chunks of the field decode step (examples/field_decode.py, CH = 64 rows, FP8 E4M3, cos / sin table BF16 with
    R = 128): V2D = DMA.ROPE2 from LPDDR5X into KR (64 x 128) and KRAW (64 x D); V2R = DMA.ROPE of the first 128
    columns of KRAW (SRAM) into KR; plus the plain DMA.2D read of the same chunk as the reference for the read part.
    One case per run, on tile 0, so nothing else uses the mesh. Table: 256 positions (the testbench SRAM is 128 KB).
    chip = True: the read and V2D cases on all 24 tiles at once, each tile with its own chunk in LPDDR5X (the whole
    chip of the field step, where the tiles share the 8 controllers; at D = 512 the stubs hold 16 chunks, tiles
    16..23 read chunks 0..7 again)."""
    DR = machine.DRAM_BASE
    D_ = _desc
    CST, POS, KR, KRAW = 0x0000, 0x10000, 0x10400, 0x12400
    cases = []
    for D in (128, 512):
        NCH = min(24, 8 * MC_SIZE // (64 * D))     # chunks that fit the controller stubs (D = 512: 16, read twice)
        common = D_(4, base=POS, rows=1, cols=64, stride=256, dt=8) + D_(5, base=CST, rows=256, cols=128, stride=256, dt=1)
        v2d = lambda t: (D_(3, base=DR + (t % NCH) * 64 * D, rows=64, cols=D, stride=D, dt=3) + common +
               D_(0, base=KR, rows=64, cols=128, stride=128, dt=3) + D_(1, base=KRAW, rows=64, cols=D, stride=D, dt=3) +
               "    DMA.ROPE2 td0, td3, s=1\n    SEM.WAIT sem1\n    wfi\n")
        v2r = (D_(0, base=KRAW, rows=64, cols=128, stride=D, dt=3) + D_(1, base=POS, rows=1, cols=64, stride=256, dt=8) +
               D_(2, base=CST, rows=256, cols=128, stride=256, dt=1) + D_(3, base=KR, rows=64, cols=128, stride=128, dt=3) +
               "    DMA.ROPE td3, td0, s=1\n    SEM.WAIT sem1\n    wfi\n")
        rd = lambda t: (D_(0, base=DR + (t % NCH) * 64 * D, rows=64, cols=D, stride=D, dt=3) + D_(1, base=KRAW, rows=64, cols=D, stride=D, dt=3) +
              "    DMA.2D td1, td0, s=1\n    SEM.WAIT sem1\n    wfi\n")

        def setup(ch, D=D, NCH=NCH):                # bind NCH now: the loop goes on to D = 512 before setup runs
            rng = np.random.default_rng(D)
            ang = rng.uniform(0, 6.3, (256, 64))
            for t in (range(24) if chip else (0,)):
                m = ch.mem.sram[t]
                m[CST:CST + 256 * 256] = fp.to_bytes(np.concatenate([np.cos(ang), np.sin(ang)], 1).reshape(-1), 1)
                m[POS:POS + 256] = rng.integers(0, 256, 64).astype(np.uint32).tobytes()
                m[KRAW:KRAW + 64 * D] = _rnd(rng, 64 * D, 3)
                if t < NCH:
                    ch.mem.dram[t * 64 * D:(t + 1) * 64 * D] = _rnd(rng, 64 * D, 3)
        if chip:
            cases += [(f"D = {D}, 24 tiles: DMA.2D read of the chunk", "read", D, {t: rd(t) for t in range(24)}, setup),
                      (f"D = {D}, 24 tiles: V2D, DMA.ROPE2", "rope2", D, {t: v2d(t) for t in range(24)}, setup)]
            continue
        cases += [(f"D = {D}: DMA.2D read of the chunk (64 x {D} FP8, LPDDR5X -> SRAM)", "read", D, {0: rd(0)}, setup),
                  (f"D = {D}: V2D, DMA.ROPE2 (LPDDR5X -> KR 64 x 128 + KRAW 64 x {D})", "rope2", D, {0: v2d(0)}, setup),
                  (f"D = {D}: V2R, DMA.ROPE (KRAW -> KR, 64 x 128)", "rope", D, {0: v2r}, setup)]
    return cases


def rope_eq2(kind, D, L, W, dram_bw=50, sram_bw=64):
    """Terms of equation (2) of CHANGES_v0.4.5 (no setup, no hops): read, lanes, write in cycles; FP8, h = 64,
    n = 64 rows. The read is from LPDDR5X (dram_bytes_per_cycle) for read / rope2 and from SRAM for rope."""
    n, h = 64, 64
    if kind == "read":
        return dict(read=-(-64 * D // dram_bw), lanes=0, write=0)
    if kind == "rope2":
        return dict(read=-(-64 * D // dram_bw), lanes=-(-n * h // L), write=-(-(64 * 128 + 64 * D) // W))
    return dict(read=-(-64 * 128 // sram_bw), lanes=-(-n * h // L), write=-(-64 * 128 // W))


def rope_cycles_all(variants=((16, 64), (32, 128))):
    out = []
    for L, W in variants:
        tim = dict(kvrot_pairs_per_cycle=L, kvrot_write_bytes_per_cycle=W)
        for name, kind, D, progs, setup in rope_cycle_cases():
            r = dma_case(name, progs, setup, timing=tim, rev="E", rope=(L, W))
            ops = r["sim_ops"][0]
            r2 = dict(lanes=L, port=W, case=name, kind=kind, D=D, diff_bytes=r["sram_diff_bytes"] + r["dram_diff_bytes"],
                      sim=ops[0][1] if ops else None, rtl=r["rtl_end"].get(0), traps=r["traps"], eq2=rope_eq2(kind, D, L, W),
                      rtl_parts=r["rope0"])
            print(r2, flush=True)
            out.append(r2)
    return out

ROPE_MODEL_SPECS = (["rope:%d:128:%s:128:3" % (n, lw) for n in (16, 32, 64, 128) for lw in ("16:64", "32:128")] +
                    ["rope:64:128:16:64:64:3", "rope:64:128:32:128:64:3", "rope:64:128:16:64:128:1", "rope:64:128:32:128:128:1"] +
                    ["rope2:%d:128:16:64:128:3" % n for n in (16, 32, 64, 128)] +
                    ["rope2:%d:512:16:64:128:3" % n for n in (16, 32, 64)] +
                    ["rope2:64:128:32:128:128:3", "rope2:64:512:32:128:128:3"])


def rope_model_case(spec):
    """Task 85, equation (3) (results/rope_model.md): one DMA.ROPE / DMA.ROPE2 on tile 0, spec
    "kind:n:D:LANES:WB:R:dt" (kind rope = source in the tile SRAM, copy skipped when R = 128 = destination
    columns; rope2 = from LPDDR5X; n rows, D source columns, R rotated columns, dt 3 = FP8 E4M3, 1 = BF16)."""
    kind, n, D, L, W, R, xdt = spec.split(":")
    n, D, L, W, R, xdt = map(int, (n, D, L, W, R, xdt))
    eb = {3: 1, 1: 2, 0: 4}[xdt]
    DR = machine.DRAM_BASE
    CST, POS, KR, KRAW = 0x0000, 0x10000, 0x10400, 0x14400
    D_ = _desc
    pos = D_(1 if kind == "rope" else 4, base=POS, rows=1, cols=n, stride=4 * n, dt=8)
    cs = D_(2 if kind == "rope" else 5, base=CST, rows=256, cols=R, stride=256, dt=1)
    if kind == "rope":
        p = (D_(0, base=KRAW, rows=n, cols=128, stride=D * eb, dt=xdt) + pos + cs +
             D_(3, base=KR, rows=n, cols=128, stride=128 * eb, dt=xdt) + "    DMA.ROPE td3, td0, s=1\n    SEM.WAIT sem1\n    wfi\n")
    else:
        p = (D_(3, base=DR, rows=n, cols=D, stride=D * eb, dt=xdt) + pos + cs +
             D_(0, base=KR, rows=n, cols=128, stride=128 * eb, dt=xdt) + D_(1, base=KRAW, rows=n, cols=D, stride=D * eb, dt=xdt) +
             "    DMA.ROPE2 td0, td3, s=1\n    SEM.WAIT sem1\n    wfi\n")

    def setup(ch):
        rng = np.random.default_rng(n + D)
        ang = rng.uniform(0, 6.3, (256, 64))
        m = ch.mem.sram[0]
        m[CST:CST + 256 * 256] = fp.to_bytes(np.concatenate([np.cos(ang), np.sin(ang)], 1).reshape(-1), 1)
        m[POS:POS + 4 * n] = rng.integers(0, 256, n).astype(np.uint32).tobytes()
        b = _rnd(rng, n * D * eb, xdt)
        m[KRAW:KRAW + len(b)] = b
        if kind == "rope2":
            ch.mem.dram[0:len(b)] = b
    return p, setup, dict(kvrot_pairs_per_cycle=L, kvrot_write_bytes_per_cycle=W), (L, W)


def rope_model_all(specs=ROPE_MODEL_SPECS):
    """RTL against xcrysim with equation (3) (default kvrot_model) and equation (2), one case per spec."""
    out = []
    for spec in specs:
        p, setup, tim, rope = rope_model_case(spec)
        r = dma_case(spec, {0: p}, setup, timing=tim, rev="E", rope=rope)
        ch = X.Chip([X.assemble(p)] + [None] * 23, ntiles=24, dram_bytes=8 * MC_SIZE, trace=True, rev="E",
                    timing=dict(tim, kvrot_model="eq2"))
        setup(ch)
        ch.run()
        eq2 = [e - s for s, e, t, u, op in ch.log if t == 0 and op.startswith("DMA.ROPE")][0]
        ops = r["sim_ops"][0]
        r2 = dict(spec=spec, diff_bytes=r["sram_diff_bytes"] + r["dram_diff_bytes"], rtl=r["rtl_end"].get(0),
                  eq3=ops[0][1] if ops else None, eq2=eq2, rtl_parts=r["rope0"], traps=r["traps"])
        print(r2, flush=True)
        out.append(r2)
    return out

ROPE_START_SPECS = ["rope:64:128:16:64:128:3", "rope2:16:128:16:64:128:3", "rope2:64:128:16:64:128:3",
                    "rope2:128:128:16:64:128:3", "rope2:16:512:16:64:128:3", "rope2:64:512:16:64:128:3"]


def rope_start_all(specs=ROPE_START_SPECS, lat=44, bw=128, slack=8):
    """Task 85 (results/rope_start.md): only the start delay of the rotation engine, the cycle tile 0's engine
    first runs, counted from the order. DMA.ROPE from SRAM starts after the setup and the positions; DMA.ROPE2 from
    LPDDR5X after the first group of 16 rows is in the raw destination, so its start must not grow with n beyond
    the positions (4 B a row): bound 8 + ceil(4 n / 64) + [lat + ceil(16 D e / bw)] + slack. A change that makes the
    engine wait for more than the first group (or for every row) fails here."""
    out, ok = [], True
    for spec in specs:
        kind, n, D, L, W, R, xdt = spec.split(":")
        n, D, xdt = int(n), int(D), int(xdt)
        eb = {3: 1, 1: 2, 0: 4}[xdt]
        p, setup, tim, rope = rope_model_case(spec)
        r = dma_case(spec, {0: p}, setup, timing=tim, rev="E", rope=rope)
        st = r["rope0"]["start"]
        bound = 8 + math.ceil(4 * n / 64) + (lat + math.ceil(16 * D * eb / bw) if kind == "rope2" else 0) + slack
        r2 = dict(spec=spec, diff_bytes=r["sram_diff_bytes"] + r["dram_diff_bytes"], start=st, bound=bound,
                  total=r["rtl_end"].get(0), ok=0 <= st <= bound)
        ok &= r2["ok"] and r2["diff_bytes"] == 0
        print(r2, flush=True)
        out.append(r2)
    print("PASS" if ok else "FAIL")
    return out, ok

# ============================================================ 20g: vector unit
VPU_SRC = ["tb_vpu.v", "xcry_vpu.v", "xcry_drain.v", "xcry_sram.v"]


def _vspec():
    import yaml
    y = yaml.safe_load(open(os.path.join(HERE, "..", "xcry.yaml")))
    return {d["name"]: (d["funct3"], d["funct7"]) for d in y["instructions"] if d["name"].startswith("V")}


def vpu_capture(src, setup, rev="D"):
    """Run src on xcrysim tile 0; returns (chip, initial SRAM, rows [op, f3, f7, rd, rs1, rs2, xs1, xs2, fs1, td,
    result kind, result bits, cycles])."""
    spec = _vspec()
    rows = []
    orig = machine.Chip._exec_sync

    def ex(self, tl, ins, f):
        op = ins.op
        if op not in spec:
            return orig(self, tl, ins, f)
        f3, f7 = spec[op]
        rd, rs1, rs2 = f.get("rd", 0), f.get("rs1", 0), f.get("rs2", 0)
        xs1 = tl.xr(rs1) & 0xFFFFFFFF
        xs2 = tl.xr(rs2) & 0xFFFFFFFF
        fr = rs2 if op.endswith(".F") or op == "VHIST" else rs1
        fs1 = int(np.float32(tl.f[fr]).view(np.uint32))
        td = td_word(tl.td[rs1]) if op in ("VLD", "VST", "VQUANT.NV4", "VCMPRS") else 0
        if op == "VHIST":       # task 85 (rev E): offset f[rs2] (fs1), scale f[rs2+1] (xs2)
            xs2 = int(np.float32(tl.f[rs2 + 1]).view(np.uint32))
        if op == "VCMPRS":      # task 85 (rev E): position x[rd] (xs1), base x[rs2] (xs2)
            xs1 = tl.xr(rd) & 0xFFFFFFFF
        c = orig(self, tl, ins, f)
        kind, res = 0, 0
        if op in ("VREDMAX", "VREDSUM"):
            kind, res = 2, int(np.float32(tl.f[rd]).view(np.uint32))
        elif op in ("VSETVL", "VREDARGMAX", "VCMPRS"):
            kind, res = 1, tl.xr(rd) & 0xFFFFFFFF
        rows.append([op, f3, f7, rd, rs1, rs2, xs1, xs2, fs1, td, kind, res, c])
        return c
    machine.Chip._exec_sync = ex
    try:
        ch = X.Chip([X.assemble(src)], trace=False, rev=rev)
        setup(ch)
        img = bytes(ch.mem.sram[0])
        ch.run()
    finally:
        machine.Chip._exec_sync = orig
    return ch, img, rows


def run_vpu(img, rows, nlines=512):
    cmd = runner("tb_vpu", VPU_SRC, dict(NINS=max(64, len(rows)), LINES=nlines))
    d = tempfile.mkdtemp()
    write_img(os.path.join(d, "mem.hex"), img, nlines)
    with open(os.path.join(d, "ins.hex"), "w") as f:
        for r in rows:
            op, f3, f7, rd, rs1, rs2, xs1, xs2, fs1, td = r[:10]
            f.write(f"{(f3 << 22) | (f7 << 15) | (rd << 10) | (rs1 << 5) | rs2:032x}\n")
            f.write(f"{(xs1 << 64) | (xs2 << 32) | fs1:032x}\n{td:032x}\n")
    p = subprocess.run(cmd + [f"+NINS={len(rows)}", f"+LINES={nlines}"], cwd=d, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(p.stdout[-2000:] + p.stderr[-2000:])
    res = {}
    for ln in p.stdout.splitlines():
        q = ln.split()
        if q and q[0] == "R":
            res[int(q[1])] = (int(q[2]), int(q[3]), int(q[4].replace("x", "0"), 16), int(q[5]), int(q[6]))
    vr = []
    for ln in open(os.path.join(d, "vreg.hex")).read().split():
        b = bytes.fromhex(ln.replace("x", "0"))[::-1]
        vr.append(np.frombuffer(b, np.float32))
    return read_img(os.path.join(d, "out.hex")), np.array(vr), res


def _rel(a, b):
    a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
    ok = np.isfinite(a) & np.isfinite(b)
    d = np.abs(a - b)[ok] / np.maximum(np.abs(a[ok]), 1e-30)
    exact = (np.asarray(a, np.float32).view(np.uint32) == np.asarray(b, np.float32).view(np.uint32)) | (np.isnan(a) & np.isnan(b))
    return float(d.max()) if d.size else 0.0, int((~exact).sum())


def vpu_case():
    """One program that uses every VPU instruction; compares v0..v31, the x / f results and the SRAM image."""
    rng = np.random.default_rng(7)
    A, B, O = 0x1000, 0x2000, 0x3000

    def td(n, **kv):
        out = ""
        for k, v in kv.items():
            out += f"    li t0, {v}\n    TD.SET td{n}, t0, {k}\n"
        return out
    src = (td(0, base=A, rows=4, cols=64, stride=256, dt=0) +
           "    li t1, 0\n    VLD v1, td0, t1\n    li t1, 64\n    VLD v2, td0, t1\n    li t1, 128\n    VLD v3, td0, t1\n"
           "    VADD v4, v1, v2\n    VSUB v5, v1, v2\n    VMUL v6, v1, v2\n    VMUL v7, v1, v3\n    VFMA v7, v2, v3\n"
           "    VMAX v8, v1, v2\n    VMIN v9, v1, v2\n    VCMPLT v10, v1, v2\n    VCMPEQ v11, v1, v1\n"
           "    fli f1, 1.5\n    VADD.F v12, v1, f1\n    VSUB.F v13, v1, f1\n    VABS v13, v13\n    VMUL.F v14, v1, f1\n    VFMA.F v14, v2, f1\n"
           "    VEXP v15, v3\n    VMUL v16, v1, v1\n    VRSQRT v16, v16\n    VRCP v17, v2\n    VSILU v18, v3\n    VGELU v19, v3\n"
           "    VCMPLT v0, v1, v2\n    VSEL v20, v1, v2\n    VQRES v21, v1\n"
           "    VREDMAX f2, v1\n    VREDSUM f3, v1\n    VREDARGMAX t2, v2\n"
           "    li t0, 37\n    VSETVL t3, t0\n    VREDSUM f4, v2\n    VREDMAX f5, v2\n    VREDARGMAX t4, v1\n"
           "    li t0, 5\n    VSETVL t3, t0\n    VREDSUM f6, v3\n    li t0, 100\n    VSETVL t3, t0\n"
           "    VBCAST v22, f3\n    fli f7, -1e30\n    VBCAST v24, f7\n    VBCAST v25, f0\n"
           "    li t1, 0\n    VTOPK v24, v1, t1\n    li t1, 64\n    VTOPK v24, v2, t1\n    li t1, 128\n    VTOPK v24, v3, t1\n" +
           # other element types and layout T
           td(1, base=B, rows=1, cols=64, stride=128, dt=1) + "    li t1, 0\n    VLD v26, td1, t1\n" +
           td(1, base=B + 0x100, dt=3) + "    VLD v27, td1, t1\n" +
           td(1, base=B + 0x200, dt=2) + "    VLD v28, td1, t1\n" +
           td(1, base=B + 0x300, dt=4) + "    VLD v29, td1, t1\n" +
           td(1, base=B + 0x400, dt=7) + "    VLD v30, td1, t1\n" +
           td(2, base=A, rows=64, cols=4, stride=256, dt=0, layout=1) + "    li t1, 8\n    VLD v31, td2, t1\n" +
           # stores
           td(3, base=O, rows=2, cols=64, stride=256, dt=0) + "    li t1, 0\n    VST v4, td3, t1\n    li t1, 64\n    VST v19, td3, t1\n" +
           td(3, base=O + 0x200, rows=4, cols=64, stride=128, dt=1) + "    li t1, 0\n    VST v7, td3, t1\n    li t1, 64\n    VST v14, td3, t1\n" +
           td(3, base=O + 0x400, rows=4, cols=64, stride=64, dt=3) + "    li t1, 0\n    VST v6, td3, t1\n    li t1, 64\n    VST v21, td3, t1\n" +
           td(4, base=O + 0x600, rows=32, cols=8, stride=96, dt=0, layout=1) + "    li t1, 16\n    VST v5, td4, t1\n" +
           "    li t0, 13\n    VSETVL t3, t0\n    li t1, 3\n    VST v1, td3, t1\n    li t0, 64\n    VSETVL t3, t0\n" +
           td(5, base=O + 0x1000, rows=2, cols=128, stride=64, dt=6, scaleoff=0x100) +
           "    li t1, 0\n    VQUANT.NV4 v1, td5, t1\n    li t1, 64\n    VQUANT.NV4 v3, td5, t1\n    li t1, 128\n    VQUANT.NV4 v17, td5, t1\n"
           "    wfi\n")

    def setup(ch):
        m = ch.mem.sram[0]
        a = (rng.standard_normal((4, 64)) * np.array([[1], [1], [4], [1]])).astype(np.float32)
        a[1, 5] = a[0, 5]; a[1, 9] = a[1, 30] = a[1].max() + 1          # ties: compare equal, argmax first
        m[A:A + 1024] = a.tobytes()
        v = rng.standard_normal(64).astype(np.float32) * 3
        m[B:B + 128] = fp.quantize(v, fp.BF16).tobytes()
        m[B + 0x100:B + 0x140] = fp.quantize(v * 50, fp.FP8E4M3).tobytes()
        m[B + 0x200:B + 0x280] = fp.quantize(v * 1e-5, fp.FP16).tobytes()
        m[B + 0x300:B + 0x340] = fp.quantize(v, fp.FP8E5M2).tobytes()
        m[B + 0x400:B + 0x440] = fp.quantize(v * 30, fp.INT8).tobytes()
    ch, img, rows = vpu_capture(src, setup)
    out, vr, res = run_vpu(img, rows)
    sim_v = ch.tiles[0].v
    rep = dict(instructions=len(rows))
    regs = {}
    for k in range(32):
        rel, nd = _rel(sim_v[k], vr[k])
        if nd:
            ab = float(np.nanmax(np.abs(sim_v[k].astype(np.float64) - vr[k])))
            regs[f"v{k}"] = dict(lanes=nd, max_rel=rel, max_abs=ab)
    rep["vreg_diffs"] = regs
    bad = []
    for i, r in enumerate(rows):
        g = res.get(i)
        if g is None:
            bad.append((i, r[0], "no result"))
            continue
        if g[4]:
            bad.append((i, r[0], f"trap {g[4]}"))
        if r[10] and g[2] != r[11]:
            bad.append((i, r[0], f"sim {r[11]:08x} rtl {g[2]:08x}"))
    rep["scalar_diffs"] = bad
    sb = np.frombuffer(bytes(ch.mem.sram[0][:512 * 64]), np.uint8)
    rb = np.frombuffer(out[:512 * 64], np.uint8)
    rep["sram_diff_bytes"] = int(np.count_nonzero(sb != rb))
    rep["sram_diff_lines"] = sorted({hex(x // 64 * 64) for x in np.nonzero(sb != rb)[0].tolist()})
    rep["sram_changed_bytes"] = int(np.count_nonzero(sb != np.frombuffer(img[:512 * 64], np.uint8)))
    rep["sim_cycles"] = sum(r[12] for r in rows)
    rep["rtl_cycles"] = sum(g[3] for g in res.values())
    return rep


def vpu_case_e(seed=11):
    """Task 85 (rev E, Xcry_Zsparse): VHIST and VCMPRS, xcrysim vs RTL: v registers, x results and the SRAM image
    (the U32 index tables). Data with -0, NaN, +-inf, values below the first and past the last bin."""
    rng = np.random.default_rng(seed)
    A, T = 0x1000, 0x2000

    def td(n, **kv):
        return "".join(f"    li t0, {v}\n    TD.SET td{n}, t0, {k}\n" for k, v in kv.items())
    src = (td(0, base=A, rows=4, cols=64, stride=256, dt=0) + td(1, base=T, rows=4, cols=64, stride=256, dt=8) +
           "    li t1, 0\n    VLD v1, td0, t1\n    li t1, 64\n    VLD v2, td0, t1\n    li t1, 128\n    VLD v3, td0, t1\n"
           "    li t1, 192\n    VLD v0, td0, t1\n"
           "    VBCAST v10, f0\n    VBCAST v11, f0\n    fli f4, -2.0\n    fli f5, 12.0\n"
           "    VHIST v10, v1, f4\n    VHIST v10, v2, f4\n    fli f6, 0.5\n    fli f7, 100.0\n    VHIST v11, v3, f6\n"
           "    li s1, 0\n    li s2, 1000\n    VCMPRS s1, td1, s2\n    VCMPLT v0, v1, v2\n    li s2, 2000\n    VCMPRS s1, td1, s2\n"
           "    li t0, 37\n    VSETVL t3, t0\n    VHIST v11, v1, f4\n    VCMPRS s1, td1, s2\n"
           "    li t0, 64\n    VSETVL t3, t0\n    VCMPEQ v0, v1, v1\n    VCMPRS s1, td1, s2\n"
           "    VBCAST v0, f0\n    li s4, 256\n    VCMPRS s4, td1, s2\n    wfi\n")

    def setup(ch):
        m = ch.mem.sram[0]
        a = (rng.standard_normal((4, 64)) * np.array([[1.5], [3], [0.3], [1]])).astype(np.float32)
        a[0, :6] = [np.nan, np.inf, -np.inf, -0.0, 0.0, 1e30]
        a[1, :4] = [-2.0, -2.0 + 1 / 12, 3.25, 1e-40]
        a[3] = rng.integers(0, 2, 64).astype(np.float32)        # mask for VCMPRS: 0, 1, -0, NaN
        a[3, :4] = [-0.0, np.nan, 0.0, 1.0]
        m[A:A + 1024] = a.tobytes()
    ch, img, rows = vpu_capture(src, setup, rev="E")
    # RANGE: the VCMPRS with the full mask again from position 250 (63 indices do not fit 256 entries). xcrysim
    # stops on the trap, so the row is added for the RTL only: trap 02 expected, nothing written (SRAM compared).
    ic = [i for i, r in enumerate(rows) if r[0] == "VCMPRS"][3]
    rows.insert(ic + 1, rows[ic][:6] + [250] + rows[ic][7:10] + [0, 0, 0])
    out, vr, res = run_vpu(img, rows)
    sim_v = ch.tiles[0].v
    rep = dict(case="VHIST + VCMPRS (rev E)", instructions=len(rows), vreg_diffs={})
    for k in range(32):
        rel, nd = _rel(sim_v[k], vr[k])
        if nd:
            rep["vreg_diffs"][f"v{k}"] = dict(lanes=nd, max_rel=rel)
    bad, traps = [], []
    for i, r in enumerate(rows):
        g = res.get(i)
        if g is None:
            bad.append((i, r[0], "no result")); continue
        if g[4]:
            traps.append((i, r[0], g[4]))
        if i == ic + 1:
            if g[4] != 2:
                bad.append((i, r[0], f"RANGE expected, trap {g[4]}"))
            continue
        if r[10] and g[2] != r[11]:
            bad.append((i, r[0], f"sim {r[11]:08x} rtl {g[2]:08x}"))
    rep["scalar_diffs"], rep["rtl_traps"] = bad, traps
    sb = np.frombuffer(bytes(ch.mem.sram[0][:512 * 64]), np.uint8)
    rb = np.frombuffer(out[:512 * 64], np.uint8)
    rep["sram_diff_bytes"] = int(np.count_nonzero(sb != rb))
    rep["sram_changed_bytes"] = int(np.count_nonzero(sb != np.frombuffer(img[:512 * 64], np.uint8)))
    rep["sim_cycles"] = sum(r[12] for r in rows)
    rep["rtl_cycles"] = sum(g[3] for g in res.values())
    return rep


# ============================================================ 20h: STU.GDN
STU_SRC = ["tb_stu.v", "xcry_stu.v", "xcry_vpu.v", "xcry_drain.v", "xcry_sram.v"]


def stu_case(T=8, dv=128, dk=128, sdt=fp.FP16, odt=fp.FP32, seed=3, two=False, vec=False, gdt=fp.FP32):
    """STU.GDN of one head (as examples/gdn_v03.s): xcrysim vs RTL, state and output.
    Task 85: vec = STU.GDN.V (rev E), g rows [a (dk), b (dk), c (dv)] of type gdt."""
    rng = np.random.default_rng(seed)
    a = dict(S=0x0, K=0x10000, V=0x12000, Q=0x14000, O=0x16000, G=0x1A000)
    eb = {fp.FP32: 4, fp.BF16: 2, fp.FP16: 2}
    gn = "STU.GDN.V" if vec else "STU.GDN"
    src = f"    {gn} td0, td5, s=1\n" + (f"    {gn} td0, td5, w=1, s=2\n    SEM.WAIT sem2\n" if two else "    SEM.WAIT sem1\n") + "    wfi\n"

    def setup(ch):
        S0 = rng.standard_normal((dv, dk)) * 0.05
        k = rng.standard_normal((T, dk)); k /= np.linalg.norm(k, axis=1, keepdims=True)
        v = rng.standard_normal((T, dv)); q = rng.standard_normal((T, dk)) / np.sqrt(dk)
        al = rng.uniform(0.85, 0.999, T); be = rng.uniform(0.1, 0.9, T)
        m = ch.mem.sram[0]
        put = lambda ad, x, dt, st: [m.__setitem__(slice(ad + r * st, ad + r * st + x.shape[1] * eb[dt]),
                                                    fp.quantize(x[r].astype(np.float32), dt).tobytes()) for r in range(x.shape[0])]
        put(a["S"], S0, sdt, dk * eb[sdt])
        for nm, x in (("K", k), ("V", v), ("Q", q)):
            put(a[nm], x, fp.BF16, 256)
        if vec:     # per-channel gates: a near 1, b and c in (0.1, 0.9)
            G = np.concatenate([rng.uniform(0.85, 0.999, (T, dk)), rng.uniform(0.1, 0.9, (T, dk)),
                                rng.uniform(0.1, 0.9, (T, dv))], 1)
            put(a["G"], G, gdt, (2 * dk + dv) * eb[gdt])
        else:
            put(a["G"], np.stack([al, be], 1), fp.FP32, 8)
        t = ch.tiles[0]
        t.td[0] = machine.Desc(a["S"], dv, dk, dk * eb[sdt], sdt)
        t.td[1] = machine.Desc(a["K"], T, dk, 256, fp.BF16)
        t.td[2] = machine.Desc(a["V"], T, dv, 256, fp.BF16)
        t.td[3] = machine.Desc(a["Q"], T, dk, 256, fp.BF16)
        t.td[4] = machine.Desc(a["O"], T, dv, dv * eb[odt], odt)
        t.td[5] = (machine.Desc(a["G"], T, 2 * dk + dv, (2 * dk + dv) * eb[gdt], gdt) if vec else
                   machine.Desc(a["G"], T, 2, 8, fp.FP32))
    ch, img, ops = capture(src, setup, trace=True, rev="E" if vec else "D")
    rows = []
    for o in ops:
        if o.unit != "STU":
            continue
        tds = o.snap["gdn"] + [o.snap["rs2"]]
        rows.append([(int(vec) << 9) | (o.w << 5) | o.s] + [td_word(d) for d in tds])
    nl = (0x1A000 + T * (2 * dk + dv) * 4 + 63) // 64 if vec else 0x1B000 // 64
    cmd = runner("tb_stu", STU_SRC, dict(NORD=4, LINES=4096))
    d = tempfile.mkdtemp()
    write_img(os.path.join(d, "mem.hex"), img, nl)
    with open(os.path.join(d, "ord.hex"), "w") as f:
        for r in rows:
            f.write("\n".join(f"{x:032x}" for x in r) + "\n")
    p = subprocess.run(cmd + [f"+NORD={len(rows)}", f"+LINES={nl}"], cwd=d, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(p.stdout[-2000:] + p.stderr[-2000:])
    cyc = [int(x.split()[1]) for x in p.stdout.splitlines() if x.startswith("CYCLES")]
    traps = [x for x in p.stdout.splitlines() if x.startswith("TRAP")]
    out = read_img(os.path.join(d, "out.hex"))
    sim = bytes(ch.mem.sram[0][:nl * 64])
    globals()["_stu_last"] = (sim, out, img)
    rep = dict(case=f"{gn} T={T} S {dv}x{dk} {fp.NAMES[sdt]} O {fp.NAMES[odt]}" + (" x2 orders" if two else "") +
               (f" g {fp.NAMES[gdt]}" if vec else ""),
               traps=traps, sim_cycles=max(e for s, e, t, u, op in ch.log), rtl_cycles=cyc[0] if cyc else None)
    for nm, ad, n, dt in (("S", a["S"], dv * dk, sdt), ("O", a["O"], T * dv, odt)):
        x = np.frombuffer(sim[ad:ad + n * eb[dt]], fp._NP[dt]).astype(np.float64)
        y = np.frombuffer(out[ad:ad + n * eb[dt]], fp._NP[dt]).astype(np.float64)
        rep[nm + "_max_rel"] = float(np.max(np.abs(x - y)) / np.max(np.abs(x)))
        rep[nm + "_diff_elems"] = int(np.count_nonzero(x != y))
    rep["other_diff_bytes"] = int(sum(1 for i0 in range(len(sim)) if sim[i0] != out[i0]
                                      and not (a["S"] <= i0 < a["S"] + dv * dk * eb[sdt]) and not (a["O"] <= i0 < a["O"] + T * dv * eb[odt])))
    return rep


def stu_all():
    for kw in (dict(), dict(T=4, dv=64, dk=128, sdt=fp.FP32, odt=fp.BF16), dict(T=4, dv=96, dk=64, odt=fp.FP16, two=True)):
        print(stu_case(**kw), flush=True)


def unit_e_all():
    """Task 85: rev E unit cases: VHIST / VCMPRS on the VPU (RANGE trap on the RTL side only), STU.GDN.V with FP32,
    FP16 and BF16 gates."""
    print(vpu_case_e(), flush=True)
    for kw in (dict(vec=True), dict(T=4, dv=64, dk=128, vec=True, gdt=fp.FP16), dict(T=4, dv=64, dk=128, vec=True, gdt=fp.BF16),
               dict(T=4, dv=96, dk=64, odt=fp.FP16, two=True, vec=True)):
        print(stu_case(**kw), flush=True)


# ============================================================ 20i / 20j / 20k: tile core and chip top
CHIP_SRC = ["tb_chip.v", "xcry_chip.v", "xcry_tile.v", "xcry_core.v", "xcry_dec.v", "xcry_mxu.v", "xcry_mx.v", "xcry_pe.v", "fp32.v",
            "xcry_drain.v", "xcry_sram.v", "xcry_dma.v", "xcry_rope.v", "xcry_nif.v", "xcry_noc.v", "xcry_mc_stub.v", "xcry_vpu.v",
            "xcry_stu.v", "xcry_mbist.v", "xcry_dft.v", "xcry_afifo.v"]
CHIP_DEPTH = 256                     # lines per bank in simulation: 512 KB per tile


def _td_prologue(tds):
    out = ""
    for n, d in sorted(tds.items()):
        for fld, v in (("base", d.base & 0xFFFFFFFF), ("basehi", d.base >> 32), ("rows", d.rows), ("cols", d.cols),
                       ("stride", d.stride), ("dt", d.dt), ("layout", d.layout), ("scaleoff", d.scaleoff & 0xFFFFFF)):
            out += f"    li x31, {v}\n    TD.SET td{n}, x31, {fld}\n"
    return out + "    li x31, 0\n" if out else ""


FPGA_SRC = ["tb_fpga.v", "xcry_fpga_top.v", "xcry_mc_axi.v"] + CHIP_SRC[1:]
FPGA_TILES = (0, 1, 6, 7)            # the 4 tiles of xcry_fpga_top (20l)


def chip_case(name, progs, setup, consts=None, regs=None, maxc=200000, tds=None, fpga=False, rev="D", traps=False):
    """progs: {tile: source}; regs: {tile: {x register: value}} set by a prologue of li instructions (the host's
    job in xcrysim). Runs xcrysim (24 tiles) and the RTL chip from the same machine code; compares every tile's
    SRAM and LPDDR5X. Task 85: rev = xcrysim revision ("E" also builds the RTL with REV = 1); traps = xcrysim
    stops a tile on an exception (Chip(traps=True)) and the report lists both sides' trap codes."""
    import xcry_enc
    from xcrysim import asm
    srcs = {}
    for t, s in progs.items():
        pro = _td_prologue((tds or {}).get(t, {}))
        pro += "".join(f"    li x{r}, {v}\n" for r, v in sorted((regs or {}).get(t, {}).items()))
        srcs[t] = pro + s
    asmd = {t: X.assemble(s, consts or {}) for t, s in srcs.items()}
    ch = X.Chip([asmd.get(t) for t in range(24)], ntiles=24, dram_bytes=8 * MC_SIZE, trace=True, rev=rev, traps=traps)
    setup(ch)
    srams0 = [bytes(s) for s in ch.mem.sram]
    dram0 = bytes(ch.mem.dram)
    ch.run()
    tb = CHIP_DEPTH * 32 * 64
    want = []
    for t in range(24):
        a = np.frombuffer(srams0[t][:tb], np.uint8).reshape(-1, 64).any(1)
        b = np.frombuffer(bytes(ch.mem.sram[t][:tb]), np.uint8).reshape(-1, 64).any(1)
        want.append(np.nonzero(a | b)[0].tolist())
    full = sum(1 << t for t in progs)
    if fpga:
        assert set(progs) <= set(FPGA_TILES), "the FPGA build has tiles 0, 1, 6, 7"
        # MX0 only where a program runs (simulation speed; the build has MX0 on tiles 0 and 1)
        cmd = runner("tb_fpga", FPGA_SRC, dict(DEPTH=CHIP_DEPTH, DSIZE=8 * MC_SIZE, MXM=full & 0x003))
    else:
        cmd = runner("tb_chip", CHIP_SRC, dict(FULL=full, DEPTH=CHIP_DEPTH, MCSIZE=MC_SIZE, **({"REV": 1} if rev != "D" else {}),
                                                **({"MCA": 1} if os.environ.get("XCRY_MC_ASYNC") else {})))   # P-019
    d = tempfile.mkdtemp()
    nprog = 0
    with open(os.path.join(d, "prog.hex"), "w") as f:
        for t, p in asmd.items():
            words, _ = xcry_enc.encode(p[0] if isinstance(p, tuple) else p)
            for k, w in enumerate(words):
                f.write(f"{t:02x}{k:06x}{w:08x}\n"); nprog += 1
    ninit = 0
    with open(os.path.join(d, "init.hex"), "w") as f:
        for t in range(24):
            img = srams0[t][:tb]
            for ln in range(tb // 64):
                if any(img[ln * 64:(ln + 1) * 64]):
                    f.write(f"{t:02x}{ln:06x}" + img[ln * 64:(ln + 1) * 64][::-1].hex() + "\n"); ninit += 1
    dump = [(t << 24) | ln for t in range(24) for ln in want[t]]
    with open(os.path.join(d, "dump.hex"), "w") as f:
        f.write("\n".join(f"{x:08x}" for x in dump) + "\n")
    mc = [bytearray(MC_SIZE) for _ in range(8)]
    for o in range(0, min(len(dram0), 8 * MC_SIZE), 256):
        k, la = (o >> 8) & 7, ((o >> 11) << 8)
        mc[k][la:la + 256] = dram0[o:o + 256]
    for k in range(8):
        with open(os.path.join(d, f"mc{k}.hex"), "w") as f:
            f.write("\n".join(f"{b:02x}" for b in mc[k]) + "\n")
    with open(os.path.join(d, "dram.hex"), "w") as f:     # FPGA: one linear AXI memory, AXI address = offset
        f.write("\n".join(f"{b:02x}" for b in dram0[:8 * MC_SIZE]) + "\n")
    r = subprocess.run(cmd + [f"+NPROG={nprog}", f"+NINIT={ninit}", f"+NDUMP={len(dump)}", f"+RUN={full:x}",
                              f"+MAXC={maxc}"], cwd=d, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stdout[-2000:] + r.stderr[-2000:])
    globals()["_chip_stdout"] = r.stdout
    globals()["_chip_diff"] = []
    cyc = [int(x.split()[1]) for x in r.stdout.splitlines() if x.startswith("CYCLES")]
    notes = [x for x in r.stdout.splitlines() if x.startswith(("TRAP", "NOT HALTED"))]
    lines = open(os.path.join(d, "out.hex")).read().split()
    sd = 0
    for x, ln in zip(dump, lines):
        t, l = x >> 24, x & 0xFFFFFF
        got = bytes.fromhex(ln.translate(str.maketrans("xXzZ", "0000")))[::-1]
        exp = bytes(ch.mem.sram[t][l * 64:(l + 1) * 64])
        nd = sum(1 for a_, b_ in zip(got, exp) if a_ != b_)
        if nd:
            globals().setdefault("_chip_diff", []).append((t, hex(l * 64), got.hex(), exp.hex()))
        sd += nd
    dr = bytearray(8 * MC_SIZE)
    if fpga:                                            # one linear AXI memory
        vals = [int(v.replace("x", "0"), 16) for v in open(os.path.join(d, "dram_out.hex")).read().splitlines()
                if v.strip() and not v.startswith("//")]
        dr[:len(vals)] = bytes(vals[:8 * MC_SIZE])
    for k in ([] if fpga else range(8)):
        vals = [int(v.replace("x", "0"), 16) for v in open(os.path.join(d, f"mc{k}_out.hex")).read().splitlines()
                if v.strip() and not v.startswith("//")]
        b = bytes(vals)
        for la in range(0, MC_SIZE, 256):
            o = ((la >> 8) << 11) | (k << 8)
            dr[o:o + 256] = b[la:la + 256]
    dd = int(np.count_nonzero(np.frombuffer(bytes(ch.mem.dram), np.uint8) != np.frombuffer(bytes(dr), np.uint8)))
    changed = sum(int(np.count_nonzero(np.frombuffer(srams0[t][:tb], np.uint8) !=
                                       np.frombuffer(bytes(ch.mem.sram[t][:tb]), np.uint8))) for t in range(24))
    rep = dict(case=name, sram_diff_bytes=sd, dram_diff_bytes=dd, sram_changed_bytes=changed,
               sim_cycles=ch.t, rtl_cycles=cyc[0] if cyc else None, notes=notes)
    if traps:
        rep["sim_traps"] = sorted((r["tile"], r["code"]) for r in ch.trap_log)
        rep["rtl_traps"] = sorted({(int(x.split()[1]), int(x.split()[2], 16)) for x in r.stdout.splitlines()
                                   if x.startswith("TRAPCODE")})
    return rep


def chip_cases():
    out = []
    # 1: core only: integer, memory, branches, FP, CSR, TD.LD + VPU
    s1 = """
    li t0, 0x1000
    li t1, 7
    li t2, -3
    mul t3, t1, t2
    sw t3, 0(t0)
    div t4, t3, t1
    sw t4, 4(t0)
    rem t5, t3, t1
    sw t5, 8(t0)
    sub s2, t1, t2
    slli s2, s2, 3
    sw s2, 12(t0)
    li s3, 0
    li s4, 10
loop:
    addi s3, s3, 3
    addi s4, s4, -1
    bnez s4, loop
    sw s3, 16(t0)
    lw s5, 0(t0)
    srai s5, s5, 1
    sw s5, 20(t0)
    fli f1, 1.5
    fli f2, -0.25
    fmul.s f3, f1, f2
    fadd.s f4, f3, f1
    fdiv.s f5, f1, f2
    fsw f3, 32(t0)
    fsw f4, 36(t0)
    fsw f5, 40(t0)
    flt.s s6, f3, f1
    sw s6, 44(t0)
    fcvt.w.s s7, f5
    sw s7, 48(t0)
    fcvt.s.w f6, t3
    fsw f6, 52(t0)
    li s8, 0x30C
    csrw xcry_mcast, s8
    csrr s9, xcry_mcast
    sw s9, 56(t0)
    li t0, 0x2000
    TD.LD td0, t0
    li t1, 0
    VLD v1, td0, t1
    VMUL v2, v1, v1
    VREDSUM f7, v1
    VBCAST v3, f7
    VADD v4, v2, v3
    li t0, 0x3000
    TD.SET td1, t0, base
    VST v4, td1, t1
    wfi
"""
    def su1(ch):
        m = ch.mem.sram[0]
        d = (0x2400 | (1 << 40) | (64 << 56) | (256 << 72) | (0 << 96))
        m[0x2000:0x2010] = d.to_bytes(16, "little")
        m[0x2400:0x2500] = (np.random.default_rng(1).standard_normal(64).astype(np.float32)).tobytes()
        ch.tiles[0].td[1].dt = 0
    # td1 of the RTL starts at 0 too: set the rest by TD.SET in the program
    s1 = s1.replace("    TD.SET td1, t0, base\n", "    TD.SET td1, t0, base\n    li t2, 1\n    TD.SET td1, t2, rows\n    li t2, 64\n    TD.SET td1, t2, cols\n    li t2, 256\n    TD.SET td1, t2, stride\n")
    out.append(("core + VPU: integer, memory, branches, FP, CSR, TD.LD, VLD / VST", {0: s1}, su1, {}, {}, {}))
    # 2: matmul_v03.s (DMA from LPDDR5X, MX0 double buffer, ST with SiLU to BF16)
    M, K, N = 128, 128, 128
    rng = np.random.default_rng(11)
    Am = fp.round_to(rng.standard_normal((M, K)), fp.FP8E4M3)
    Wm = fp.round_to(rng.standard_normal((K, N)) * 0.1, fp.FP8E4M3)

    def su2(ch):
        ch.mem.put(0, fp.to_bytes(Am.reshape(-1), fp.FP8E4M3), 0)
        ch.mem.put(machine.DRAM_BASE, fp.to_bytes(Wm.reshape(-1), fp.FP8E4M3), 0)
    src = open(os.path.join(HERE, "..", "examples", "matmul_v03.s")).read()
    out.append(("examples/matmul_v03.s 128 x 128 x 128 (DMA, MX0, SiLU, BF16)", {0: src}, su2, dict(M=M, K=K, N=N),
                {0: {10: 0, 11: 0, 12: 0x20000, 13: 0x10000, 14: 0x11000}}, {}))
    # 3: gdn_v03.s (STU.GDN, T = 8, 128 x 128, as run_examples.ex_gdn)
    T, D = 8, 128
    g = np.random.default_rng(12)
    S0 = fp.round_to(g.standard_normal((D, D)) * 0.05, fp.FP16)
    kk = g.standard_normal((T, D)); kk /= np.linalg.norm(kk, axis=1, keepdims=True)
    kk = fp.round_to(kk, fp.BF16); vv = fp.round_to(g.standard_normal((T, D)), fp.BF16)
    qq = fp.round_to(g.standard_normal((T, D)) / np.sqrt(D), fp.BF16)
    ga = np.stack([g.uniform(0.85, 0.999, T), g.uniform(0.1, 0.9, T)], 1).astype(np.float32)
    a = dict(S=0x0, K=0x10000, V=0x12000, Q=0x14000, O=0x16000, G=0x18200)

    def su3(ch):
        for nm, arr, dt in (("S", S0, fp.FP16), ("K", kk, fp.BF16), ("V", vv, fp.BF16), ("Q", qq, fp.BF16), ("G", ga, fp.FP32)):
            ch.mem.put(a[nm], fp.to_bytes(arr.reshape(-1), dt), 0)
        t = ch.tiles[0]
    Dd = machine.Desc
    tds3 = {0: Dd(a["S"], D, D, D * 2, fp.FP16), 1: Dd(a["K"], T, D, D * 2, fp.BF16), 2: Dd(a["V"], T, D, D * 2, fp.BF16),
            3: Dd(a["Q"], T, D, D * 2, fp.BF16), 4: Dd(a["O"], T, D, D * 4, fp.FP32), 5: Dd(a["G"], T, 2, 8, fp.FP32)}
    out.append(("examples/gdn_v03.s T = 8, 128 x 128 (STU.GDN)", {0: open(os.path.join(HERE, "..", "examples", "gdn_v03.s")).read()},
                su3, {}, {}, {0: tds3}))
    # 4: attn_decode_v03.s (GATHER of K / V pages from LPDDR5X, MX0 with online softmax, RSCALE, NORM)
    G, D, L, P = 8, 64, 128, 16
    nch, npage = L // 64, L // P
    A = dict(Q=0x0000, KTAB=0x1000, VTAB=0x1100, BUFK=0x2000, BUFV=0x3000, SBUF=0x4000, PBUF=0x5000,
             OBUF=0x6000, OACC=0x7000, MROW=0x8000, LROW=0x8100, AROW=0x8200, OUT=0x9000,
             KPOOL=0x0, VPOOL=0x20000, G=G, D=D, NCH=nch, STAT=0xA000)
    g = np.random.default_rng(13)
    Q = fp.round_to(g.standard_normal((G, D)), fp.FP8E4M3)
    Kc = fp.round_to(g.standard_normal((L, D)), fp.FP8E4M3)
    Vc = fp.round_to(g.standard_normal((L, D)), fp.FP8E4M3)
    slots = g.permutation(64)[:npage]

    def su4(ch):
        for p in range(npage):
            ch.mem.put(machine.DRAM_BASE + A["KPOOL"] + int(slots[p]) * P * D, fp.to_bytes(Kc[p * P:(p + 1) * P].reshape(-1), fp.FP8E4M3), 0)
            ch.mem.put(machine.DRAM_BASE + A["VPOOL"] + int(slots[p]) * P * D, fp.to_bytes(Vc[p * P:(p + 1) * P].reshape(-1), fp.FP8E4M3), 0)
        ch.mem.put(A["KTAB"], fp.to_bytes((slots * P * D).astype(np.float32), fp.U32), 0)
        ch.mem.put(A["VTAB"], fp.to_bytes((slots * P * D).astype(np.float32), fp.U32), 0)
        ch.mem.put(A["Q"], fp.to_bytes(Q.reshape(-1), fp.FP8E4M3), 0)
        ch.mem.put(A["MROW"], fp.to_bytes(np.full(G, -np.inf, np.float32), fp.FP32), 0)
        st = np.zeros((G, 4), np.float32); st[:, 0] = -np.inf
        ch.mem.put(A["STAT"], fp.to_bytes(st.reshape(-1), fp.FP32), 0)
    out.append(("examples/attn_decode_v03.s G = 8, d = 64, 128 tokens (GATHER, OSM, RSCALE, NORM)",
                {0: open(os.path.join(HERE, "..", "examples", "attn_decode_v03.s")).read()}, su4, A, {}, {}))
    # 5: two tiles: tile 5 sends a block to tile 17 with NOC.SEND; tile 17 waits, adds it to its own data with the
    # VPU and writes the sum to LPDDR5X
    out.append(two_tile_case(5, 17))
    # 6: random integer / FP program on the core (every register stored at the end)
    out.append(("random core program, 400 instructions (RV32IM + F subset)", {0: random_core_prog(400, seed=21)},
                lambda ch: None, {}, {}, {}))
    # 7 (task 68): examples/gdn.s, the synchronous STU ops (STU.LD, SCALE, DELTA, QRY, ST), T = 4, 128 x 128
    T7, D7 = 4, 128
    g = np.random.default_rng(17)
    S7 = fp.round_to(g.standard_normal((D7, D7)) * 0.05, fp.FP16)
    k7 = g.standard_normal((T7, D7)); k7 /= np.linalg.norm(k7, axis=1, keepdims=True)
    k7 = fp.round_to(k7, fp.BF16); v7 = fp.round_to(g.standard_normal((T7, D7)), fp.BF16)
    q7 = fp.round_to(g.standard_normal((T7, D7)) / np.sqrt(D7), fp.BF16)
    al7 = g.uniform(0.85, 0.999, T7).astype(np.float32); be7 = g.uniform(0.1, 0.9, T7).astype(np.float32)
    a7 = dict(S=0x0, K=0x10000, V=0x12000, Q=0x14000, O=0x16000, AL=0x18200, BE=0x18300)

    def su7(ch):
        for nm, arr, dt in (("S", S7, fp.FP16), ("K", k7, fp.BF16), ("V", v7, fp.BF16), ("Q", q7, fp.BF16),
                            ("AL", al7, fp.FP32), ("BE", be7, fp.FP32)):
            ch.mem.put(a7[nm], fp.to_bytes(arr.reshape(-1), dt), 0)
    tds7 = {0: Dd(a7["S"], D7, D7, D7 * 2, fp.FP16), 1: Dd(a7["K"], 1, D7, D7 * 2, fp.BF16),
            2: Dd(a7["V"], 1, D7, D7 * 2, fp.BF16), 3: Dd(a7["Q"], 1, D7, D7 * 2, fp.BF16),
            4: Dd(a7["O"], 1, D7, D7 * 4, fp.FP32)}
    out.append(("examples/gdn.s T = 4, 128 x 128 (STU.LD / SCALE / DELTA / QRY / ST, task 68)",
                {0: open(os.path.join(HERE, "..", "examples", "gdn.s")).read()}, su7, dict(T=T7, D=D7),
                {0: {14: a7["AL"], 15: a7["BE"]}}, {0: tds7}))
    # 8 (task 68): BAR on tiles 2, 9, 20 (twice: the barrier is reusable), SEM.SIGNAL.R 2 -> 9, STU.RANK1
    out.append(bar_case(2, 9, 20))
    return out


def bar_case(a, b, c):
    """Three tiles meet at BAR twice. Tile a loops longest before the first BAR; after it, a signals sem5 of tile b
    (SEM.SIGNAL.R), b waits for it, and every tile stores a marker; tile c also runs STU.RANK1 on a small state."""
    m = (1 << a) | (1 << b) | (1 << c)
    def body(n, extra):
        return (f"    li s1, {m}\n    li t2, {n}\nspin:\n    addi t2, t2, -1\n    bnez t2, spin\n    li t1, 1\n"
                f"    sw t1, 0x100(zero)\n    BAR s1\n" + extra + "    li t1, 2\n    sw t1, 0x104(zero)\n    BAR s1\n"
                "    li t1, 3\n    sw t1, 0x108(zero)\n    wfi\n")
    pa = body(40, f"    li t3, {b}\n    SEM.SIGNAL.R sem5, t3\n")
    pb = body(5, "    SEM.WAIT sem5\n")
    rk = (_desc(0, base=0x1000, rows=4, cols=8, stride=32, dt=0) + _desc(1, base=0x1100, rows=1, cols=4, stride=16, dt=0) +
          _desc(2, base=0x1200, rows=1, cols=8, stride=32, dt=0) + "    li t1, 0x1300\n    flw f3, 0(t1)\n"
          "    STU.LD td0\n    STU.RANK1 f3, td1, td2\n    STU.SCALE f3\n    STU.ST td0\n")
    pc = body(1, rk)
    g = np.random.default_rng(18)

    def su(ch):
        sr = ch.mem.sram[c]
        sr[0x1000:0x1080] = g.standard_normal(32).astype(np.float32).tobytes()
        sr[0x1100:0x1110] = g.standard_normal(4).astype(np.float32).tobytes()
        sr[0x1200:0x1220] = g.standard_normal(8).astype(np.float32).tobytes()
        sr[0x1300:0x1304] = np.float32(0.75).tobytes()
    return (f"BAR x2 on tiles {a}, {b}, {c}, SEM.SIGNAL.R {a} -> {b}, STU.RANK1 / SCALE (task 68)", {a: pa, b: pb, c: pc},
            su, {}, {}, {})


def two_tile_case(a, b):
    """Tile a sends a 4 x 64 FP32 block to tile b with NOC.SEND; tile b waits on sem3, adds it to its own block with
    the VPU and writes the sum to LPDDR5X by DMA."""
    RB, RS = machine.REMOTE_BASE, machine.REMOTE_STRIDE
    pa = (_desc(1, base=0x4000, rows=4, cols=64, stride=256, dt=0) +
          _desc(2, base=RB + b * RS + 0x8000, rows=4, cols=64, stride=256, dt=0) + "    NOC.SEND td2, td1, s=3\n    wfi\n")
    pb = ("    SEM.WAIT sem3\n" + _desc(1, base=0x8000, rows=4, cols=64, stride=256, dt=0) +
          _desc(2, base=0x9000, rows=4, cols=64, stride=256, dt=0) +
          "    li t1, 0\n    li t2, 4\nrow:\n    VLD v1, td1, t1\n    VLD v2, td2, t1\n    VADD v3, v1, v2\n    VST v3, td2, t1\n"
          "    addi t1, t1, 64\n    addi t2, t2, -1\n    bnez t2, row\n" +
          _desc(3, base=machine.DRAM_BASE + 0x3000, rows=4, cols=64, stride=256, dt=0) +
          "    DMA.2D td3, td2, s=1\n    SEM.WAIT sem1\n    wfi\n")
    g = np.random.default_rng(14)

    def su(ch):
        ch.mem.sram[a][0x4000:0x4400] = g.standard_normal(256).astype(np.float32).tobytes()
        ch.mem.sram[b][0x9000:0x9400] = g.standard_normal(256).astype(np.float32).tobytes()
    return (f"two tiles: NOC.SEND {a} -> {b}, semaphore, VPU add, DMA to LPDDR5X", {a: pa, b: pb}, su, {}, {}, {})


def fpga_all():
    """20l: the 4-tile FPGA top (AXI4 memory ports on a behavioural AXI memory, host through AXI4-Lite) against
    xcrysim: matmul on tile 0 (weights spread over all 8 memory ports), two tiles 1 -> 6 across the mesh, and the
    core + VPU case on tile 0."""
    cs = chip_cases()
    res = []
    for name, progs, setup, consts, regs, tds in (cs[1], two_tile_case(1, 6), cs[0]):
        r = chip_case("FPGA: " + name, progs, setup, consts, regs, tds=tds, fpga=True)
        print(r, flush=True)
        res.append(r)
    return res


def random_core_prog(n, seed=0):
    """Random straight-line code with forward branches over RV32IM and the F subset; ends by storing x1..x30 and
    f0..f15 at 0x1000 (x31 is the encoder's scratch register for fli)."""
    g = np.random.default_rng(seed)
    regs = [f"x{i}" for i in range(1, 31)]
    L = ["    li x1, 0x1000"] + [f"    li {r}, {int(g.integers(-2**31, 2**31))}" for r in regs[1:]]
    L += [f"    fli f{i}, {float(np.float32(g.standard_normal() * 10.0 ** int(g.integers(-3, 4))))!r}" for i in range(16)]
    rr = ["add", "sub", "mul", "and", "or", "xor", "sll", "srl", "sra", "slt", "sltu", "div", "divu", "rem", "remu"]
    ii = ["addi", "andi", "ori", "xori", "slli", "srli", "srai", "slti"]
    ff = ["fadd.s", "fsub.s", "fmul.s", "fdiv.s", "fmax.s", "fmin.s"]
    lab = 0
    for k in range(n):
        u = g.random()
        d = regs[1 + int(g.integers(0, 29))]                   # never x1 (the store base)
        a, b = regs[int(g.integers(0, 30))], regs[int(g.integers(0, 30))]
        if u < 0.45:
            L.append(f"    {rr[int(g.integers(0, len(rr)))]} {d}, {a}, {b}")
        elif u < 0.7:
            op = ii[int(g.integers(0, len(ii)))]
            im = int(g.integers(0, 32)) if op in ("slli", "srli", "srai") else int(g.integers(-2048, 2048))
            L.append(f"    {op} {d}, {a}, {im}")
        elif u < 0.85:
            fd, fa, fb = (f"f{int(g.integers(0, 16))}" for _ in range(3))
            L.append(f"    {ff[int(g.integers(0, len(ff)))]} {fd}, {fa}, {fb}")
        elif u < 0.9:
            fa, fb = (f"f{int(g.integers(0, 16))}" for _ in range(2))
            L.append(f"    {['flt.s', 'fle.s', 'feq.s'][int(g.integers(0, 3))]} {d}, {fa}, {fb}")
        elif u < 0.95:
            br = ["beq", "bne", "blt", "bge", "bltu", "bgeu"][int(g.integers(0, 6))]
            L.append(f"    {br} {a}, {b}, L{lab}")
            L.append(f"    addi {d}, {d}, 1")
            L.append(f"L{lab}:")
            lab += 1
        else:
            off = 4 * int(g.integers(64, 128))
            L.append(f"    sw {a}, {off}(x1)")
            L.append(f"    lw {d}, {off}(x1)")
    L += [f"    sw {r}, {4 * i}(x1)" for i, r in enumerate(regs)]
    L += [f"    fsw f{i}, {128 + 4 * i}(x1)" for i in range(16)]
    L.append("    wfi")
    return "\n".join(L) + "\n"


def chip_cases_e():
    """Task 85: rev E instructions on the RTL chip (REV = 1) against xcrysim(rev="E"): DMA.ROPE, DMA.ROPE2 (two
    passes when td_dst.cols > R, E4M3 with an unaligned destination), VCMPRS -> DMA.GATHER with a row-index table,
    DMA.SCATTER with a row-index table, STU.DSCALE. Each tile runs one case (6 tiles in one chip run)."""
    DR = machine.DRAM_BASE
    rng = np.random.default_rng(85)
    D = _desc
    progs = {}
    # tile 0: DMA.ROPE BF16, 8 rows x 128, R = 64 (cos / sin BF16, 16 positions)
    progs[0] = (D(0, base=0x1000, rows=8, cols=128, stride=256, dt=1) + D(1, base=0x2000, rows=1, cols=8, stride=32, dt=8) +
                D(2, base=0x3000, rows=16, cols=64, stride=128, dt=1) + D(3, base=0x4000, rows=8, cols=128, stride=256, dt=1) +
                "    DMA.ROPE td3, td0, s=1\n    SEM.WAIT sem1\n    wfi\n")
    # tile 1: DMA.ROPE2 FP32, source 8 x 96, R = 32 (FP32 table), td_dst 8 x 64 (> R: second pass), raw 8 x 96
    progs[1] = (D(0, base=0x1000, rows=8, cols=96, stride=384, dt=0) + D(1, base=0x2000, rows=8, cols=1, stride=4, dt=8) +
                D(2, base=0x3000, rows=16, cols=32, stride=128, dt=0) + D(3, base=0x5000, rows=8, cols=64, stride=256, dt=0) +
                D(4, base=0x7000, rows=8, cols=96, stride=384, dt=0) + "    DMA.ROPE2 td3, td0, s=1\n    SEM.WAIT sem1\n    wfi\n")
    # tile 2: DMA.ROPE2 E4M3, 16 x 64, R = 64 = td_dst.cols, destination rows at an unaligned base and stride 80
    progs[2] = (D(0, base=0x1000, rows=16, cols=64, stride=64, dt=3) + D(1, base=0x2000, rows=1, cols=16, stride=64, dt=8) +
                D(2, base=0x3000, rows=32, cols=64, stride=128, dt=1) + D(3, base=0x5010, rows=16, cols=64, stride=80, dt=3) +
                D(4, base=0x7000, rows=16, cols=64, stride=64, dt=3) + "    DMA.ROPE2 td3, td0, s=1\n    SEM.WAIT sem1\n    wfi\n")
    # tile 3: VCMPRS writes the row indices of the v0 lanes that are set, DMA.GATHER takes them (layout bit1) from LPDDR5X
    progs[3] = (D(5, base=0x1000, rows=1, cols=64, stride=256, dt=0) + D(1, base=0x2000, rows=1, cols=64, stride=256, dt=8, layout=2) +
                D(0, base=DR + 0x40000, rows=1, cols=64, stride=128, dt=1) + D(2, base=0x8000, rows=64, cols=64, stride=128, dt=1) +
                "    li t1, 0\n    VLD v0, td5, t1\n    li s1, 0\n    li s2, 0\n    VCMPRS s1, td1, s2\n"
                "    TD.SET td1, s1, cols\n    TD.SET td2, s1, rows\n    DMA.GATHER td2, td0, s=1\n    SEM.WAIT sem1\n    wfi\n")
    # tile 4: DMA.SCATTER of 4 rows to LPDDR5X rows 5, 0, 9, 2 (table of row indices)
    progs[4] = (D(0, base=0x1000, rows=4, cols=64, stride=128, dt=1) + D(1, base=DR + 0x50000, rows=1, cols=64, stride=128, dt=1) +
                D(2, base=0x3000, rows=1, cols=4, stride=16, dt=8, layout=2) + "    DMA.SCATTER td1, td0, s=1\n    SEM.WAIT sem1\n    wfi\n")
    # tile 5: STU.LD of a 32 x 64 FP32 state, STU.DSCALE by a (negative and zero gates too), STU.ST as FP16
    progs[5] = (D(0, base=0x1000, rows=32, cols=64, stride=256, dt=0) + D(1, base=0x4000, rows=1, cols=64, stride=256, dt=0) +
                D(2, base=0x6000, rows=32, cols=64, stride=128, dt=2) + "    STU.LD td0\n    STU.DSCALE td1\n    STU.ST td2\n    wfi\n")

    def setup(ch):
        m = [ch.mem.sram[t] for t in range(6)]
        ang = rng.uniform(0, 6.3, (32, 32))
        cs = np.concatenate([np.cos(ang), np.sin(ang)], 1)
        m[0][0x1000:0x1000 + 8 * 256] = _rnd(rng, 8 * 256, 1)
        m[0][0x2000:0x2020] = rng.integers(0, 16, 8).astype(np.uint32).tobytes()
        for r in range(16):
            m[0][0x3000 + r * 128:0x3000 + r * 128 + 128] = fp.to_bytes(cs[r], 1)
        m[1][0x1000:0x1000 + 8 * 384] = _rnd(rng, 8 * 384, 0)
        m[1][0x2000:0x2020] = rng.integers(0, 16, 8).astype(np.uint32).tobytes()
        c16 = np.concatenate([np.cos(ang[:, :16]), np.sin(ang[:, :16])], 1)
        for r in range(16):
            m[1][0x3000 + r * 128:0x3000 + r * 128 + 128] = fp.to_bytes(c16[r], 0)
        m[2][0x1000:0x1000 + 16 * 64] = _rnd(rng, 16 * 64, 3)
        m[2][0x2000:0x2040] = rng.integers(0, 32, 16).astype(np.uint32).tobytes()
        for r in range(32):
            m[2][0x3000 + r * 128:0x3000 + r * 128 + 128] = fp.to_bytes(cs[r], 1)
        mask = rng.integers(0, 2, 64).astype(np.float32)
        mask[:3] = [1, 0, 1]
        m[3][0x1000:0x1100] = mask.tobytes()
        ch.mem.dram[0x40000:0x40000 + 64 * 128] = _rnd(rng, 64 * 128, 1)
        m[4][0x1000:0x1000 + 4 * 128] = _rnd(rng, 4 * 128, 1)
        m[4][0x3000:0x3010] = np.array([5, 0, 9, 2], np.uint32).tobytes()
        m[5][0x1000:0x1000 + 32 * 256] = fp.to_bytes(rng.standard_normal(32 * 64) * 0.5, 0)
        a = rng.uniform(-1.2, 1.2, 64)
        a[:2] = [0.0, -1.0]
        m[5][0x4000:0x4100] = fp.to_bytes(a, 0)
    return [("rev E: ROPE BF16, ROPE2 FP32 (2 passes) and E4M3, VCMPRS -> GATHER and SCATTER by row index, DSCALE",
             progs, setup)]


def chip_traps_e():
    """Task 85: exceptions of the rev E instructions. Rev D (REV = 0): each new instruction traps ILLEGAL (01), and so
    does a GATHER table with layout bit1. Rev E: DMA.ROPE with a position past the table traps RANGE (02) and writes
    nothing; an odd R traps SHAPE (05). One tile per run (the testbench stops at the first trap)."""
    D = _desc
    rope = (D(0, base=0x1000, rows=4, cols=64, stride=128, dt=1) + D(1, base=0x2000, rows=1, cols=4, stride=16, dt=8) +
            D(2, base=0x3000, rows=8, cols=32, stride=64, dt=1) + D(3, base=0x4000, rows=4, cols=64, stride=128, dt=1))
    def su(pos):
        def f(ch):
            m = ch.mem.sram[0]
            m[0x1000:0x1200] = fp.to_bytes(np.linspace(-1, 1, 256), 1)
            m[0x2000:0x2010] = np.array(pos, np.uint32).tobytes()
            m[0x3000:0x3200] = fp.to_bytes(np.linspace(0, 1, 256), 1)
        return f
    ok = su([0, 7, 3, 1])
    cases = [
        ("rev D: DMA.ROPE -> ILLEGAL", "D", rope + "    DMA.ROPE td3, td0, s=1\n    SEM.WAIT sem1\n    wfi\n", ok, (0, 1)),
        ("rev D: DMA.ROPE2 -> ILLEGAL", "D", rope + D(4, base=0x6000, rows=4, cols=64, stride=128, dt=1) +
         "    DMA.ROPE2 td3, td0, s=1\n    SEM.WAIT sem1\n    wfi\n", ok, (0, 1)),
        ("rev D: VHIST -> ILLEGAL", "D", "    fli f4, 0.0\n    fli f5, 1.0\n    VHIST v1, v2, f4\n    wfi\n", ok, (0, 1)),
        ("rev D: VCMPRS -> ILLEGAL", "D", D(1, base=0x2000, rows=1, cols=64, stride=256, dt=8) +
         "    li s1, 0\n    li s2, 0\n    VCMPRS s1, td1, s2\n    wfi\n", ok, (0, 1)),
        ("rev D: STU.DSCALE -> ILLEGAL", "D", D(0, base=0x1000, rows=4, cols=64, stride=256, dt=0) +
         D(1, base=0x2000, rows=1, cols=64, stride=256, dt=0) + "    STU.LD td0\n    STU.DSCALE td1\n    wfi\n", ok, (0, 1)),
        ("rev D: GATHER, table layout bit1 -> ILLEGAL", "D", D(0, base=0x1000, rows=1, cols=64, stride=128, dt=1) +
         D(1, base=0x2000, rows=1, cols=4, stride=16, dt=8, layout=2) + D(2, base=0x4000, rows=4, cols=64, stride=128, dt=1) +
         "    DMA.GATHER td2, td0, s=1\n    SEM.WAIT sem1\n    wfi\n", su([0, 1, 2, 3]), (0, 1)),
        ("rev E: DMA.ROPE position 8 of 8 -> RANGE, nothing written", "E",
         rope + "    DMA.ROPE td3, td0, s=1\n    SEM.WAIT sem1\n    wfi\n", su([0, 8, 3, 1]), (0, 2)),
        ("rev E: DMA.ROPE R = 31 -> SHAPE", "E", rope + "    li t0, 31\n    TD.SET td2, t0, cols\n"
         "    DMA.ROPE td3, td0, s=1\n    SEM.WAIT sem1\n    wfi\n", ok, (0, 5)),
    ]
    return cases


def chip_e_all():
    res = []
    for name, progs, setup in chip_cases_e():
        r = chip_case(name, progs, setup, rev="E")
        print(r, flush=True)
        res.append(r)
    for name, rev, src, setup, want in chip_traps_e():
        r = chip_case(name, {0: src}, setup, rev=rev, traps=True, maxc=20000)
        r["want_trap"] = want
        print(r, flush=True)
        res.append(r)
    return res


def chip_all(which=None):
    res = []
    for k, (name, progs, setup, consts, regs, tds) in enumerate(chip_cases()):
        if which is not None and k not in which:
            continue
        r = chip_case(name, progs, setup, consts, regs, tds=tds)
        print(r, flush=True)
        res.append(r)
    return res


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "mxu"
    {"mxu": mxu_all, "noc": noc_all, "dma": dma_all, "vpu": lambda: print(vpu_case()), "stu": stu_all, "unit_e": unit_e_all, "rope_cyc": rope_cycles_all, "rope_model": rope_model_all, "rope_start": rope_start_all, "chip": chip_all, "chip_e": chip_e_all, "fpga": fpga_all}[what]()
