"""Co-simulation of the MX RTL (xcry_mx.v, Icarus Verilog) against xcrysim, Xcry 0.3.2 / 0.3.6.

0.3.6 (task 20c): check_fp4() runs MXFP4 x MXFP4 at twice the FP8 rate (D-011, mx_fp4_x2): a 128 x 64 weight
block (stored N x K, scale blocks along K, D-013) and M x 128 activations in one MX.MMZ, on the D-010 cell
(BF16=0, FP4X2=2). check_fp4n() keeps the 0.3.5 layout variant (FP4X2=1) against the exact product.

run_rtl() builds and runs the testbench for N x N arrays; check_fp8() and check_bf16() run the same
MX.LDW / MX.SWAP / MX.MMZ / MX.ST sequence on xcrysim (N = 64) and compare values and the MX.MM
latency taken from the xcrysim trace.
"""
import os
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import xcrysim as X  # noqa: E402
from xcrysim import fp  # noqa: E402

SRC = ["tb_mx.v", "xcry_mx.v", "xcry_pe.v", "fp32.v", "xcry_drain.v"]  # 0.3.7: xcry_fmul_rn for RSCALE
_built = {}


def build(N, bf16=1, fp4x2=0):
    key = (N, bf16, fp4x2)
    if key not in _built:
        out = os.path.join(tempfile.gettempdir(), f"xcry_mx_{N}_{bf16}_{fp4x2}.vvp")
        subprocess.run(["iverilog", "-g2012", "-o", out, f"-Ptb.N={N}", f"-Ptb.BF16={bf16}", f"-Ptb.FP4X2={fp4x2}"] +
                       [os.path.join(HERE, s) for s in SRC], check=True)
        _built[key] = out
    return _built[key]


def bits(x, dt):
    b = fp.to_bytes(np.asarray(x, np.float32).reshape(-1), dt)
    if dt == fp.BF16:
        return np.frombuffer(b, np.uint16)
    return np.frombuffer(b, np.uint8).astype(np.uint16)


def run_rtl(W, A, mode_bf16, N, off=0, acc=0):
    dt = fp.BF16 if mode_bf16 else fp.FP8E4M3
    M = A.shape[0]
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "w.hex"), "w") as f:
        f.write("\n".join(f"{v:04x}" for v in bits(W, dt)))
    with open(os.path.join(d, "a.hex"), "w") as f:
        f.write("\n".join(f"{v:04x}" for v in bits(A, dt)))
    r = subprocess.run(["vvp", "-n", build(N), f"+M={M}", f"+MODE={int(mode_bf16)}", f"+OFF={off}", f"+ACC={acc}"],
                       cwd=d, capture_output=True, text=True, check=True)
    lat = int([ln for ln in r.stdout.splitlines() if ln.startswith("LAT")][0].split()[1])
    raw = np.array([int(x, 16) for x in open(os.path.join(d, "out.hex")).read().split()], np.uint32)
    return raw.view(np.float32).reshape(M, N), lat


def run_sim(W, A, mode_bf16):
    """Same sequence on xcrysim: returns (result, MX.MMZ duration from the trace)."""
    dt = fp.BF16 if mode_bf16 else fp.FP8E4M3
    M = A.shape[0]
    src = []
    for td, base, rows, cols, stride, d_ in ((0, 0x0, 64, 64, 128 if mode_bf16 else 64, dt),
                                             (1, 0x4000, M, 64, 128 if mode_bf16 else 64, dt),
                                             (2, 0x10000, M, 64, 256, fp.FP32)):
        for k, v in (("base", base), ("rows", rows), ("cols", cols), ("stride", stride), ("dt", d_)):
            src += [f"li t0, {v}", f"TD.SET td{td}, t0, {k}"]
    src += ["MX0.LDW td0", "MX0.SWAP", "MX0.MMZ acc0, td1", "MX0.ST td2, acc0", "FENCE.ACC", "wfi"]
    ch = X.Chip([X.assemble("\n".join("    " + s for s in src) + "\n")], trace=True)
    ch.mem.put(0x0, fp.to_bytes(np.asarray(W, np.float32).reshape(-1), dt))
    ch.mem.put(0x4000, fp.to_bytes(np.asarray(A, np.float32).reshape(-1), dt))
    ch.run()
    out = fp.from_bytes(ch.mem.get(0x10000, M * 64 * 4), fp.FP32, M * 64).reshape(M, 64)
    mm = [(s, e) for s, e, t, u, op in ch.log if op.endswith("MMZ")][0]
    return out, mm[1] - mm[0]


