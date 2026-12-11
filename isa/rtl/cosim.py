"""Co-simulation of the MX RTL (xcry_mx.v, Icarus Verilog) against xcrysim, Xcry 0.3.2.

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

SRC = ["tb_mx.v", "xcry_mx.v", "xcry_pe.v", "fp32.v"]
_built = {}


def build(N, bf16=1):
    key = (N, bf16)
    if key not in _built:
        out = os.path.join(tempfile.gettempdir(), f"xcry_mx_{N}_{bf16}.vvp")
        subprocess.run(["iverilog", "-g2012", "-o", out, f"-Ptb.N={N}", f"-Ptb.BF16={bf16}"] +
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


if __name__ == "__main__":
    for M, b in ((64, False), (200, False), (64, True)):
        print(check(M, b))
