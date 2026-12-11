"""Co-simulation of the 0.3.7 RTL units against xcrysim (task 20b and later units).

A test is a short Xcry program for tile 0. xcrysim runs it (trace on); every asynchronous order it issues is
captured with its descriptors as xcrysim snapshots them at issue. The RTL testbench gets the same SRAM image and
the same orders, runs them through the unit and dumps the SRAM, which is compared with xcrysim byte for byte
over the regions the program writes. Cycle counts are reported next to xcrysim's.

    python3 cosim_units.py mxu        # 20b MX unit tests
"""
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


def capture(src, setup, trace=True, timing=None):
    """Run src on xcrysim tile 0 after setup(chip); returns (chip, initial SRAM image, issued orders)."""
    ops = []
    orig = machine.Op.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        ops.append(self)
    machine.Op.__init__ = init
    try:
        ch = X.Chip([X.assemble(src)], trace=trace, timing=timing)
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
DMA_SRC = ["tb_dma.v", "xcry_dma.v", "xcry_nif.v", "xcry_noc.v", "xcry_mc_stub.v", "xcry_sram.v"]
DMAOPS = {"DMA.2D": 0, "DMA.GATHER": 1, "DMA.SCATTER": 2, "NOC.SEND": 4, "NOC.MCAST": 5}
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
        per[o.tile].append([head, td_word(S["rs1"]), td_word(S["rs2"]), td_word(tab)])
    for t in per:
        assert len(per[t]) <= NORD
        if per[t]:
            per[t][0][0] |= len(per[t]) << 96
    return per


