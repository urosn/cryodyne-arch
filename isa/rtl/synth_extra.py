"""0.3.7 area runs that the RTL thread's synth_area.py does not list (tasks 39 and 43). Same flow and library."""
import sys

from synth_area import area

VARIANTS = [
    ("PE FP8 + MXFP4 x2, scale blocks along K (D-013)", "xcry_pe", ["xcry_pe.v"], dict(BF16=0, PSUM=46, AW=12, FP4X2=2)),
    ("PE FP8 + NVFP4 x2, 15 binades (PSUM 56)", "xcry_pe_nv4", ["xcry_pe_nv4.v"], dict(RB=4, PSUM=56)),
    ("PE FP8 + NVFP4 x2, 7 binades (PSUM 48)", "xcry_pe_nv4", ["xcry_pe_nv4.v"], dict(RB=3, PSUM=48)),
]

# 0.3.7 (task 43): the FP32 units of xcry_drain.v were synthesised one by one from copies of each module (Yosys
# hangs on the whole file with its compilation-unit function): results in isa/pdf/results_v037.json.


if __name__ == "__main__":
    names = sys.argv[1:]
    for name, top, files, p in VARIANTS:
        if names and not any(n in name for n in names):
            continue
        r = area(top, files, p)
        print(f"{name:52s} {r['um2_asap7']:7.1f} um2 ASAP7  {r['um2_22nm']:6.0f} um2 at 22 nm  cells {r['cells']}", flush=True)

