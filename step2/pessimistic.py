#!/usr/bin/env python3
"""CRYODYNE korak 2a: pesimisticki zbirni scenario (13. dec 2026).

Sve pretpostavke prioriteta 1 i 2 iz PRETPOSTAVKE.md istovremeno na nepovoljnoj strani raspona, na 14 nm
(D-48 Duo, D-64 Duo, D-64 Quad), uz iste formule i istu simulaciju roja kao node14_levers.py. Prvo se svaka
pretpostavka pomera sama (da se vidi pojedinacni uticaj), zatim sve zajedno.

Nepovoljne vrednosti (red u PRETPOSTAVKE.md):
  A1  MXFP4 aktivacije ne prolaze: K1 bez FP4 x2. Dve varijante: GPU zadrzava FP4 x2 (NVFP4 prodje, a MXFP4 ne;
      "strogo") ili ga gubi i GPU ("posteno").
  A2  LPDDR5X PHY samo 6400 MT/s (umesto 8533).
  A3  GPU 2029 kosta 9.000 USD (osnova node14_levers). Za poredjenje i 16.500 USD.
  A4  iskoriscenje DRAM-a 0,6 umesto 0,8 (samo K1: kontroler nije proveren; GPU je izmeren).
  B1  stanje u FP32 (FP16 ne prodje); vazi za oba uredjaja, jer je to osobina modela.
  B2  takt 0,90 GHz umesto 1,15 GHz.  B3  0,60 pJ po FP8 MAC-u pri 0,80 V (skalirano na 0,70 V).
  B4  LPDDR5X 19,5 USD/GB (+30 %).    B5  serija 3.000 umesto 10.000 (NRE 9 M USD).
  B6  efikasnost atencije 0,56 (izmerena bez preklapanja faza) umesto 0,76.
TCO ovde je samo za karticu (cena + struja kartice 3 godine, 0,15 USD/kWh, PUE 1,4), isto za K1 i GPU;
agent_tco.py racuna i domacina, pa se brojevi ne porede direktno sa tim fajlom.
Izlaz: results/pessimistic.csv (kes simulacija deli se sa node14_levers: results/node14_agents.json).
"""
import csv, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import node14_levers as nl   # noqa: E402

nl.OP["14nm 0.90 GHz hi"] = (14, 0.90, 0.70, 0.60 * (0.70 / 0.80) ** 2)
CARDS = nl.CARDS
GPU_PRICES = (9000.0, 16500.0)
KWH, PUE, YEARS = 0.15, 1.4, 3


def P(label, op="14nm 1.15 GHz", fp4=True, gpu_fp4=True, mts=8533, eff=1.0, state32=False, attn=None,
      usd_gb=15.0, volume=10000):
    opt = [] if fp4 else [("k1_fp4x2", False)]   # FP4 x2 je u osnovi (revc_sensitivity.BASE); prazno = isti kljuc kesa kao node14_levers
    gopt = []
    if not gpu_fp4:
        opt.append(("gpu_fp4x2", False)); gopt.append(("gpu_fp4x2", False))
    if state32:
        opt.append(("state_bits", 32)); gopt.append(("state_bits", 32))
    if attn:
        opt.append(("k1_attn_eff", attn))
    return dict(label=label, op=op, fp4=fp4, opt=tuple(opt), gopt=tuple(gopt), mts=mts, eff=eff,
                usd_gb=usd_gb, volume=volume)


WORST = dict(op="14nm 0.90 GHz hi", fp4=False, mts=6400, eff=0.6 / 0.8, state32=True, attn=0.56, usd_gb=19.5, volume=3000)
SCEN = [
    P("osnova: 14 nm 1,15 GHz, FP4 x2, 8533 MT/s"),
    P("A1 strogo: K1 bez FP4 x2, GPU zadrzava", fp4=False),
    P("A1 posteno: oba bez FP4 x2", fp4=False, gpu_fp4=False),
    P("A2: PHY 6400 MT/s", mts=6400),
    P("A4: iskoriscenje DRAM-a 0,6", eff=0.6 / 0.8),
    P("B1: stanje FP32 (oba)", state32=True),
    P("B2+B3: 0,90 GHz, 0,60 pJ pri 0,80 V", op="14nm 0.90 GHz hi"),
    P("B4+B5: memorija +30 %, serija 3.000", usd_gb=19.5, volume=3000),
    P("B6: atencija 0,56", attn=0.56),
    P("ZBIRNO strogo (A1 strogo, A2, A4, B1-B6)", **WORST),
    P("ZBIRNO posteno (A1 posteno, A2, A4, B1-B6)", gpu_fp4=False, **WORST),
    P("ZBIRNO bez A1 (FP4 x2 prodje)", **dict(WORST, fp4=True)),
    P("samo propusnost: A2 + A4", mts=6400, eff=0.6 / 0.8),
    P("ZBIRNO bez A2 i A4 (propusnost u redu)", **dict(WORST, mts=8533, eff=1.0)),
    P("ZBIRNO bez B4 i B5 (samo tehnika, cena u redu)", **dict(WORST, usd_gb=15.0, volume=10000)),
    P("UMERENO nepovoljno (A1 strogo, 7500 MT/s, DRAM 0,7, 0,60 pJ, atencija 0,66, memorija +15 %)",
      fp4=False, mts=7500, eff=0.7 / 0.8, op="14nm 1.15 GHz hi", attn=0.66, usd_gb=17.25),
]


