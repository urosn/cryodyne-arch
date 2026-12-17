"""Task 85: area of the DMA.ROPE / DMA.ROPE2 unit of the rev E RTL (xcry_rope.v) with Yosys + ASAP7 (estimate).

The unit is measured in two parts, because Yosys + ABC on the whole unit with its FP32 multipliers takes very long:
  lane  one rotation lane (rope_lane below: 4 loads to FP32, 4 FP32 products, 2 FP32 sums, 2 conversions back), the
        same instances as one iteration of the generate loop in xcry_rope.v, from copies of the modules;
  rest  xcry_rope with the FP32 modules as black boxes: the line buffers (20 lines), the alignment shifter, the
        output buffer and the WB-byte write path, the state machine.
Area of the unit = rest(LANES, WB) + LANES x lane.

ASAP7 cannot be manufactured. As synth_area.py and step2: um2 ASAP7 x density factor / utilisation 0.70, with the
density factor 6.0 for 22 nm (step2/revd_22nm.py PHYS) and 3.0 for 14 nm (step2/tco_3y.py PHYS14). Both factors are
assumptions of the repository, not foundry data, so the mm2 below are estimates; only the ASAP7 um2 are measured.

    python3 synth_rope.py        # writes results/area_rope.csv and prints the table
"""
import csv
import os
import re
import shutil
import subprocess
import tempfile

import synth_area as S

HERE = os.path.dirname(os.path.abspath(__file__))
UTIL = 0.70
DENS = {22: 6.0, 14: 3.0}               # step2/revd_22nm.py PHYS, step2/tco_3y.py PHYS14
TILES = {22: 24, 14: 48}                # D-48 (24 tiles), E-96 (48 tiles of the same T1 profile)

BLACKBOX = """
(* blackbox *) module xcry_fmul_rn (input [31:0] a, input [31:0] b, output [31:0] y); endmodule
(* blackbox *) module xcry_fadd_rn (input [31:0] a, input [31:0] b, output [31:0] y); endmodule
(* blackbox *) module xcry_cvt (input [31:0] x, input [1:0] dt, output [31:0] q, output [31:0] v); endmodule
(* blackbox *) module xcry_ldcvt (input [3:0] dt, input [31:0] raw, output [31:0] y); endmodule
"""


def module(path, name):
    """Text of one module (copy; Yosys stalls on xcry_drain.v as a whole, see synth_extra.py)."""
    s = open(os.path.join(HERE, path)).read()
    i = s.index(f"module {name} ")
    return s[i:s.index("endmodule", i) + len("endmodule")] + "\n"


def _yosys(files, top, params=None):
    lib = S.fetch()
    with tempfile.TemporaryDirectory() as d:
        names = []
        for k, (fn, text) in enumerate(files):
            open(os.path.join(d, fn), "w").write(text)
            names.append(fn)
        for f in ("SEQ.lib", "MERGED.lib"):
            shutil.copy(os.path.join(lib, f), d)
        ch = "".join(f"chparam -set {k} {v} {top}; " for k, v in (params or {}).items())
        script = (f"read_verilog -sv {' '.join(names)}; {ch}synth -top {top} -flatten -noabc; "
                  "dfflegalize -cell $_DFF_P_ 01; dfflibmap -liberty SEQ.lib; abc -liberty MERGED.lib; opt_clean; "
                  "tee -o stat.txt stat -liberty MERGED.lib -liberty SEQ.lib")
        subprocess.run(["yosys", "-q", "-p", script], cwd=d, capture_output=True, text=True, check=True)
        txt = open(os.path.join(d, "stat.txt")).read()
    a = float(re.findall(r"Chip area for module '\\\w+': ([0-9.]+)", txt)[-1])
    seq = re.findall(r"of which used for sequential elements: ([0-9.]+)", txt)
    return a, float(seq[-1]) if seq else 0.0


# FP32 units of xcry_drain.v, synthesised one by one in task 43 (same flow and library): isa/pdf/results_v037.json.
# Yosys runs out of memory on the whole lane (16 GB machine), so the lane is the sum of its units.
UNITS_V037 = os.path.join(HERE, "..", "pdf", "results_v037.json")


def lane_area():
    import json
    u = json.load(open(UNITS_V037))["drain_units_um2_asap7"]
    ld = _yosys([("ld.v", module("xcry_vpu.v", "xcry_ldcvt"))], "xcry_ldcvt")[0]
    parts = dict(fmul_rn=(4, u["fmul_rn"]), fadd_rn=(2, u["fadd_rn"]), cvt=(2, u["cvt"]), ldcvt=(4, ld))
    return sum(n * a for n, a in parts.values()), parts


def rest_area(lanes, wb):
    return _yosys([("bb.v", BLACKBOX), ("xcry_rope.v", open(os.path.join(HERE, "xcry_rope.v")).read())],
                  "xcry_rope", dict(LANES=lanes, WB=wb))


def run(out_csv=None, variants=((16, 64), (16, 128), (32, 64), (32, 128))):
    lane, parts = lane_area()
    rows = []
    for lanes, wb in variants:
        rest, seq = rest_area(lanes, wb)
        tot = rest + lanes * lane
        r = dict(lanes=lanes, write_bytes=wb, lane_um2_asap7=round(lane, 1), rest_um2_asap7=round(rest, 1),
                 rest_seq_um2_asap7=round(seq, 1), unit_um2_asap7=round(tot, 1))
        for n in (22, 14):
            tile = tot * DENS[n] / UTIL / 1e6
            r[f"tile_mm2_{n}nm"] = round(tile, 4)
            r[f"chip_mm2_{n}nm"] = round(tile * TILES[n], 2)
        rows.append(r)
    if out_csv:
        with open(out_csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader(); w.writerows(rows)
    return rows


if __name__ == "__main__":
    for r in run(os.path.join(HERE, "results", "area_rope.csv")):
        print(r, flush=True)
