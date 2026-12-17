#!/usr/bin/env python3
"""CRYODYNE(TM) korak 5c: ukupni trosak po agentu (TCO) za Duo i Quad na 22 i 14/16 nm prema GPU-u
za radne stanice iz 2029. (9-10. dec 2026)

TCO po agentu = (cena uredjaja + domacin + struja za N godina) / broj agenata (krug < 10 s).

Agenti: simulacija roja (swarm_sim, revc_sensitivity), iste softverske mere za sve uredjaje (osnova v3).
Cene kartica: BOM x marza + amortizacija maski i IP (revd_22nm.bom). Proizvodi: 64 GB po cipu (P-006).
22 nm: PHYS/COST iz revd_22nm.py. 14/16 nm: PHYS14/COST14, iste pretpostavke kao analiza cvora 14 nm
(8. dec 2026). Sve osim cene LPDDR5X (proverena 8. dec 2026) su PRETPOSTAVKE.

Izlaz:
  results/tco_3y.csv            osnovna tabela (3 godine, 24/7, bez domacina)
  results/tco_breakeven.csv     granicna cena GPU-a (iznad nje je K1 jeftiniji po agentu)
  results/tco_sensitivity.csv   osetljivost granicne cene na pretpostavke
  ../docs/tco/tables/*.tex      tabele i grafikon za PDF (generisani, ne prepisivati rucno; grafikon: tco_chart.py)
Pokretanje: python3 tco_3y.py
"""
import csv, math, os

import swarm_sim as s
import revc_sensitivity as r
import revd_22nm as d

HERE = os.path.dirname(os.path.abspath(__file__))
TEX = os.path.join(HERE, "..", "docs", "tco", "tables")

PHYS22, COST22 = dict(d.PHYS), dict(d.COST)
PHYS14 = dict(PHYS22, f_ghz=1.15, dens_7_to_22=3.0, sram_mm2_per_mb=1.0, phy_mm2_per_64bit=2.0,
              misc_mm2=35.0, pj_per_mac=0.40)
COST14 = dict(COST22, wafer_usd=6000.0, d0_per_cm2=0.10, nre_usd=9.0e6)

# osnovne vrednosti (pretpostavke)
BASE = dict(years=3, kwh=0.15, load=1.0, idle_frac=0.15, usd_per_gb=15.0, markup=1.8, pj14=0.40,
            host=False, volume=10000)
HOST = {"card": (1500.0, 75.0),     # deo radne stanice po slotu (USD, W), za Duo i GPU
        "quad": (600.0, 40.0)}      # ARM domacin u uredjaju Quad (nije u BOM-u revd_22nm)
GPU_PRICES = [9000, 12000, 16000]
GPU_W = 600.0
SCEN_NAMES = {"8k": "8k", "64k": "64k", "alati 512": "alati"}

PRODUCTS = [  # ime, cvor, nizova po cipu, cipova, tip domacina
    ("Duo 22 nm", 22, 48, 2, "card"),
    ("Quad 22 nm", 22, 48, 4, "quad"),
    ("Duo 14/16 nm", 14, 64, 2, "card"),
    ("Quad 14/16 nm", 14, 64, 4, "quad"),
]
GPUS = {"umereno": {"mm_tflops": 1512, "dram_gbs": 2330},
        "jako": {"mm_tflops": 2016, "dram_gbs": 2690, "dram_gb": 128}}


def use(node, cfg):
    d.PHYS.clear(); d.PHYS.update(PHYS22 if node == 22 else dict(PHYS14, pj_per_mac=cfg["pj14"]))
    d.COST.clear(); d.COST.update(COST22 if node == 22 else COST14)
    d.COST.update(usd_per_gb=cfg["usd_per_gb"], markup=cfg["markup"], volume=cfg["volume"])


def product_hw(node, arrays, chips, cfg):
    use(node, cfg)
    perf = d.chip_perf(arrays, 1024, 8533, 64)
    area = sum(d.die_area(arrays, 1024).values())
    w = chips * d.chip_power(perf) + d.PHYS["board_w"] + d.PHYS["board_w_per_extra_chip"] * (chips - 1)
    b = d.bom(arrays, chips, 1024, 64, area)
    return perf, area, w, b


def energy_usd(w, cfg):
    duty = cfg["load"] + (1 - cfg["load"]) * cfg["idle_frac"]
    return w / 1000 * 24 * 365 * cfg["years"] * cfg["kwh"] * duty


