"""Measurements for the 0.3.2 part of the spec (appendix B). Saves results_v032.json next to this file.
python3 results_v032.py   # ~10 minutes: xcrysim runs, Icarus Verilog co-simulation, NumPy precision model."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ISA = os.path.join(HERE, "..")
for p in (ISA, os.path.join(ISA, "xcc"), os.path.join(ISA, "rtl")):
    sys.path.insert(0, p)
OUT = os.path.join(HERE, "results_v032.json")


def measure():
    import gdn_prefill as G
    import gdn_layer as L
    import attn_prefill as AP
    import qwen3next_layer as Q
    import precision as PR
    import banks
    import mlir_lower as ML
    R = {}
    R["pf"] = {}
    for T in (512, 1024):
        base = G.run_prefill(T)
        best = G.tune_prefill(T, iters=4)
        st = best["chip"].tiles[0].stats
        R["pf"][T] = dict(base=base["cycles"], tuned=best["cycles"], err_o=best["err_o"], err_s=best["err_s"],
                          mx_busy=st["mx_busy"])
    R["layer"] = {}
    for T in (512, 1024):
        pr, one = L.tune_head(T)
        r = L.run_layer(T, prio=pr)
        R["layer"][T] = dict(head=one, layer=r["cycles"], err=r["err"], dma=r["dma_bytes"])
    R["attn"] = {}
    for T, d in ((512, 128), (512, 256)):
        r = AP.run_attn(T, d)
        R["attn"][f"{T}x{d}"] = dict(cycles=r["cycles"], err=r["err"], busy=r["mx_busy"])
    rows = Q.measure(512)
    R["qwen"] = dict(rows=rows, summary=Q.summary(rows, 512))
    R["noc"] = noc_sweep()
    cfg, b, a = banks.attention_example()
    R["banks"] = dict(before=b, after=a)
    m = ML.run(ML.MLP)
    R["mlir"] = dict(cycles=m["cycles"], err=m["err"])
    R["precision"] = {k: PR.errors(v) for k, v in PR.OPTIONS.items()}
    import cosim
    R["cosim"] = [cosim.check(64, False), cosim.check(200, False), cosim.check(64, True)]
    import csv
    with open(os.path.join(ISA, "rtl", "results", "area_asap7.csv")) as f:
        R["area"] = list(csv.DictReader(f))
    return R


def noc_sweep():
    import xcrysim as X
    nb = 64 * 1024

    def desc(td, base, rows, cols, basehi=0):
        return [f"li t0, {base}", f"TD.SET {td}, t0, base", f"li t0, {basehi}", f"TD.SET {td}, t0, basehi",
                f"li t0, {rows}", f"TD.SET {td}, t0, rows", f"li t0, {cols}", f"TD.SET {td}, t0, cols",
                f"TD.SET {td}, t0, stride", "li t0, 7", f"TD.SET {td}, t0, dt"]

    def run(n, tm):
        progs = [X.assemble("\n".join("    " + x for x in desc("td1", t * nb, 64, 1024, 0x80) + desc("td0", 0, 64, 1024) +
                                      ["DMA.2D td0, td1, s=1", "SEM.WAIT sem1", "wfi"]) + "\n") for t in range(n)]
        ch = X.Chip(progs, dram_bytes=24 * nb, ntiles=24, timing=tm)
        return n * nb / ch.run()
    out = []
    for name, tm in (("ideal (0.3.1 simulator)", None),
                     ("mesh, 64 B/cycle links and ports (0.3.1 spec)", dict(noc_model="mesh", noc_bytes_per_cycle=64, mc_attach_bytes_per_cycle=64)),
                     ("mesh, 128 B/cycle links, 192 B/cycle ports", dict(noc_model="mesh", noc_bytes_per_cycle=128, mc_attach_bytes_per_cycle=192)),
                     ("mesh, 192 B/cycle links and ports (D-009)", dict(noc_model="mesh"))):
        out.append(dict(name=name, one=run(1, tm), all24=run(24, tm)))
    return out


if __name__ == "__main__":
    R = measure()
    json.dump(R, open(OUT, "w"), indent=1, default=str)
    print("written", OUT)
