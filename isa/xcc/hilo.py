"""0.3.3 (decision D-010): BF16 GEMM on an FP8-only array, as FP8 high and low parts in three passes.

    C = A @ W,  A: M x 64 BF16 activations in tile SRAM,  W: 64 x 64 BF16 weights.

The VPU splits A with a per-tensor scale sa:  hi = fp8(sa * A) (VST), lo = fp8(sa * A - hi) (VQRES + VST).
The weights are split offline the same way (scale sw).  The array then runs

    MX0.LDW W_hi ; MX0.SWAP ; MX0.MMZ acc0, A_hi ; MX0.MM acc0, A_lo
    MX0.LDW W_lo ; MX0.SWAP ; MX0.MM  acc0, A_hi

and drains acc0 with the scale 1 / (sa * sw) in FP32 (for the check), and with so / (sa * sw) as an FP8
hi/lo pair (a normal MX.ST and one with the resid bit of MX.CFG), the form the next 3-pass GEMM takes as
input. The output scale so comes from calibration, as for any FP8 tensor.

python3 hilo.py    # prints errors and cycles
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

FP32, BF16, FP8 = 0, 1, 3


def pow2_scale(amax, target=224.0):
    """Power-of-two scale that puts amax near target (exact in every format)."""
    return float(2.0 ** np.floor(np.log2(target / max(amax, 1e-30))))


def split(x, s):
    from xcrysim import fp
    hi = fp.round_to(np.float32(s) * x, fp.FP8E4M3)
    lo = fp.round_to(np.float32(s) * x - hi, fp.FP8E4M3)
    return hi, lo


def gen(M=256):
    """Program text and SRAM addresses."""
    A = {}
    a = 0
    for name, n in (("A", M * 64 * 2), ("AHI", M * 64), ("ALO", M * 64), ("WHI", 64 * 64), ("WLO", 64 * 64),
                    ("C32", M * 64 * 4), ("CHI", M * 64), ("CLO", M * 64), ("WSINGLE", 64 * 64), ("C1", M * 64 * 4),
                    ("K", 64)):
        A[name] = a
        a += (n + 63) // 64 * 64
    L = []
    e = L.append

    def desc(td, base, rows, dt, cols=64):
        esz = {FP32: 4, BF16: 2, FP8: 1}[dt]
        for k, v in (("base", base), ("rows", rows), ("cols", cols), ("stride", cols * esz), ("dt", dt)):
            e(f"    li t0, {v}")
            e(f"    TD.SET td{td}, t0, {k}")
    e(f"    li a6, {A['K']}")
    e("    flw f1, 0(a6)                # sa (activation scale)")
    e("    flw f2, 4(a6)                # 1 / (sa * sw)")
    e("    flw f3, 8(a6)                # so / (sa * sw), so = output scale (calibrated)")
    e("    li t0, 64")
    e("    VSETVL t0, t0")
    desc(0, A["A"], M, BF16)
    desc(1, A["AHI"], M, FP8)
    desc(2, A["ALO"], M, FP8)
    # VPU split, one row of 64 per iteration
    e("    li s2, 0")
    e(f"    li s3, {M * 64}")
    e("split:")
    e("    VLD v1, td0, s2")
    e("    VMUL.F v1, v1, f1")
    e("    VST v1, td1, s2               # high part: fp8(sa * A)")
    e("    VQRES v2, v1")
    e("    VST v2, td2, s2               # low part: fp8(sa * A - hi)")
    e("    addi s2, s2, 64")
    e("    blt s2, s3, split")
    desc(3, A["WHI"], 64, FP8)
    desc(4, A["WLO"], 64, FP8)
    e("    MX0.LDW td3")
    e("    MX0.SWAP")
    e("    MX0.MMZ acc0, td1             # hi * hi")
    e("    MX0.MM acc0, td2              # lo * hi")
    e("    MX0.LDW td4")
    e("    MX0.SWAP")
    e("    MX0.MM acc0, td1              # hi * lo")
    e("    li t1, 64                     # epilogue: scale 1 / (sa * sw)")
    e("    MX0.CFG t1, f2")
    desc(5, A["C32"], M, FP32)
    e("    MX0.ST td5, acc0")
    e("    li t1, 64")
    e("    MX0.CFG t1, f3")
    desc(6, A["CHI"], M, FP8)
    e("    MX0.ST td6, acc0              # high part of so * C")
    e(f"    li t1, {64 | (1 << 18)}        # resid")
    e("    MX0.CFG t1, f3")
    desc(7, A["CLO"], M, FP8)
    e("    MX0.ST td7, acc0, s=1         # low part of C")
    e("    SEM.WAIT sem1")
    e("    wfi")
    return "\n".join(L) + "\n", A


def run(M=256, seed=7, timing=None, amp=1.0):
    import xcrysim as X
    from xcrysim import fp
    rng = np.random.default_rng(seed)
    a = fp.round_to(amp * rng.standard_normal((M, 64)), fp.BF16)
    w = fp.round_to(rng.standard_normal((64, 64)) / 8, fp.BF16)
    sa, sw = pow2_scale(np.max(np.abs(a))), pow2_scale(np.max(np.abs(w)))
    whi, wlo = split(w, sw)
    ref = a.astype(np.float64) @ w.astype(np.float64)
    so = pow2_scale(np.max(np.abs(ref)))      # output scale from calibration, as for any FP8 tensor
    src, A = gen(M)
    chip = X.Chip([X.assemble(src)], timing=timing)

    def put(addr, arr, dt):
        chip.mem.put(addr, fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt))
    put(A["A"], a, fp.BF16)
    put(A["WHI"], whi, fp.FP8E4M3)
    put(A["WLO"], wlo, fp.FP8E4M3)
    put(A["K"], np.array([sa, 1.0 / (sa * sw), so / (sa * sw)]), fp.FP32)
    cyc = chip.run()

    def get(addr, dt):
        return fp.from_bytes(chip.mem.get(addr, int(M * 64 * fp.elem_bytes(dt))), dt, M * 64).reshape(M, 64)
    c32 = get(A["C32"], fp.FP32)
    chi, clo = get(A["CHI"], fp.FP8E4M3) / so, get(A["CLO"], fp.FP8E4M3) / so
    nrm = np.max(np.abs(ref))
    ahi, alo = split(a, sa)
    one = (ahi.astype(np.float64) @ whi.astype(np.float64)) / (sa * sw)       # one FP8 pass (hi * hi)
    st = chip.tiles[0].stats
    return dict(M=M, cycles=cyc, err_3pass=float(np.max(np.abs(c32 - ref)) / nrm),
                err_out_hilo=float(np.max(np.abs(chi.astype(np.float64) + clo - ref)) / nrm),
                err_out_fp8=float(np.max(np.abs(chi.astype(np.float64) - ref)) / nrm),
                err_out_bf16=float(np.max(np.abs(fp.round_to(ref, fp.BF16) - ref)) / nrm),
                err_1pass=float(np.max(np.abs(one - ref)) / nrm),
                mx_busy=st["mx_busy"][0], vpu=st["vpu"])


if __name__ == "__main__":
    for amp in (1.0, 1e-3):
        r = run(amp=amp)
        print({k: (f"{v:.2e}" if isinstance(v, float) else v) for k, v in r.items()})