def tco_per_agent(price, w, agents, cfg, host_kind=None):
    hp, hw = HOST[host_kind] if (cfg["host"] and host_kind) else (0.0, 0.0)
    return (price + hp + energy_usd(w + hw, cfg)) / agents


def breakeven_gpu_price(t_ours, gpu_agents, cfg):
    """Cena GPU-a pri kojoj je njegov TCO po agentu jednak nasem."""
    hp, hw = HOST["card"] if cfg["host"] else (0.0, 0.0)
    return t_ours * gpu_agents - hp - energy_usd(GPU_W + hw, cfg)


def simulate_agents():
    r.NS[:] = sorted(set(r.NS + list(range(1088, 1601, 64))))
    ag = {}
    for g, patch in GPUS.items():
        ag["GPU " + g] = {sc: r.run(r.BASE, sc, ["RTX PRO 6000 96 GB"], var_patch={"rtx_pro_6000": patch})["RTX PRO 6000 96 GB"][1]
                          for sc in r.SCEN}
    for name, node, arrays, chips, _ in PRODUCTS:
        perf, _, _, _ = product_hw(node, arrays, chips, BASE)
        vn = "K1_TCO_" + name.replace(" ", "_").replace("/", "_")   # prefiks K1: simulator tada primenjuje K1 opcije (FP4 2x, STU, atencija K1)
        s.ALLV[vn] = dict(perf, chips=chips, note=name)
        s.DEVICES[name] = (vn, None, 50.0, 0.001, True)
        ag[name] = {sc: r.run(r.BASE, sc, [name])[name][1] for sc in r.SCEN}
        print(name, ag[name], flush=True)
    return ag


def evaluate(ag, cfg):
    """Za svaki proizvod: cena, snaga, TCO po agentu i granicna cena GPU-a (umereno, jako)."""
    out = []
    for name, node, arrays, chips, hk in PRODUCTS:
        perf, area, w, b = product_hw(node, arrays, chips, cfg)
        row = dict(proizvod=name, cvor=node, nizova=arrays, cipova=chips, povrsina_mm2=round(area),
                   snaga_w=round(w), bom_usd=round(b["bom_usd"]), cena_usd=round(b["price_usd"]))
        for sc in r.SCEN:
            t = tco_per_agent(b["price_usd"], w, ag[name][sc], cfg, hk)
            row[f"ag_{SCEN_NAMES[sc]}"] = ag[name][sc]
            row[f"tco_{SCEN_NAMES[sc]}"] = round(t, 1)
            for g in GPUS:
                row[f"granica_{g}_{SCEN_NAMES[sc]}"] = round(breakeven_gpu_price(t, ag["GPU " + g][sc], cfg))
        out.append(row)
    return out


def gpu_rows(ag, cfg):
    rows = []
    for g in GPUS:
        for p in GPU_PRICES:
            row = dict(proizvod=f"GPU 2029 {g}", cena_usd=p, snaga_w=GPU_W)
            for sc in r.SCEN:
                row[f"ag_{SCEN_NAMES[sc]}"] = ag["GPU " + g][sc]
                row[f"tco_{SCEN_NAMES[sc]}"] = round(tco_per_agent(p, GPU_W, ag["GPU " + g][sc], cfg, "card"), 1)
            rows.append(row)
    return rows


def write_csv(path, rows):
    keys = []
    for row in rows:
        keys += [k for k in row if k not in keys]
    with open(path, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=keys); wr.writeheader(); wr.writerows(rows)


def n(x, dec=0):
    """Broj u srpskom zapisu: tacka za hiljade, zarez za decimale."""
    s_ = f"{x:,.{dec}f}"
    return s_.replace(",", "X").replace(".", ",").replace("X", ".")


def k(x):
    return n(x / 1000, 1)


SENS = [  # (oznaka, grupa, izmena pretpostavki)
    ("osnova", "Osnova: 3 god., 0,15 USD/kWh, 24/7", {}),
    ("kwh010", "Struja 0,10 USD/kWh", dict(kwh=0.10)),
    ("kwh025", "Struja 0,25 USD/kWh", dict(kwh=0.25)),
    ("load50", "Opterećenje 50\\%", dict(load=0.5)),
    ("load25", "Opterećenje 25\\%", dict(load=0.25)),
    ("y5", "Pet godina umesto tri", dict(years=5)),
    ("mem12", "LPDDR5X 12 USD/GB", dict(usd_per_gb=12.0)),
    ("mem21", "LPDDR5X 21 USD/GB", dict(usd_per_gb=21.0)),
    ("mem6", "LPDDR5X 6 USD/GB (pad cena)", dict(usd_per_gb=6.0)),
    ("mk15", "Marža 1,5 umesto 1,8", dict(markup=1.5)),
    ("mk22", "Marža 2,2 umesto 1,8", dict(markup=2.2)),
    ("vol3k", "Serija 3.000 kom. (umesto 10.000)", dict(volume=3000)),
    ("host", "Sa domaćinom (računarom)", dict(host=True)),
    ("pj05", "14/16 nm: 0,50 pJ po MAC-u", dict(pj14=0.50)),
    ("pj06", "14/16 nm: 0,60 pJ po MAC-u", dict(pj14=0.60)),
]


