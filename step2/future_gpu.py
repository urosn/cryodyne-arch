#!/usr/bin/env python3
"""CRYODYNE korak 2a-2029: rev C Duo prema GPU-u za radne stanice KAKAV BI MOGAO BITI 2029 (kad rev C
stize na trziste), a ne prema danasnjem RTX PRO 6000. Projekcije su PRETPOSTAVKE, ne podaci NVIDIA-e.
Izlaz: results/future_gpu.csv. Pokretanje: python3 future_gpu.py
"""
import csv, os
import revc_sensitivity as r

K1 = "K1-16C-640 Duo 256 GB"; G = "RTX PRO 6000 96 GB"
CASES = [("danas (RTX PRO 6000)", {}),
         ("2029 umereno: 1,5x racun, 1,3x propusnost", {"mm_tflops": 1512, "dram_gbs": 2330}),
         ("2029 jako: 2x racun, 1,5x propusnost, 128 GB", {"mm_tflops": 2016, "dram_gbs": 2688, "dram_gb": 128})]


def main():
    rows = []
    for name, patch in CASES:
        for sc in r.SCEN:
            k = r.run(r.BASE, sc, [K1])[K1]
            g = r.run(r.BASE, sc, [G], var_patch={"rtx_pro_6000": patch} if patch else None)[G]
            rows.append(dict(gpu=name, scenario=sc, k1_krug=k[1], gpu_krug=g[1], odnos=round(k[1] / g[1], 2)))
            print(f"  {name:46} {sc:9} K1 {k[1]:4}  GPU {g[1]:4}  odnos {k[1] / g[1]:.2f}", flush=True)
    os.makedirs(os.path.join(r.s.HERE, "results"), exist_ok=True)
    with open(os.path.join(r.s.HERE, "results", "future_gpu.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
