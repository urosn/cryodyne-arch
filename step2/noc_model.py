#!/usr/bin/env python3
"""CRYODYNE korak 2a-NoC: opterecenje veza mreze na cipu (network-on-chip) za K1.

Mreza: 4 x 4 rutera (2D mesh), usmeravanje po dimenzijama (XY: prvo vodoravno, pa uspravno).
Memorijski ulazi (ports) su dodatni cvorovi prikaceni na ivicne rutere.

Tokovi po koraku dekodiranja (iz arch_model.eval_scenario, za varijantu K1):
  - tezine:  memorija -> svako polje, ravnomerno (1/16 po polju)
  - KV:      memorija -> polja, ravnomerno (glave atencije raspodeljene po poljima)
  - stanje:  memorija <-> polja, citanje i upis (deo koji nije u SRAM-u)
  - aktivacije: all-gather izlaza svakog podsloja izmedju svih polja
Svaki tok se pretvara u GB/s deljenjem sa trajanjem koraka.

Rasporedi memorijskih ulaza:
  A  - sadasnji crtez: tezine u kolone 0 i 1, stanje u kolonu 2, KV u kolonu 3 (sve dole)
  B  - zajednicki memorijski sloj dole, 4 ulaza (po jedan u svaku kolonu)
  C  - PHY na dve ivice: 4 ulaza dole i 4 gore; polja iz redova 0-1 citaju gore, 2-3 dole

Rezultat: najopterecenija veza (GB/s, u jednom smeru) i potrebna sirina veze u bajtima po taktu
na 1 GHz uz 70% iskoriscenja veze (pretpostavka). Pokretanje: python3 noc_model.py
"""
import csv, os, sys
from collections import defaultdict
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import arch_model as am  # noqa: E402

N = 4
CLK_GHZ = 1.0
LINK_EFF = 0.70      # assumption: iskoriscenje veze (zaglavlja, arbitraza)


def xy_path(src, dst):
    """Lista usmerenih veza ((x,y)->(x,y)) za XY usmeravanje izmedju dva rutera."""
    (x, y), (tx, ty) = src, dst
    links = []
    while x != tx:
        nx = x + (1 if tx > x else -1); links.append(((x, y), (nx, y))); x = nx
    while y != ty:
        ny = y + (1 if ty > y else -1); links.append(((x, y), (x, ny))); y = ny
    return links