def data(M, mode_bf16, seed=1, N=64):
    rng = np.random.default_rng(seed)
    dt = fp.BF16 if mode_bf16 else fp.FP8E4M3
    W = fp.round_to(rng.standard_normal((N, N)) * 0.5, dt)
    A = fp.round_to(rng.standard_normal((M, N)), dt)
    return W, A


def check(M=64, mode_bf16=False, seed=1):
    W, A = data(M, mode_bf16, seed)
    r, lat = run_rtl(W, A, mode_bf16, 64)
    s, dur = run_sim(W, A, mode_bf16)
    ref = A.astype(np.float64) @ W.astype(np.float64)
    return dict(M=M, bf16=mode_bf16, rtl_vs_sim=float(np.max(np.abs(r - s)) / np.max(np.abs(s))),
                rtl_vs_exact=float(np.max(np.abs(r - ref)) / np.max(np.abs(ref))),
                sim_vs_exact=float(np.max(np.abs(s - ref)) / np.max(np.abs(ref))),
                rtl_latency=lat, sim_mm_cycles=dur)


# ---------------- 0.3.6 (task 20c): MXFP4 x MXFP4, two products per cell
def _codes(x, dt=fp.MXFP4):
    """(E2M1 codes R x C, E8M0 scale bytes R x C/32) of a matrix, as xcrysim packs it (row-major blocks)."""
    R, C = x.shape
    e, s = fp.pack_fp4(np.asarray(x, np.float32).reshape(-1), dt)
    b = np.frombuffer(e, np.uint8)
    codes = np.empty(b.size * 2, np.uint8)
    codes[0::2], codes[1::2] = b & 0xF, b >> 4
    return codes.reshape(R, C), np.frombuffer(s, np.uint8).reshape(R, C // fp.BLOCK[dt])


def run_rtl_fp4(W, A, N=64, off=0, acc=0):
    """W: 2N x N, A: M x 2N (floats, quantized to MXFP4 here). Returns (RTL result M x N, MM latency)."""
    M = A.shape[0]
    cw, sw = _codes(W)
    ca, sa = _codes(A)
    d = tempfile.mkdtemp()
    ng = N // 32
    lanes = cw[0::2] | (cw[1::2] << 4)                       # cell row r: rows 2r (low nibble), 2r+1
    with open(os.path.join(d, "w.hex"), "w") as f:
        f.write("\n".join(f"{v:04x}" for v in lanes.reshape(-1)))
    ws = [sum(int(b) << (8 * i) for i, b in enumerate(list(sw[2 * r]) + list(sw[2 * r + 1]))) for r in range(N)]
    with open(os.path.join(d, "ws.hex"), "w") as f:
        f.write("\n".join(f"{v:0{N // 8}x}" for v in ws))
    gm = sum(int(sw[:, g].max()) << (8 * g) for g in range(ng))
    with open(os.path.join(d, "gm.hex"), "w") as f:
        f.write(f"{gm:0{ng * 2}x}\n")
    la = ca[:, 0::2] | (ca[:, 1::2] << 4)
    with open(os.path.join(d, "a.hex"), "w") as f:
        f.write("\n".join(f"{v:04x}" for v in la.reshape(-1)))
    asc = [sum(int(b) << (8 * i) for i, b in enumerate(sa[m])) for m in range(M)]
    with open(os.path.join(d, "as.hex"), "w") as f:
        f.write("\n".join(f"{v:0{N // 8}x}" for v in asc))
    r = subprocess.run(["vvp", "-n", build(N, 0, 1), f"+M={M}", "+MODE=2", f"+OFF={off}", f"+ACC={acc}"],
                       cwd=d, capture_output=True, text=True, check=True)
    lat = int([ln for ln in r.stdout.splitlines() if ln.startswith("LAT")][0].split()[1])
    raw = np.array([int(x, 16) for x in open(os.path.join(d, "out.hex")).read().split()], np.uint32)
    return raw.view(np.float32).reshape(M, N), lat


def run_sim_fp4(W, A):
    """MX0.LDW (128 x 64 MXFP4) + SWAP + MMZ (M x 128 MXFP4) + ST on xcrysim: (result, MMZ cycles)."""
    M = A.shape[0]
    dt = fp.MXFP4
    src = []
    # 0.3.6 (D-013): weights stored N x K (layout T), scale blocks along K
    for td, base, rows, cols, stride, d_, so, lay in ((0, 0x0, 128, 64, 64, dt, 0x4000, 1), (1, 0x8000, M, 128, 64, dt, 0x8000, 0),
                                                      (2, 0x20000, M, 64, 256, fp.FP32, 0, 0)):
        for k, v in (("base", base), ("rows", rows), ("cols", cols), ("stride", stride), ("dt", d_), ("layout", lay)):
            src += [f"li t0, {v}", f"TD.SET td{td}, t0, {k}"]
        if so:
            src += [f"li t0, {so}", f"TD.SET td{td}, t0, scaleoff"]
    src += ["MX0.LDW td0", "MX0.SWAP", "MX0.MMZ acc0, td1", "MX0.ST td2, acc0", "FENCE.ACC", "wfi"]
    ch = X.Chip([X.assemble("\n".join("    " + s for s in src) + "\n")], trace=True)
    for base, x, stride, so in ((0x0, np.ascontiguousarray(W.T), 64, 0x4000), (0x8000, A, 64, 0x8000)):
        e, s = fp.pack_fp4(np.asarray(x, np.float32).reshape(-1), dt)
        rb = x.shape[1] // 2
        for r in range(x.shape[0]):
            ch.mem.put(base + r * stride, e[r * rb:(r + 1) * rb])
        ch.mem.put(base + so, s)
    ch.run()
    out = fp.from_bytes(ch.mem.get(0x20000, M * 64 * 4), fp.FP32, M * 64).reshape(M, 64)
    mm = [(s, e) for s, e, t, u, op in ch.log if op.endswith("MMZ")][0]
    return out, mm[1] - mm[0]


def data_fp4(M, seed=1, N=64, spread=0):
    """MXFP4 test data; spread > 0 gives rows / blocks scales over 2^(+-spread) to exercise the scale path."""
    rng = np.random.default_rng(seed)
    W = rng.standard_normal((2 * N, N)) * 0.5
    A = rng.standard_normal((M, 2 * N))
    if spread:
        W = W * np.exp2(rng.integers(-spread, spread + 1, (2 * N, 1)))
        A = A * np.exp2(rng.integers(-spread, spread + 1, (M, 1))) * np.repeat(
            np.exp2(rng.integers(-spread, spread + 1, (1, 2 * N // 32))), 32, 1)
    return fp.round_to(W, fp.MXFP4).astype(np.float32), fp.round_to(A, fp.MXFP4).astype(np.float32)


def run_rtl_fp4k(W, A, N=64):
    """FP4X2=2 (weight scale blocks along K). W: 2N x N quantized here per (32-row block, column), A: M x 2N."""
    M = A.shape[0]
    ct, st = _codes(np.ascontiguousarray(W.T))              # N x 2N, blocks along K
    cw, sw = ct.T, st.T                                      # 2N x N codes, (2N/32) x N scales
    ca, sa = _codes(A)
    d = tempfile.mkdtemp()
    lanes = (cw[0::2] | (cw[1::2] << 4)).astype(np.uint32) | (np.repeat(sw, 16, 0).astype(np.uint32) << 8)
    with open(os.path.join(d, "w.hex"), "w") as f:
        f.write("\n".join(f"{v:04x}" for v in lanes.reshape(-1)))
    with open(os.path.join(d, "ws.hex"), "w") as f:
        f.write("\n".join("0" for _ in range(N)))
    gm = sum(int(sw[:, j].max()) << (8 * j) for j in range(N))
    with open(os.path.join(d, "gm.hex"), "w") as f:
        f.write(f"{gm:0{N * 2}x}\n")
    la = ca[:, 0::2] | (ca[:, 1::2] << 4)
    with open(os.path.join(d, "a.hex"), "w") as f:
        f.write("\n".join(f"{v:04x}" for v in la.reshape(-1)))
    asc = [sum(int(b) << (8 * i) for i, b in enumerate(sa[m])) for m in range(M)]
    with open(os.path.join(d, "as.hex"), "w") as f:
        f.write("\n".join(f"{v:0{N // 8}x}" for v in asc))
    r = subprocess.run(["vvp", "-n", build(N, 0, 2), f"+M={M}", "+MODE=2"], cwd=d, capture_output=True, text=True, check=True)
    lat = int([ln for ln in r.stdout.splitlines() if ln.startswith("LAT")][0].split()[1])
    raw = np.array([int(x, 16) for x in open(os.path.join(d, "out.hex")).read().split()], np.uint32)
    Wq = fp.round_to(np.ascontiguousarray(W.T), fp.MXFP4).T
    return raw.view(np.float32).reshape(M, N), lat, Wq


def check_fp4n(M=64, seed=1, spread=0):
    """FP4X2 = 1 (0.3.5 layout, scale blocks along N, not chosen: D-013) against the exact product."""
    W, A = data_fp4(M, seed, spread=spread)
    r, lat = run_rtl_fp4(W, A)
    ref = A.astype(np.float64) @ W.astype(np.float64)
    return dict(M=M, fp4n=True, spread=spread, rtl_vs_exact=float(np.max(np.abs(r - ref)) / np.max(np.abs(ref))),
                rtl_latency=lat)


def check_fp4(M=64, seed=1, spread=0):
    """D-013 cell (FP4X2 = 2, scale blocks along K) against xcrysim with FP4 weights in layout T."""
    W, A = data_fp4(M, seed, spread=spread)
    r, lat, Wq = run_rtl_fp4k(W, A)
    s, dur = run_sim_fp4(W, A)
    ref = A.astype(np.float64) @ Wq.astype(np.float64)
    return dict(M=M, fp4=True, spread=spread, rtl_vs_sim=float(np.max(np.abs(r - s)) / np.max(np.abs(s))),
                rtl_vs_exact=float(np.max(np.abs(r - ref)) / np.max(np.abs(ref))),
                sim_vs_exact=float(np.max(np.abs(s - ref)) / np.max(np.abs(ref))),
                rtl_latency=lat, sim_mm_cycles=dur)


if __name__ == "__main__":
    for M, b in ((64, False), (200, False), (64, True)):
        print(check(M, b))
    for M, sp in ((64, 0), (200, 4)):
        print(check_fp4(M, spread=sp))
        print(check_fp4n(M, spread=sp))


# ---------------- 0.3.6 (task 20a): drain epilogue (MX.ST with MX.CFG) against xcrysim
_DT_SIM = {0: fp.FP32, 1: fp.BF16, 2: fp.FP8E4M3}


def _hex32(path, a):
    with open(path, "w") as f:
        f.write("\n".join(f"{v:08x}" for v in np.asarray(a, np.float32).reshape(-1).view(np.uint32)))


def run_rtl_drain(Y, cfg, bias=None, colscale=None, stat=None, N=64):
    M = Y.shape[0]
    key = ("drain", N)
    if key not in _built:
        out = os.path.join(tempfile.gettempdir(), f"xcry_drain_{N}.vvp")
        subprocess.run(["iverilog", "-g2012", "-o", out, f"-Ptb_drain.N={N}", os.path.join(HERE, "tb_drain.v"),
                        os.path.join(HERE, "xcry_drain.v")], check=True)
        _built[key] = out
    d = tempfile.mkdtemp()
    _hex32(os.path.join(d, "y.hex"), Y)
    _hex32(os.path.join(d, "b.hex"), np.zeros(N) if bias is None else bias)
    _hex32(os.path.join(d, "c.hex"), np.ones(N) if colscale is None else colscale)
    _hex32(os.path.join(d, "s.hex"), np.zeros((M, 4)) if stat is None else stat)
    sc = int(np.float32(cfg.get("scale", 1.0)).view(np.uint32))
    args = [f"+M={M}", f"+SCALE={sc:08x}", f"+BIAS={int(bias is not None)}", f"+CS={int(colscale is not None)}"]
    args += [f"+{k.upper()}={int(cfg.get(k, 0))}" for k in ("mask", "rowop", "act", "resid", "odt")]
    subprocess.run(["vvp", "-n", _built[key]] + args, cwd=d, check=True, capture_output=True)
    raw = np.array([int(x, 16) for x in open(os.path.join(d, "out.hex")).read().split()], np.uint32).reshape(M, N)
    st = np.array([int(x, 16) for x in open(os.path.join(d, "stat.hex")).read().split()], np.uint32)
    return raw, st.view(np.float32).reshape(M, 4)


def run_sim_drain(Y, cfg, bias=None, colscale=None, stat=None):
    """Same rows through xcrysim: accumulator set directly, MX0.CFG + MX0.ST. Returns (raw codes, stat)."""
    M = Y.shape[0]
    dt = _DT_SIM[cfg.get("odt", 0)]
    eb = int(fp.elem_bytes(dt))
    tds = [(2, 0x10000, M, 64, 64 * eb, dt), (3, 0x20000, 1, 64, 256, fp.FP32), (4, 0x21000, M, 4, 16, fp.FP32),
           (5, 0x22000, 1, 64, 256, fp.FP32)]
    src = []
    for td, base, rows, cols, stride, d_ in tds:
        for k, v in (("base", base), ("rows", rows), ("cols", cols), ("stride", stride), ("dt", d_)):
            src += [f"li t0, {v}", f"TD.SET td{td}, t0, {k}"]
    c = cfg.get("act", 0) | 64 | (cfg.get("rowop", 0) << 7) | (4 << 9) | (cfg.get("mask", 0) << 16) | (cfg.get("resid", 0) << 18)
    if bias is not None:
        c |= 4 | (3 << 3)
    if colscale is not None:
        c |= (1 << 12) | (5 << 13)
    src += ["li a0, 0x23000", "flw f0, 0(a0)", f"li t1, {c}", "MX0.CFG t1, f0", "MX0.ST td2, acc0", "FENCE.ACC", "wfi"]
    ch = X.Chip([X.assemble("\n".join("    " + s for s in src) + "\n")])
    ch.tiles[0].mx[0]["acc"][0][:M] = np.asarray(Y, np.float32)
    ch.mem.put(0x20000, fp.to_bytes(np.zeros(64) if bias is None else bias, fp.FP32))
    ch.mem.put(0x22000, fp.to_bytes(np.ones(64) if colscale is None else colscale, fp.FP32))
    ch.mem.put(0x21000, fp.to_bytes(np.zeros((M, 4)) if stat is None else stat, fp.FP32))
    ch.mem.put(0x23000, fp.to_bytes(np.array([cfg.get("scale", 1.0)]), fp.FP32))
    ch.run()
    b = ch.mem.get(0x10000, M * 64 * eb)
    raw = np.frombuffer(b, {1: np.uint8, 2: np.uint16, 4: np.uint32}[eb]).astype(np.uint32).reshape(M, 64)
    st = fp.from_bytes(ch.mem.get(0x21000, M * 16), fp.FP32, M * 4).reshape(M, 4)
    return raw, st


def decode(raw, odt):
    if odt == 0:
        return raw.astype(np.uint32).view(np.float32)
    if odt == 1:
        return (raw.astype(np.uint32) << 16).view(np.float32)
    return fp.from_bytes(raw.astype(np.uint8).tobytes(), fp.FP8E4M3, raw.size).reshape(raw.shape)


def check_drain(cfg, M=8, seed=1, bias=True, colscale=True):
    rng = np.random.default_rng(seed)
    Y = (rng.standard_normal((M, 64)) * 4).astype(np.float32)
    b = rng.standard_normal(64).astype(np.float32) if bias else None
    cs = (rng.random(64) + 0.5).astype(np.float32) if colscale else None
    stat = np.stack([rng.standard_normal(M) * 2, rng.random(M) * 50 + 1, rng.random(M) + 0.5, np.zeros(M)], 1).astype(np.float32)
    if cfg.get("rowop") == 1:
        stat[0, 0] = -np.inf                        # first chunk of a row: m = -inf
    r, rs = run_rtl_drain(Y, cfg, b, cs, stat)
    s, ss = run_sim_drain(Y, cfg, b, cs, stat)
    odt = cfg.get("odt", 0)
    rv, sv = decode(r, odt), decode(s, odt)
    den = max(float(np.max(np.abs(sv))), 1e-30)
    out = dict(cfg=cfg, bit_exact=float(np.mean(r == s)), max_rel=float(np.max(np.abs(rv - sv)) / den))
    if cfg.get("rowop") == 1:
        out["stat_rel"] = float(np.max(np.abs(rs[:, :3] - ss[:, :3]) / np.maximum(np.abs(ss[:, :3]), 1e-30)))
    return out


# ---------------- 0.3.6 (task 20d): banked tile SRAM, round-robin arbitration, conflict counter hpm7
def ref_sram(streams, P=4, NB=32):
    """Cycle model of xcry_sram: returns (done cycle per port, hpm7, reads [(port, tag)] in order)."""
    streams = list(streams) + [[]] * (P - len(streams))
    last = [P - 1] * NB
    idx = [0] * P
    done = [0] * P
    mem, reads, hpm7, cyc = {}, [], 0, 0
    while any(idx[p] < len(streams[p]) for p in range(P)):
        req = {p: streams[p][idx[p]] for p in range(P) if idx[p] < len(streams[p])}
        grant = {}
        for b in range(NB):
            for k in range(1, P + 1):
                p = (last[b] + k) % P
                if p in req and req[p][1] % NB == b:
                    grant[b] = p
                    break
        cyc += 1
        for b, p in grant.items():
            w, a = req[p]
            if w:
                mem[a] = (p << 16) | idx[p]
            else:
                reads.append((p, mem.get(a)))
            last[b] = p
        hpm7 += len(req) - len(grant)
        for p in grant.values():
            idx[p] += 1
            if idx[p] == len(streams[p]):
                done[p] = cyc
    return done, hpm7, reads


def run_rtl_sram(streams, P=4, NB=32, DEPTH=256):
    streams = list(streams) + [[]] * (P - len(streams))
    LEN = max(64, max(len(s) for s in streams))
    key = ("sram", P, NB, DEPTH, LEN)
    if key not in _built:
        out = os.path.join(tempfile.gettempdir(), f"xcry_sram_{P}_{NB}_{DEPTH}_{LEN}.vvp")
        subprocess.run(["iverilog", "-g2012", "-o", out, f"-Ptb_sram.P={P}", f"-Ptb_sram.NB={NB}", f"-Ptb_sram.DEPTH={DEPTH}",
                        f"-Ptb_sram.LEN={LEN}", os.path.join(HERE, "tb_sram.v"), os.path.join(HERE, "xcry_sram.v")], check=True)
        _built[key] = out
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "ops.hex"), "w") as f:
        for p in range(P):
            s = list(streams[p]) + [(0, 0)] * (LEN - len(streams[p]))
            f.write("\n".join(f"{(w << 31) | a:08x}" for w, a in s) + "\n")
    with open(os.path.join(d, "cnt.hex"), "w") as f:
        f.write("\n".join(f"{len(s):08x}" for s in streams))
    r = subprocess.run(["vvp", "-n", _built[key]], cwd=d, capture_output=True, text=True, check=True)
    done = [0] * P
    hpm7 = 0
    for ln in r.stdout.splitlines():
        if ln.startswith("DONE"):
            _, p, c = ln.split()
            done[int(p)] = int(c)
        elif ln.startswith("HPM7"):
            hpm7 = int(ln.split()[1])
    reads = []
    for ln in open(os.path.join(d, "rd.hex")).read().split("\n"):
        if ln.strip():
            p, v = ln.split()
            reads.append((int(p), None if "x" in v else int(v, 16)))
    return done, hpm7, reads


def strided(base, n, stride, write=0):
    """n rows of one 64-byte line, row stride in bytes -> [(we, line address)]."""
    return [(write, (base + i * stride) // 64) for i in range(n)]


def xcrysim_estimate(streams, NB=32):
    """Stall cycles the xcrysim bank model (machine._bank_stall) charges when the orders issue in the same cycle,
    in port order: each order adds its overlap with the bank masks of the orders already running, and starts that
    many cycles later."""
    act, extra = [], 0
    for s in streams:
        m = np.array([1 << (a % NB) for _, a in s], np.int64)
        e = 0
        for st, x in act:
            a0, b0 = (0, -st) if st <= 0 else (st, 0)
            n = min(len(m) - a0, len(x) - b0)
            if n > 0:
                e += int(np.count_nonzero(m[a0:a0 + n] & x[b0:b0 + n]))
        act.append((e, m))
        extra += e
    return extra