def run_dma(srams, dram, per, ntiles=24, NORD=16, lat=0, want=None):
    """srams: initial images per tile, dram: initial LPDDR5X bytes, want: per tile the lines to dump (default all).
    Returns (final srams, final dram, info)."""
    cmd = runner("tb_dma", DMA_SRC, dict(NORD=NORD, LAT=lat))
    d = tempfile.mkdtemp()
    init, dump = [], []
    for t in range(ntiles):
        img = srams[t][:TILE_BYTES]
        for ln in range(TILE_BYTES // 64):
            if want is None or ln in want[t]:
                dump.append((t << 24) | ln)
            if any(img[ln * 64:(ln + 1) * 64]):
                init.append((t, ln, img[ln * 64:(ln + 1) * 64]))
    with open(os.path.join(d, "init.hex"), "w") as f:
        for t, ln, b in init:
            f.write(f"{t:02x}{ln:06x}" + b[::-1].hex() + "\n")
    with open(os.path.join(d, "dump.hex"), "w") as f:
        f.write("\n".join(f"{x:08x}" for x in dump) + "\n")
    with open(os.path.join(d, "ord.hex"), "w") as f:
        for t in range(ntiles):
            lst = per.get(t, [])
            for i in range(NORD):
                row = lst[i] if i < len(lst) else [0, 0, 0, 0]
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


def dma_case(name, progs, setup, timing=None):
    """progs: {tile: source}; runs xcrysim (24 tiles) and the RTL; compares all tile SRAM and LPDDR5X."""
    ops = []
    orig = machine.Op.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        ops.append(self)
    machine.Op.__init__ = init
    try:
        ch = X.Chip([X.assemble(progs[t]) if t in progs else None for t in range(24)], ntiles=24,
                    dram_bytes=8 * MC_SIZE, trace=True, timing=timing)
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
    out, dr, info = run_dma(srams0, dram0, per, want=want)
    sd = sum(int(np.count_nonzero(np.frombuffer(bytes(ch.mem.sram[t][:TILE_BYTES]), np.uint8) !=
                                  np.frombuffer(bytes(out[t]), np.uint8))) for t in range(24))
    dd = int(np.count_nonzero(np.frombuffer(bytes(ch.mem.dram), np.uint8) != np.frombuffer(bytes(dr), np.uint8)))
    sim_end = max(e for s, e, t, u, op in ch.log)
    moved = sum(int(np.count_nonzero(np.frombuffer(srams0[t][:TILE_BYTES], np.uint8) !=
                                     np.frombuffer(bytes(ch.mem.sram[t][:TILE_BYTES]), np.uint8))) for t in range(24))
    return dict(case=name, sram_diff_bytes=sd, dram_diff_bytes=dd, changed_bytes=moved, sim_cycles=sim_end,
                rtl_cycles=info.get("cycles"), traps=info.get("traps", []))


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


# ============================================================ 20g: vector unit
VPU_SRC = ["tb_vpu.v", "xcry_vpu.v", "xcry_drain.v", "xcry_sram.v"]


def _vspec():
    import yaml
    y = yaml.safe_load(open(os.path.join(HERE, "..", "xcry.yaml")))
    return {d["name"]: (d["funct3"], d["funct7"]) for d in y["instructions"] if d["name"].startswith("V")}


def vpu_capture(src, setup):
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
        fr = rs2 if op.endswith(".F") else rs1
        fs1 = int(np.float32(tl.f[fr]).view(np.uint32))
        td = td_word(tl.td[rs1]) if op in ("VLD", "VST", "VQUANT.NV4") else 0
        c = orig(self, tl, ins, f)
        kind, res = 0, 0
        if op in ("VREDMAX", "VREDSUM"):
            kind, res = 2, int(np.float32(tl.f[rd]).view(np.uint32))
        elif op in ("VSETVL", "VREDARGMAX"):
            kind, res = 1, tl.xr(rd) & 0xFFFFFFFF
        rows.append([op, f3, f7, rd, rs1, rs2, xs1, xs2, fs1, td, kind, res, c])
        return c
    machine.Chip._exec_sync = ex
    try:
        ch = X.Chip([X.assemble(src)], trace=False)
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
           "    fli f1, 1.5\n    VADD.F v12, v1, f1\n    VSUB.F v13, v1, f1\n    VMUL.F v14, v1, f1\n    VFMA.F v14, v2, f1\n"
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


# ============================================================ 20h: STU.GDN
STU_SRC = ["tb_stu.v", "xcry_stu.v", "xcry_vpu.v", "xcry_drain.v", "xcry_sram.v"]


def stu_case(T=8, dv=128, dk=128, sdt=fp.FP16, odt=fp.FP32, seed=3, two=False):
    """STU.GDN of one head (as examples/gdn_v03.s): xcrysim vs RTL, state and output."""
    rng = np.random.default_rng(seed)
    a = dict(S=0x0, K=0x10000, V=0x12000, Q=0x14000, O=0x16000, G=0x1A000)
    eb = {fp.FP32: 4, fp.BF16: 2, fp.FP16: 2}
    src = "    STU.GDN td0, td5, s=1\n" + ("    STU.GDN td0, td5, w=1, s=2\n    SEM.WAIT sem2\n" if two else "    SEM.WAIT sem1\n") + "    wfi\n"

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
        put(a["G"], np.stack([al, be], 1), fp.FP32, 8)
        t = ch.tiles[0]
        t.td[0] = machine.Desc(a["S"], dv, dk, dk * eb[sdt], sdt)
        t.td[1] = machine.Desc(a["K"], T, dk, 256, fp.BF16)
        t.td[2] = machine.Desc(a["V"], T, dv, 256, fp.BF16)
        t.td[3] = machine.Desc(a["Q"], T, dk, 256, fp.BF16)
        t.td[4] = machine.Desc(a["O"], T, dv, dv * eb[odt], odt)
        t.td[5] = machine.Desc(a["G"], T, 2, 8, fp.FP32)
    ch, img, ops = capture(src, setup, trace=True)
    rows = []
    for o in ops:
        if o.unit != "STU":
            continue
        tds = o.snap["gdn"] + [o.snap["rs2"]]
        rows.append([(o.w << 5) | o.s] + [td_word(d) for d in tds])
    nl = 0x1B000 // 64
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
    globals()["_stu_last"] = (sim, out)
    rep = dict(case=f"GDN T={T} S {dv}x{dk} {fp.NAMES[sdt]} O {fp.NAMES[odt]}" + (" x2 orders" if two else ""),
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


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "mxu"
    {"mxu": mxu_all, "noc": noc_all, "dma": dma_all, "vpu": lambda: print(vpu_case()), "stu": stu_all}[what]()
