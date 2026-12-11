"""0.3.3 area budget of the D-48 die (tasks 13 and 15): what draft 0.3.2 left out of the area model.

Base: step2/revd_22nm.py die_area(48, 1024 bits). Added here:
  - NoC routers at 192 B/cycle (D-009): xcry_router.v synthesised with Yosys on ASAP7 at W = 64..256 bits and
    extrapolated linearly in W to 1536 bits (the router is a datapath: area grows with W).
  - Accumulator storage: 2 accumulators x 256 x 64 FP32 per array = 128 KB, 6 MB per chip, as two-port
    register-file macros (read-modify-write of one 256-byte row per cycle, plus the drain port). No memory
    compiler for 22 nm is at hand, so the density is an assumption with a range.
  - Accumulator ports (int -> FP32 add, one per column): measured in 0.3.2 (results/area_asap7.csv).
  - PE: the model uses 96.6 um2 (step3, FP8 + FP4 x2); 0.3.2 synthesis of the FP8-only cell of D-010 gives 75.2.
python3 area_budget.py        # writes results/area_budget_v033.csv
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(REPO, "step2"))

DENS, UTIL = 6.0, 0.70
# measured by synth_area.area("xcry_router", ...), ASAP7 um2 (11 December 2026)
ROUTER = {(64, 2): 816.1, (128, 2): 1487.4, (256, 2): 2831.4, (64, 4): 1263.5}
ACC_MB = 48 * 2 * 256 * 64 * 4 / 2 ** 20                 # 6 MB
ACC_MM2_PER_MB = (3.2, 4.2, 6.0)                         # assumption: two-port RF, 2-4x single-port SRAM (1.6)
ACC_PORT_UM2_22 = 1713.2                                 # one column, results/area_asap7.csv


def router_mm2(W=1536, depth=2):
    slope = (ROUTER[(256, 2)] - ROUTER[(128, 2)]) / 128
    a = ROUTER[(256, 2)] + slope * (W - 256)
    if depth == 4:
        a *= ROUTER[(64, 4)] / ROUTER[(64, 2)]
    return a * DENS / UTIL / 1e6


def budget():
    import revd_22nm as R
    base = R.die_area(48, 1024)
    tot = sum(base.values())
    rows = [("Model 0.3.2 (step2/revd_22nm.py)", tot, tot, tot, "MAC 163, tile overhead 41, SRAM 96, PHY 40, other 45")]
    r2, r4 = 24 * router_mm2(depth=2), 24 * router_mm2(depth=4)
    rows.append(("NoC routers, 24 x 1536 bits (D-009)", r2, r2, r4,
                 "synthesis, inside the 25 % tile overhead of the model; 2- or 4-flit input FIFOs"))
    acc = [ACC_MB * d for d in ACC_MM2_PER_MB]
    rows.append(("Accumulator storage, 6 MB", acc[0], acc[1], acc[2], "two-port register files, 3.2 / 4.2 / 6.0 mm2 per MB (assumption)"))
    ports = 48 * 64 * ACC_PORT_UM2_22 / 1e6
    rows.append(("Accumulator ports, 48 x 64 columns", ports, ports, ports, "synthesis (0.3.2)"))
    pe_delta = base["mac"] * (75.2 / 96.6 - 1)
    rows.append(("PE: FP8 cell of D-010 instead of the model's 96.6 um2", pe_delta, pe_delta, 0.0,
                 "synthesis 75.2 um2 (0.3.2); high case keeps the model"))
    new = [tot + acc[i] + ports + (pe_delta if i < 2 else 0) for i in range(3)]
    rows.append(("Die, 0.3.3 budget (routers inside the overhead)", new[0], new[1], new[2], ""))
    return rows, new, R


def main():
    rows, new, R = budget()
    out = os.path.join(HERE, "results", "area_budget_v033.csv")
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "low_mm2", "central_mm2", "high_mm2", "basis"])
        for r in rows:
            w.writerow([r[0], f"{r[1]:.1f}", f"{r[2]:.1f}", f"{r[3]:.1f}", r[4]])
    for r in rows:
        print(f"{r[0]:56s} {r[1]:7.1f} {r[2]:7.1f} {r[3]:7.1f}  {r[4]}")
    for a in new:
        c, y = R.die_cost(a)
        print(f"die {a:6.1f} mm2: {c:5.1f} USD per good die, yield {y * 100:.0f} %")
    print("written", out)


if __name__ == "__main__":
    main()
