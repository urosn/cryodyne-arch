#!/usr/bin/env python3
"""CRYODYNE: poluge koje menjaju odnos racunanja i memorije, i da li od njih K1 dobija vise od konkurencije.
(13. dec 2026)

Polazi od phase_util.py: u radnoj tacki ~90% vremena su spojeni koraci sa obradom ulaza; 8k je vezan za
memoriju (na K1 i GPU), a 64k i "alati 512" su vezani za racunanje (64k: atencija; alati 512: rekurencija).
Za svaku polugu se ponovo trazi najveci broj agenata (isti kriterijumi, swarm_sim.max_ok) i racuna
broj agenata na 1000 USD, sa cenama iz results/perf_per_cost.csv (K1 D-64 Quad, Asimov-like 288 GB, GPU 9.000 USD).

Poluge (PRETPOSTAVKE, oznacene):
  M5, M7   vise spekulativnih predloga (MTP): 5 i 7 umesto 3. Prihvatanje iz geometrijskog modela sa
           verovatnocom prihvatanja po tokenu 0,7, koja daje osnovu 3 -> 2,53 (u modelu 2,5):
           5 -> 2,94; 7 -> 3,14. Za sve uredjaje.
  KV4      KV kes u NVFP4 (4,5 bita). Za sve.
  SP24     2:4 retke tezine (ubrzanje GEMM-a 1,6, bajtovi eksperata 0,75). Za sve.
  TOPK     retka atencija top-2048 (model kao DeepSeek DSA; zahteva takav model). Za sve.
  REC/2    samo K1: rekurencija u obradi ulaza dvostruko efikasnija (fit 10,07 + 966/T -> 5,04 + 483/T).
           Ovo je zadatak za kompajler i ISA (Q-025 / xcc), nije izmereno.
  ATT.9    samo K1: atencija u obradi ulaza 0,76 -> 0,90.
  VPU2     samo K1: vektorska jedinica (VPU) 2x jaca. phase_util.py pokazuje da je u "alati 512" najveci deo
           racunanja rekurencija u DEKODIRANJU na VPU (stanje svakog agenta za svaki token, x2 zbog MTP provere),
           a ne rekurencija u obradi ulaza na nizovima. Povrsina: ~+12 mm2 po cipu na 14 nm (procena, ~3%).
  OVL      VPU radi paralelno sa nizovima (vreme racunanja = max umesto zbira). Model je do sada SABIRAO
           vreme nizova i VPU-a za sve uredjaje (konzervativno). "OVL svi" daje isto i GPU-u i Asimov-u.
Asimov-like je modelovan kao "K1 sa njegovim brojkama", pa u K1-only polugama NE dobija nista (to je
njegov dizajn, o kome ne znamo dovoljno). Izlaz: results/use_compute.csv. Pokretanje: python3 use_compute.py
"""
import csv, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import node14_levers as nl       # noqa: E402
import revc_sensitivity as r     # noqa: E402
import phase_util as pu          # noqa: E402