def main():
    ag = simulate_agents()
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    os.makedirs(TEX, exist_ok=True)

    base = evaluate(ag, BASE)
    gpus = gpu_rows(ag, BASE)
    write_csv(os.path.join(HERE, "results", "tco_3y.csv"), base + gpus)
    write_csv(os.path.join(HERE, "results", "tco_breakeven.csv"), base)

    sens = []
    for key, label, patch in SENS:
        cfg = dict(BASE, **patch)
        for row in evaluate(ag, cfg):
            sens.append(dict(slucaj=key, opis=label, **row))
    write_csv(os.path.join(HERE, "results", "tco_sensitivity.csv"), sens)

    # ---------- LaTeX tabele ----------
    sc = ["8k", "64k", "alati"]
    with open(os.path.join(TEX, "products.tex"), "w") as f:
        for row in base:
            f.write(f"{row['proizvod']} & {row['nizova']} × {row['cipova']} & {n(row['povrsina_mm2'])} & {n(row['snaga_w'])} & "
                    f"{n(row['bom_usd'])} & {n(row['cena_usd'])} & " + " / ".join(str(row[f'ag_{x}']) for x in sc) + r" \\" + "\n")
        for g in GPUS:
            a = ag["GPU " + g]
            f.write(r"\addlinespace " if g == "umereno" else "")
            f.write(f"GPU 2029 {g} & — & — & 600 & — & 9–16 hilj. & " + " / ".join(str(a[x]) for x in r.SCEN) + r" \\" + "\n")

    with open(os.path.join(TEX, "tco_main.tex"), "w") as f:
        for row in base:
            f.write(f"{row['proizvod']} & {n(row['cena_usd'])} & {n(row['snaga_w'])} & " +
                    " & ".join(n(row[f'tco_{x}'], 1) for x in sc) + r" \\" + "\n")
        for g in GPUS:
            f.write(r"\addlinespace" + "\n")
            for row in [x for x in gpus if x["proizvod"].endswith(g)]:
                f.write(f"GPU {g} & {n(row['cena_usd'])} & 600 & " +
                        " & ".join(n(row[f'tco_{x}'], 1) for x in sc) + r" \\" + "\n")

    with open(os.path.join(TEX, "breakeven.tex"), "w") as f:
        for row in base:
            for g in GPUS:
                vals = [row[f"granica_{g}_{x}"] for x in sc]
                f.write((f"{row['proizvod']}" if g == "umereno" else "") + f" & {g} & " +
                        " & ".join(k(v) for v in vals) + f" & {k(min(vals))}–{k(max(vals))}" + r" \\" + "\n")
            if row is not base[-1]:
                f.write(r"\addlinespace" + "\n")

    with open(os.path.join(TEX, "sensitivity.tex"), "w") as f:
        for key, label, _ in SENS:
            rows = [x for x in sens if x["slucaj"] == key]
            cells = []
            for row in rows:
                vals = [row[f"granica_umereno_{x}"] for x in sc]
                cells.append(f"{k(min(vals))}–{k(max(vals))}")
            f.write((r"\rowcolor{pale}" if key == "osnova" else "") + f"{label} & " + " & ".join(cells) + r" \\" + "\n")

    import tco_chart; tco_chart.main()

    # ukratko u konzolu
    for row in base:
        print(row["proizvod"], row["cena_usd"], row["snaga_w"], [row[f"tco_{x}"] for x in sc],
              "granica umereno", [row[f"granica_umereno_{x}"] for x in sc], "jako", [row[f"granica_jako_{x}"] for x in sc])
    for key, label, _ in SENS:
        print(label, [(x["proizvod"], min(x[f"granica_umereno_{y}"] for y in sc), max(x[f"granica_umereno_{y}"] for y in sc))
                      for x in sens if x["slucaj"] == key])


if __name__ == "__main__":
    main()
