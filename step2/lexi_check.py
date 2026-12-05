#!/usr/bin/env python3
"""CRYODYNE korak 2a-LEXI: koliko bi rev C dobio od kompresije eksponenata bez gubitaka (po uzoru na LEXI,
Kanani i dr., UW-Madison, arXiv 2603.15589, mart 2026).

LEXI: Huffman kod samo za polje eksponenta (BF16), kodna knjiga po sloju; ~1,39x manje bajtova za
aktivacije i keseve, ~1,47x za tezine (BF16), hardver ~0,09% povrsine malog cipleta na 16 nm.
Nasi formati su drugaciji, pa se ovde proverava samo ono sto ima smisla (PRETPOSTAVKE, nije mereno):
  1) izbacivanje i vracanje sesija preko PCIe (stanje FP16 + KV FP8): efektivna PCIe propusnost x1,25 / x1,39
  2) KV u FP8 E4M3 citan iz LPDDR5X: 8 -> 7 bita po vrednosti (kodiran eksponent; samo K1, GPU ostaje 8)
  3) oba zajedno
Tezine u MXFP4/NVFP4 se ne kompresuju (2-bitni eksponent, deljena skala vec nosi raspon).
Izlaz: results/lexi_check.csv. Pokretanje: python3 lexi_check.py
"""
import csv, os
import swarm_sim as s
import revc_sensitivity as r

K1 = "K1-16C-640 Duo 256 GB"; GPU = "RTX PRO 6000 96 GB"
CASES = [
    ("osnova", 1.0, 8),
    ("PCIe x1,25 (stanje i KV pri premestanju)", 1.25, 8),
    ("PCIe x1,39 (kao LEXI za aktivacije i keseve)", 1.39, 8),
    ("KV u memoriji 7 bita (samo K1)", 1.0, 7),
    ("oba: PCIe x1,39 i KV 7 bita", 1.39, 7),
]


def main():
    rows = []
    pc0 = s.DEVICES[K1]
    gpu = {sc: r.run(r.BASE, sc, [GPU])[GPU] for sc in r.SCEN}
    for name, pf, kvb in CASES:
        s.DEVICES[K1] = (pc0[0], pc0[1], pc0[2] * pf, pc0[3], pc0[4])
        opt = dict(r.BASE, kv_bits=kvb)
        for sc in r.SCEN:
            k = r.run(opt, sc, [K1])[K1]
            g = gpu[sc]
            ratio = k[1] / g[1] if g[1] else float("nan")
            rows.append(dict(slucaj=name, scenario=sc, k1_ttft=k[0], k1_krug=k[1], gpu_ttft=g[0], gpu_krug=g[1],
                             odnos_krug=round(ratio, 3)))
            print(f"  {name:46} {sc:9}  K1 {k[0]:4}/{k[1]:4}  GPU {g[0]:4}/{g[1]:4}  odnos {ratio:.2f}", flush=True)
    s.DEVICES[K1] = pc0
    os.makedirs(os.path.join(s.HERE, "results"), exist_ok=True)
    with open(os.path.join(s.HERE, "results", "lexi_check.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