def ports_for(layout):
    """Vraca: dict vrsta_saobracaja -> funkcija(tile) -> (ime_ulaza, ruter_ulaza)."""
    bottom = {c: (f"B{c}", (c, N - 1)) for c in range(N)}
    top = {c: (f"T{c}", (c, 0)) for c in range(N)}
    if layout == "A":
        return {"w": lambda t: bottom[0] if t[0] in (0, 2) else bottom[1],
                "st": lambda t: bottom[2], "kv": lambda t: bottom[3]}
    if layout == "B":
        f = lambda t: bottom[t[0]]
        return {"w": f, "st": f, "kv": f}
    if layout == "C":
        f = lambda t: (top if t[1] < N // 2 else bottom)[t[0]]
        return {"w": f, "st": f, "kv": f}
    raise ValueError(layout)


def link_loads(layout, rates, act_rate):
    """rates: GB/s po vrsti {'w','kv','st_rd','st_wr'} ukupno za ceo cip."""
    load = defaultdict(float)
    tiles = [(x, y) for y in range(N) for x in range(N)]
    P = ports_for(layout)
    for t in tiles:
        for kind, key in (("w", "w"), ("kv", "kv"), ("st_rd", "st"), ("st_wr", "st")):
            r = rates[kind] / len(tiles)
            if r == 0:
                continue
            pname, prouter = P[key](t)
            if kind == "st_wr":                      # upis: polje -> ulaz
                for l in xy_path(t, prouter):
                    load[l] += r
                load[(prouter, pname)] += r
            else:                                    # citanje: ulaz -> polje
                load[(pname, prouter)] += r
                for l in xy_path(prouter, t):
                    load[l] += r
    # all-gather aktivacija: svako polje salje svoj deo svim ostalima (unicast, gornja procena)
    for s in tiles:
        for d in tiles:
            if s != d:
                for l in xy_path(s, d):
                    load[l] += act_rate / len(tiles)
    return load


def main():
    cfg = yaml.safe_load(open(os.path.join(HERE, "..", "step0", "workloads.yaml")))
    vc = yaml.safe_load(open(os.path.join(HERE, "variants.yaml")))
    d = vc["defaults"]
    k1 = dict(vc["variants"]["V7_computecentric"])          # K1 = V7: 128 TFLOPS, 32 MB, 546 GB/s
    scen = ["P2", "P3", "P7", "D1", "D3"]
    rows = []
    for sb in (32, 16):
        c2 = dict(cfg); c2["state_bits"] = sb
        for sid in scen:
            sc = next(s for s in cfg["scenarios"] if s["id"] == sid)
            md = cfg["models"][sc["model"]]
            mx = am.model_extra(md)
            r = am.eval_scenario(sc, md, mx, k1, d, c2)
            t = r["step_ms"] / 1e3
            rates = {"w": r["w_GB"] / t, "kv": r["kv_GB"] / t,
                     "st_rd": r["st_GB"] / 2 / t, "st_wr": r["st_GB"] / 2 / t}
            # aktivacije: hidden bajtova (FP8) po podsloju po sekvenci, svako polje dobija ceo vektor
            act = md["hidden"] * 1 * mx["n_layers"] * sc["batch"] * sc.get("branches", 1) / 1e9 / t
            for lay in ("A", "B", "C"):
                ld = link_loads(lay, rates, act)
                worst_l, worst = max(ld.items(), key=lambda kv: kv[1])
                mesh = {k: v for k, v in ld.items() if isinstance(k[0], tuple) and isinstance(k[1], tuple)}
                worst_mesh = max(mesh.values())
                port = max(v for k, v in ld.items() if not (isinstance(k[0], tuple) and isinstance(k[1], tuple)))
                need_b = worst_mesh / (CLK_GHZ * LINK_EFF)
                rows.append(dict(state_bits=sb, scenario=sid, layout=lay,
                                 dram_GBs=round(sum(rates.values()), 1), act_GBs=round(act, 2),
                                 worst_mesh_link_GBs=round(worst_mesh, 1), worst_port_GBs=round(port, 1),
                                 need_bytes_per_clk_1GHz=round(need_b), worst_link=str(worst_l)))
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "noc_loads.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print(f"{'stanje':>6} {'scen':>4} {'rasp':>4} {'DRAM GB/s':>9} {'max veza':>9} {'max ulaz':>9} {'B/takt':>7}")
    for r in rows:
        print(f"{r['state_bits']:>6} {r['scenario']:>4} {r['layout']:>4} {r['dram_GBs']:>9} "
              f"{r['worst_mesh_link_GBs']:>9} {r['worst_port_GBs']:>9} {r['need_bytes_per_clk_1GHz']:>7}")


if __name__ == "__main__":
    main()


def k1_sensitivity():
    """Koliko se brzina K1 menja ako se pretpostavke pomere (ne obuhvata NoC; NoC je dimenzionisan u rasporedu C)."""
    cfg = yaml.safe_load(open(os.path.join(HERE, "..", "step0", "workloads.yaml")))
    vc = yaml.safe_load(open(os.path.join(HERE, "variants.yaml")))
    base_d = vc["defaults"]
    k1 = dict(vc["variants"]["V7_computecentric"])
    cases = [
        ("osnova K1", {}, {}, {}),
        ("iskoriscenje DRAM 0.6", {}, {"dram_eff": 0.6}, {}),
        ("iskoriscenje DRAM 0.9", {}, {"dram_eff": 0.9}, {}),
        ("PHY 6400 MT/s", {"dram_gbs": 410}, {}, {}),
        ("PHY 3200 MT/s", {"dram_gbs": 205}, {}, {}),
        ("stanje FP16", {}, {}, {"state_bits": 16}),
        ("fiksni trosak 3 us/podsloj", {"layer_overhead_us": 3.0}, {}, {}),
        ("racunanje 0.4 iskoriscenje", {}, {"mm_eff": 0.4}, {}),
        ("takt -20% (racunanje)", {"mm_tflops": 102, "vec_tflops": 12.8}, {}, {}),
        ("KV u FP8", {}, {}, {"kv_bits": 8}),
        ("kartica sa 2 cipa", {"chips": 2}, {}, {}),
    ]
    scen = ["P1", "P2", "P3", "P4", "P7", "D1", "D3"]
    base = {}
    out = []
    for label, vo, do, co in cases:
        v = dict(k1); v.update(vo); dd = dict(base_d); dd.update(do); c2 = dict(cfg); c2.update(co)
        vals = []
        for sid in scen:
            sc = next(s for s in cfg["scenarios"] if s["id"] == sid)
            md = cfg["models"][sc["model"]]
            r = am.eval_scenario(sc, md, am.model_extra(md), v, dd, c2)
            vals.append(r["tok_s_seq"] if sid.startswith("P") else r["tok_s_total"])
        sc = next(s for s in cfg["scenarios"] if s["id"] == "P2"); md = cfg["models"][sc["model"]]
        ttft = am.eval_scenario(sc, md, am.model_extra(md), v, dd, c2)["ttft_s"]
        if label == "osnova K1":
            base = dict(zip(scen, vals)); base["ttft"] = ttft
        pct = [100 * (x / base[s] - 1) for x, s in zip(vals, scen)]
        out.append([label] + [round(x, 1) for x in vals] + [round(ttft, 1)] + [round(p) for p in pct] + [round(100 * (ttft / base["ttft"] - 1))])
    hdr = ["slucaj"] + scen + ["TTFT_P2_s"] + [f"{s}_%" for s in scen] + ["TTFT_%"]
    with open(os.path.join(HERE, "results", "k1_sensitivity.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(hdr); w.writerows(out)
    print(f"{'slucaj':30}" + "".join(f"{s:>7}" for s in scen) + f"{'TTFT':>7}")
    for o in out:
        print(f"{o[0]:30}" + "".join(f"{p:>+7d}" for p in o[9:16]) + f"{o[16]:>+7d}" if o[0] != "osnova K1"
              else f"{o[0]:30}" + "".join(f"{x:>7.0f}" for x in o[1:8]) + f"{o[8]:>7.1f}")


if __name__ == "__main__" and "--sens" in sys.argv:
    k1_sensitivity()