ALL = [  # (oznaka, opcije za sve, opcije samo za K1 Quad)
    ("osnova", [], []),
    ("M5: 5 predloga, 2,94", [["mtp_draft", 5], ["mtp_accept", 2.94]], []),
    ("M7: 7 predloga, 3,14", [["mtp_draft", 7], ["mtp_accept", 3.14]], []),
    ("KV4: KV u NVFP4", [["kv_bits", 4.5]], []),
    ("SP24: 2:4 retke tezine", [["k1_sparse", 1.6], ["gpu_sparse", 1.6]], []),
    ("TOPK: retka atencija 2048", [["topk", 2048]], []),
    ("REC/2: K1 rekurencija 2x", [], [["k1_rec_pf_fit", [5.035, 483]]]),
    ("ATT.9: K1 atencija 0,90", [], [["k1_attn_eff", 0.90]]),
    ("REC/2 + ATT.9 (samo K1)", [], [["k1_rec_pf_fit", [5.035, 483]], ["k1_attn_eff", 0.90]]),
    ("VPU2: K1 vektorska jedinica 2x", [], [["k1_vec_scale", 2.0]]),
    ("OVL: K1 VPU paralelno sa nizovima", [], [["k1_vec_overlap", True]]),
    ("OVL svi: VPU paralelno (i GPU, Asimov)", [["k1_vec_overlap", True], ["gpu_vec_overlap", True]], []),
    ("VPU2 + OVL (K1)", [], [["k1_vec_scale", 2.0], ["k1_vec_overlap", True]]),
    ("VPU2 + OVL (K1) + M5 (svi)", [["mtp_draft", 5], ["mtp_accept", 2.94]], [["k1_vec_scale", 2.0], ["k1_vec_overlap", True]]),
    ("KV4+SP24 (svi) + OVL (svi) + VPU2 (K1)", [["kv_bits", 4.5], ["k1_sparse", 1.6], ["gpu_sparse", 1.6],
                                               ["k1_vec_overlap", True], ["gpu_vec_overlap", True]], [["k1_vec_scale", 2.0]]),
    ("sve zajedno (M5+KV4+SP24+REC/2+ATT.9)", [["mtp_draft", 5], ["mtp_accept", 2.94], ["kv_bits", 4.5],
                                              ["k1_sparse", 1.6], ["gpu_sparse", 1.6]],
     [["k1_rec_pf_fit", [5.035, 483]], ["k1_attn_eff", 0.90]]),
]


def prices():
    p = {}
    for row in csv.DictReader(open(os.path.join(HERE, "results", "perf_per_cost.csv"))):
        p[row["device"]] = float(row["price_usd"])
    return {"K1 D-64 Quad 14 nm": p["D-64 Quad (K1 14 nm)"], "Asimov-like 288 GB": p["Asimov-like 3 nm, 288 GB"],
            "GPU 2029": 9000.0}


def job_with(job, opts):
    kind, key = job
    if kind == "gpu":
        return ["gpu", [sorted(key[0] + opts), key[1]]]
    return ["k1", key[:5] + [sorted(key[5] + opts)]]


def main():
    devs = pu.devices(); price = prices()
    plan = []
    for lab, both, k1only in ALL:
        for name, job in devs:
            gopt = [o for o in both if not o[0].startswith("k1_")] if job[0] == "gpu" else [o for o in both if not o[0].startswith("gpu_")]
            extra = k1only if name.startswith("K1") else []
            plan.append((lab, name, job_with(job, gopt + extra)))
    cache = nl.solve([j for _, _, j in plan])
    rows = []
    base = {}
    for lab, name, j in plan:
        a = cache[nl.jkey(j)]
        per = {k: a[k] / price[name] * 1000 for k in r.SCEN}
        if lab == "osnova":
            base[name] = a
        row = dict(lever=lab, device=name, price_usd=round(price[name]),
                   **{f"agents_{k}": a[k] for k in r.SCEN}, **{f"per_k_usd_{k}": round(per[k], 1) for k in r.SCEN},
                   **{f"gain_{k}": round(a[k] / base[name][k], 2) for k in r.SCEN})
        rows.append(row)
    print(f"{'poluga':40} {'uredjaj':20} {'agenti 8k/64k/alati':>20} {'na 1000 USD':>20} {'dobitak':>18}")
    for x in rows:
        print(f"{x['lever']:40} {x['device']:20} {x['agents_8k']:>6}/{x['agents_64k']:<5}/{x['agents_alati 512']:<6} "
              f"{x['per_k_usd_8k']:>6}/{x['per_k_usd_64k']:<5}/{x['per_k_usd_alati 512']:<6} "
              f"x{x['gain_8k']}/{x['gain_64k']}/{x['gain_alati 512']}")
    out = os.path.join(HERE, "results", "use_compute.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print("zapisano:", out)


if __name__ == "__main__":
    main()
