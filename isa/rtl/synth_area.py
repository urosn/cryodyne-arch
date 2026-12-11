"""Area of Xcry 0.3.2 RTL blocks with Yosys and the ASAP7 predictive 7 nm library (estimate).

ASAP7 cannot be manufactured; like step3 we use it for ratios between variants and for the order of
magnitude, then scale to 22 nm with the area model of step2/revd_22nm.py (density 7 -> 22 nm x6,
70 % placement utilisation). The liberty files come from OpenROAD-flow-scripts (BSD-3) and are not
kept in the repository; fetch() downloads them.
"""
import csv
import os
import re
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
LIBDIR = os.environ.get("ASAP7_LIB", os.path.join(HERE, "asap7"))
BASE = "https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/master/flow/platforms/asap7/lib/NLDM/"
FILES = {"SIMPLE": "asap7sc7p5t_SIMPLE_RVT_TT_nldm_211120.lib.gz", "INVBUF": "asap7sc7p5t_INVBUF_RVT_TT_nldm_220122.lib.gz",
         "SEQ": "asap7sc7p5t_SEQ_RVT_TT_nldm_220123.lib"}
DENS, UTIL = 6.0, 0.70          # step2/revd_22nm.py


def fetch():
    import gzip
    os.makedirs(LIBDIR, exist_ok=True)
    for k, f in FILES.items():
        out = os.path.join(LIBDIR, k + ".lib")
        if not os.path.exists(out):
            raw = urllib.request.urlopen(BASE + f).read()
            open(out, "wb").write(gzip.decompress(raw) if f.endswith(".gz") else raw)
    merged = os.path.join(LIBDIR, "MERGED.lib")           # yosys 0.33 abc takes one liberty file
    if not os.path.exists(merged):
        s = open(os.path.join(LIBDIR, "SIMPLE.lib")).read()
        b = open(os.path.join(LIBDIR, "INVBUF.lib")).read()
        s = s[:s.rstrip().rfind("}")]
        open(merged, "w").write(s + b[b.find("cell ("):b.rstrip().rfind("}")] + "\n}\n")
    return LIBDIR


def area(top, files, params=None):
    lib = fetch()
    ch = "".join(f"chparam -set {k} {v} {top}; " for k, v in (params or {}).items())
    script = (f"read_verilog -sv {' '.join(os.path.join(HERE, f) for f in files)}; {ch}"
              f"synth -top {top} -flatten -noabc; dfflegalize -cell $_DFF_P_ 01; "
              f"dfflibmap -liberty {lib}/SEQ.lib; abc -liberty {lib}/MERGED.lib; opt_clean; "
              f"stat -liberty {lib}/MERGED.lib -liberty {lib}/SEQ.lib")
    r = subprocess.run(["yosys", "-q", "-p", script], capture_output=True, text=True)
    r = subprocess.run(["yosys", "-p", script], capture_output=True, text=True, check=True)
    a = float(re.findall(r"Chip area for module '\\\w+': ([0-9.]+)", r.stdout)[-1])
    seq = re.findall(r"of which used for sequential elements: ([0-9.]+)", r.stdout)
    cells = re.findall(r"Number of cells:\s+(\d+)", r.stdout)
    return dict(top=top, params=params or {}, um2_asap7=a, seq_um2=float(seq[-1]) if seq else None,
                cells=int(cells[-1]) if cells else None, um2_22nm=a * DENS / UTIL)


VARIANTS = [
    ("PE FP8 (0.3)", "xcry_pe", ["xcry_pe.v"], dict(BF16=0, PSUM=44, AW=8)),
    ("PE FP8 + BF16 in 2 passes (0.3.1)", "xcry_pe", ["xcry_pe.v"], dict(BF16=1, PSUM=46, AW=10)),
    ("PE FP8 + MXFP4 x2 with block scales (0.3.6, D-010 / D-011)", "xcry_pe", ["xcry_pe.v"], dict(BF16=0, PSUM=46, AW=12, FP4X2=1)),
    ("PE FP8 + MXFP4 x2, weight scale blocks along K (proposal)", "xcry_pe", ["xcry_pe.v"], dict(BF16=0, PSUM=46, AW=12, FP4X2=2)),
    ("Accumulator port, one column (int->FP32, add)", "xcry_acc_col", ["fp32.v"], dict(W=46)),
    ("STU lane (FP32 multiply-add, registered)", "xcry_stu_lane", ["fp32.v"], {}),
]


def run(out_csv=None):
    rows = []
    for name, top, files, p in VARIANTS:
        r = area(top, files, p)
        r["block"] = name
        rows.append(r)
        print(f"{name:50s} {r['um2_asap7']:8.1f} um2 ASAP7  {r['um2_22nm']:8.0f} um2 at 22 nm", flush=True)
    if out_csv:
        with open(out_csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["block", "top", "params", "cells", "um2_asap7", "seq_um2", "um2_22nm"])
            w.writeheader()
            for r in rows:
                w.writerow({k: r[k] for k in w.fieldnames})
    return rows


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else None)
