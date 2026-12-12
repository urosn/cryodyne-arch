#!/usr/bin/env python3
"""CRYODYNE: performanse po ceni — K1 na 14 nm prema cipu sa LPDDR5X na 3 nm (po uzoru na Positron Asimov) i GPU-u 2029.
(13. dec 2026)

Isti model roja (swarm_sim) za sve. Asimov je opisan javnim brojkama (positron.ai/asimov): sistolicki niz 512 x 512
na 2,0 GHz (= 64 niza 64 x 64), ostvariva propusnost 2,76 TB/s, 864 GB po cipu, ~400 W; njegove brojke su iz
simulacija, cip jos nije prosao tape-out. Sve sto nije objavljeno je PRETPOSTAVKA i oznaceno je ispod:
  - povrsina cipa Asimov 600 mm2 (nije objavljena), plocica N3P 20.000 USD (javni rasponi 17.000-22.000),
    gustina gresaka 0,10/cm2, kuciste na organskoj podlozi 150 USD, ploca i sistem 500 USD po cipu;
  - jednokratni trosak (NRE) 3 nm 25 M USD (javne procene: maske ~15 M, ukupno ~22 M), 14 nm 9 M USD (kao node14_levers);
  - ista marza (BOM x 1,8 + NRE / 10.000) za K1 i Asimov, da se poredi trosak izrade, ne cenovna politika;
  - Asimov dobija iste softverske pretpostavke i istu obradu rekurencije kao K1 (povoljno za njega);
  - GPU 2029: cena 9.000 ili 16.500 USD (trzisna cena, ukljucuje NVIDIA maržu).
Izlaz: results/perf_per_cost.csv
"""
import csv, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import node14_levers as nl   # noqa: E402

KWH, PUE, YEARS = 0.15, 1.4, 3
MARKUP, VOLUME = 1.8, 10000
ASIMOV = dict(f=2.0, arrays=64, realized_gbs=2760.0, w=400.0, die_mm2=600.0, wafer=20000.0, d0=0.10, pkg=150.0,
              board=500.0, nre=25e6, usd_gb=15.0)


def die_cost(area, wafer, d0):
    d = 300.0
    gross = math.pi * (d / 2) ** 2 / area - math.pi * d / math.sqrt(2 * area)
    return wafer / (gross * math.exp(-d0 * area / 100))


def asimov_cost(gb):
    a = ASIMOV
    bom = die_cost(a["die_mm2"], a["wafer"], a["d0"]) + a["pkg"] + gb * a["usd_gb"] + a["board"]
    return bom, bom * MARKUP + a["nre"] / VOLUME


def tco(price, w, agents):
    return (price + w / 1000 * 24 * 365 * YEARS * KWH * PUE) / agents


def main():
    eff = nl.d.PHYS.get("dram_util", 0.6)  # samo za snagu; propusnost u simulaciji: dram_eff = 0,8
    sim_gbs = round(ASIMOV["realized_gbs"] / 0.8, 1)       # simulacija mnozi nominalnu sa 0,8 -> ostvarivo 2,76 TB/s
    jobs = {f"Asimov-like 3 nm, {gb} GB": ["k1", [ASIMOV["f"], ASIMOV["arrays"], 1, sim_gbs, gb, []]] for gb in (864, 288)}
    k1cards = [c for c in nl.CARDS]
    k1jobs = {c[0]: ["k1", [1.15, c[1], c[2], 1092.2, 128, []]] for c in k1cards}
    gpu = ["gpu", [[], 1.0]]
    cache = nl.solve(list(jobs.values()) + list(k1jobs.values()) + [gpu])
    keys = list(nl.r.SCEN)
    g = cache[nl.jkey(gpu)]
    rows = []

    def add(name, node, chips, gb_total, w, bom, price, a, note):
        row = dict(device=name, node=node, chips=chips, mem_gb=gb_total, card_w=round(w), bom_usd=round(bom) if bom else "",
                   price_usd=round(price), **{f"agents_{k}": a[k] for k in keys},
                   **{f"agents_per_k_usd_{k}": round(a[k] / price * 1000, 1) for k in keys},
                   **{f"tco_ag_{k}": round(tco(price, w, a[k]), 1) for k in keys}, note=note)
        rows.append(row)

    for c in k1cards:
        h = nl.hw(c, "14nm 1.15 GHz", "lpddr", nl.FP4X2_MAC_POWER, None)
        add(c[0] + " (K1 14 nm)", 14, c[2], c[2] * 128, h["w"], h["bom"], h["price"], cache[nl.jkey(k1jobs[c[0]])],
            "model node14_levers, 1,15 GHz")
    for name, j in jobs.items():
        gb = j[1][4]
        bom, price = asimov_cost(gb)
        add(name, 3, 1, gb, ASIMOV["w"], bom, price, cache[nl.jkey(j)], "javne brojke + pretpostavke (vidi zaglavlje)")
    for gp in (9000.0, 16500.0):
        add(f"GPU 2029 ({int(gp)} USD)", 3, 1, 96, nl.GPU["w"], None, gp, g, "trzisna cena")
    out = os.path.join(HERE, "results", "perf_per_cost.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    for r in rows:
        print(f"{r['device']:30} {r['card_w']:5} W BOM {str(r['bom_usd']):>6} cena {r['price_usd']:6} | "
              f"agenti {r['agents_8k']}/{r['agents_64k']}/{r['agents_alati 512']} | po 1000 USD "
              f"{r['agents_per_k_usd_8k']}/{r['agents_per_k_usd_64k']}/{r['agents_per_k_usd_alati 512']} | TCO/agent "
              f"{r['tco_ag_8k']}/{r['tco_ag_64k']}/{r['tco_ag_alati 512']}")
    print("->", out)


if __name__ == "__main__":
    main()
