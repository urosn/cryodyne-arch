#!/usr/bin/env python3
"""CRYODYNE: koliko memorije roj stvarno koristi, i sta vredi Quad sa manje memorije. (13. dec 2026)

phase_util.py je pokazao da roj (Qwen3-Next 80B A3B, MXFP4, ~42 GB tezina) u radnoj tacki zauzima
57-94 GB od 512 GB na D-64 Quad, ALI samo uz deljeni prefiks (share=True: pocetni kontekst S0 se cuva
jednom za sve agente). Bez deljenja treba 118-339 GB. Memorija je ~87% troska delova kartice, pa je
kapacitet direktna poluga cene. Ovde: isti cip i ista propusnost (1024 bita LPDDR5X po cipu), samo manje
GB po cipu (64 umesto 128), sa i bez deljenog prefiksa; cena istom formulom (node14_levers.hw).
PRETPOSTAVKE: cena po GB ista za manje kapacitete (15 USD/GB; u stvarnosti je kod manjih cipova LPDDR5X
cesto VISA po GB); da LPDDR5X od 64 GB po cipu (1024 bita) postoje u potrebnoj brzini — PROVERITI.
Treca varijanta (dec 2026, prefix_share.py): deli se samo prvih 3072 tokena, koliko u proseku dele zahtevi
u produkcionom tragu alata i agenata Mooncake; ostatak pocetnog konteksta je privatan za svakog agenta.
GPU (96 GB) i Asimov-like dobijaju isto deljenje/nedeljenje prefiksa; Asimov-like ostaje na 288 GB.
Izlaz: results/capacity.csv. Pokretanje: python3 capacity.py
"""
import csv, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import node14_levers as nl       # noqa: E402
import revc_sensitivity as r     # noqa: E402
import phase_util as pu          # noqa: E402
import use_compute as uc         # noqa: E402

QUAD = [c for c in nl.CARDS if c[0] == "D-64 Quad"][0]


def quad_price(gb_per_chip):
    old = nl.LPDDR["gb"]; nl.LPDDR["gb"] = gb_per_chip
    try:
        h = nl.hw(QUAD, "14nm 1.15 GHz", "lpddr", nl.FP4X2_MAC_POWER, None)
    finally:
        nl.LPDDR["gb"] = old
    return h["bom"], h["price"]


def main():
    price = uc.prices()
    plan = []
    for share in (True, "3072", False):
        opt = [] if share is True else ([["share_tok", 3072]] if share == "3072" else [["share", False]])
        for gb in (128, 64):
            plan.append((share, f"K1 D-64 Quad, {gb * 4} GB", ["k1", [1.15, 64, 4, 1092.2, gb, list(opt)]], quad_price(gb)))
        for name, job in pu.devices()[1:]:
            plan.append((share, name, uc.job_with(job, opt), (None, price[name])))
    cache = nl.solve([p[2] for p in plan])
    rows = []
    for share, name, job, (bom, pr) in plan:
        a = cache[nl.jkey(job)]
        rows.append(dict(shared_prefix=share, device=name, bom_usd=round(bom) if bom else "", price_usd=round(pr),
                         **{f"agents_{k}": a[k] for k in r.SCEN},
                         **{f"per_k_usd_{k}": round(a[k] / pr * 1000, 1) for k in r.SCEN}))
    for x in rows:
        print(f"deljeni prefiks {str(x['shared_prefix']):5} {x['device']:24} cena {x['price_usd']:6} | agenti "
              f"{x['agents_8k']}/{x['agents_64k']}/{x['agents_alati 512']} | na 1000 USD "
              f"{x['per_k_usd_8k']}/{x['per_k_usd_64k']}/{x['per_k_usd_alati 512']}")
    out = os.path.join(HERE, "results", "capacity.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print("zapisano:", out)


if __name__ == "__main__":
    main()
