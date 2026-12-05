#!/usr/bin/env python3
"""CRYODYNE korak 7b: koliki saobracaj ide preko veze cip-cip (C2C) na kartici Duo u ZAJEDNICKOM radu,
za dva nacina podele modela izmedju dva cipa (model prvog reda, PRETPOSTAVKE):

- EP (paralelizam eksperata): svaki cip drzi pola eksperata; u svakom MoE sloju token ide na drugi cip
  i rezultat se vraca: 2 x hidden x 2 B (BF16) po tokenu po MoE sloju (pretpostavka: skoro svaki token
  ima bar jednog eksperta na drugom cipu - 10 aktivnih od 512).
- PP (protocni paralelizam): svaki cip drzi pola slojeva; token prelazi jednom: hidden x 2 B (+ isto nazad
  za MTP/proveru se zanemaruje). Uz mnogo agenata oba cipa su puna (dve grupe agenata u protoku).
- Uz kodiranje eksponenata po uzoru na LEXI (BF16 aktivacije ~1,39x manje, arXiv 2603.15589).

Protok tokena uzima se iz simulacije roja (step2/swarm_sim.py) za karticu Duo na granici broja agenata
(krug < 10 s). Vrsno opterecenje veze je vece od proseka; ovde se daje prosek i grubo 3x prosek kao vrh.
Izlaz: results/c2c.csv. Pokretanje: python3 c2c_model.py
"""
import csv, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "step2"))
import swarm_sim as s          # noqa: E402
import revc_sensitivity as r   # noqa: E402

POOLED = "K1-16C-640 Duo 256 GB"
N_AT = {"8k": 320, "64k": 160, "alati 512": 672}   # granica iz osnove (krug < 10 s)


def main():
    base = dict(s.OPT); rows = []
    h = s.MD["hidden"]; L = s.MX["n_layers"]; moe_l = s.MX["moe_layers"]
    ep_b = 2 * h * 2 * moe_l; pp_b = h * 2
    print(f"Po tokenu: EP {ep_b / 1e3:.0f} KB, PP {pp_b / 1e3:.1f} KB (BF16, hidden {h}, MoE slojeva {moe_l})")
    for sc, n in N_AT.items():
        s.OPT.clear(); s.OPT.update(base); s.OPT.update(r.BASE)
        for k, v in r.SCEN[sc].items():
            setattr(s, k, v)
        r.clear()
        res = s.simulate(POOLED, n)
        tok = res["turns_done"] * (s.NEW + s.GEN)          # tokena kroz model (obrada ulaza + generisanje)
        tps = tok / res["sim_time_s"]
        for name, b in (("EP", ep_b), ("EP + LEXI", ep_b / 1.39), ("PP", pp_b)):
            avg = tps * b / 1e9
            rows.append(dict(scenario=sc, agenata=n, tokena_s=round(tps), nacin=name, prosek_gbs=round(avg, 2), vrh_3x_gbs=round(3 * avg, 1)))
            print(f"  {sc:9} {n:4} agenata  {tps:7.0f} tok/s  {name:10} prosek {avg:6.2f} GB/s  vrh ~{3 * avg:6.1f} GB/s")
    s.OPT.clear(); s.OPT.update(base); r.clear()
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "c2c.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