def hw(card, sc):
    lp0, c0 = dict(nl.LPDDR), dict(nl.COST14)
    nl.LPDDR["mts"] = sc["mts"]
    nl.COST14.update(usd_per_gb=sc["usd_gb"], volume=sc["volume"])
    try:
        return nl.hw(card, sc["op"], "lpddr", nl.FP4X2_MAC_POWER if sc["fp4"] else 1.0, None)
    finally:
        nl.LPDDR.clear(); nl.LPDDR.update(lp0); nl.COST14.clear(); nl.COST14.update(c0)


def k1_job(card, sc):
    gbs = round(nl.LPDDR["bus"] * sc["mts"] / 8 / 1e3 * sc["eff"], 1)
    return ["k1", [nl.OP[sc["op"]][1], card[1], card[2], gbs, nl.LPDDR["gb"], [list(x) for x in sc["opt"]]]]


def gpu_job(sc):
    return ["gpu", [[list(x) for x in sc["gopt"]], 1.0]]


def tco_per_agent(price, watts, agents):
    energy = watts / 1000 * 24 * 365 * YEARS * KWH * PUE
    return (price + energy) / agents


def main():
    jobs = []
    for sc in SCEN:
        jobs.append(gpu_job(sc))
        jobs += [k1_job(c, sc) for c in CARDS]
    cache = nl.solve(jobs)
    keys = list(nl.r.SCEN)
    gm = lambda xs: math.exp(sum(math.log(x) for x in xs) / len(xs))
    rows = []
    for sc in SCEN:
        g = cache[nl.jkey(gpu_job(sc))]
        for c in CARDS:
            h = hw(c, sc)
            a = cache[nl.jkey(k1_job(c, sc))]
            row = dict(scenario=sc["label"], card=c[0], f_ghz=nl.OP[sc["op"]][1], card_w=round(h["w"]),
                       price_usd=round(h["price"]), **{f"agents_{k}": a[k] for k in keys},
                       **{f"gpu_{k}": g[k] for k in keys},
                       x_gpu_gmean=round(gm([a[k] / g[k] for k in keys]), 2),
                       per_w_x_gmean=round(gm([(a[k] / h["w"]) / (g[k] / nl.GPU["w"]) for k in keys]), 2))
            for gp in GPU_PRICES:
                k1t = [tco_per_agent(h["price"], h["w"], a[k]) for k in keys]
                gt = [tco_per_agent(gp, nl.GPU["w"], g[k]) for k in keys]
                row[f"tco_x_gpu{int(gp)}"] = round(gm([b / t for t, b in zip(k1t, gt)]), 2)   # >1: K1 jeftiniji po agentu
                row[f"tco_k1_8k_gpu{int(gp)}"] = round(k1t[0], 1)
                row[f"tco_gpu_8k_{int(gp)}"] = round(gt[0], 1)
            rows.append(row)
            print(f"{sc['label'][:46]:46} {c[0]:10} {row['card_w']:4} W {row['price_usd']:6} $ | "
                  f"{a['8k']:4}/{a['64k']:4}/{a['alati 512']:4} (GPU {g['8k']}/{g['64k']}/{g['alati 512']}) "
                  f"x{row['x_gpu_gmean']:.2f} /W x{row['per_w_x_gmean']:.2f} | TCO/agent x{row['tco_x_gpu9000']:.2f} "
                  f"(GPU 9k) x{row['tco_x_gpu16500']:.2f} (GPU 16,5k)", flush=True)
    out = os.path.join(HERE, "results", "pessimistic.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print("zapisano:", out)


if __name__ == "__main__":
    main()
