#!/usr/bin/env python3
"""CRYODYNE korak 5b: TCO model kartice i servera.

Za svaku CRYODYNE karticu racuna cenu cipa (plocica, prinos, pakovanje), memorije, ploce, prodajnu
cenu i amortizaciju maski i IP licenci; za sve uredjaje (nase i konkurentske) racuna brzinu
dekodiranja istim modelom iz koraka 2a i glavnu meru: tokena/s za model od 80B po 1000 USD cene.

Napomena o postenom poredjenju: brzina konkurenata se racuna ISTIM roofline modelom (80% iskoriscenja
memorije), a ne iz objavljenih merenja. Ako konkurent u praksi postize manje, poredjenje je za njega
nepovoljnije od stvarnog; vazi i obrnuto. Pokretanje: python3 tco_model.py
"""
import csv, math, os, sys
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "step2"))
import arch_model as am  # noqa: E402

A = yaml.safe_load(open(os.path.join(HERE, "tco_assumptions.yaml")))
CFG = yaml.safe_load(open(os.path.join(HERE, "..", "step0", "workloads.yaml")))
VC = yaml.safe_load(open(os.path.join(HERE, "..", "step2", "variants.yaml")))
ALLV = dict(VC["variants"]); ALLV.update(VC["references"])
D = VC["defaults"]


def die_cost(die):
    n = A["nodes"][die["node"]]; a = die["area_mm2"]
    side = math.sqrt(a)
    gross = math.pi * 150 ** 2 / a - math.pi * 300 / math.sqrt(2 * a)      # klasicna formula za 300 mm plocicu
    yld = math.exp(-a / 100 * n["d0_per_cm2"])
    return n["wafer_usd"] / (gross * yld), gross, yld


def perf(vname, sid, ecc=False, mem_gb=None):
    v = dict(ALLV[vname])
    if mem_gb:
        v["dram_gb"] = mem_gb / v.get("chips", 1)
    if ecc:
        v["dram_gbs"] *= 1 - A["ecc"]["bandwidth_loss"]; v["dram_gb"] *= 1 - A["ecc"]["capacity_loss"]
    sc = next(s for s in CFG["scenarios"] if s["id"] == sid)
    md = CFG["models"][sc["model"]]
    r = am.eval_scenario(sc, md, am.model_extra(md), v, D, CFG)
    val = r["tok_s_seq"] if sid.startswith("P") else r["tok_s_total"]
    return val, r["fits"], r["ttft_s"]


def main():
    rows = []
    print("CRYODYNE kartice (cena memorije: osnova / raspon):")
    for name, p in A["products"].items():
        die = A["die"][p["die"]]; n = A["nodes"][die["node"]]
        dc, gross, yld = die_cost(die)
        chip = dc + A["package_test_usd"]
        for mk in ("low", "base", "high"):
            mem = p["mem_gb"] * A["memory_usd_per_gb"][mk]
            bom = p["chips"] * chip + mem + A["board_usd"][p["board"]]
            price = bom * A["markup"]
            for vol in A["volumes"]:
                nre = (n["masks_usd"] + n["ip_licenses_usd"]) / vol
                if mk == "base" and vol == A["volumes"][0]:
                    base_price = price + nre * A["markup"]
                rows.append(dict(device=name, kind="CRYODYNE", memory_case=mk, volume=vol,
                                 die_usd=round(dc), die_yield=round(yld, 2), chip_usd=round(chip),
                                 memory_usd=round(mem), bom_usd=round(bom), nre_per_card=round(nre),
                                 price_usd=round(price + nre * A["markup"])))
        print(f"  {name:26} cip ${chip:5.0f} (prinos {yld:.0%}), memorija ${p['mem_gb']*A['memory_usd_per_gb']['base']:5.0f}, "
              f"cena ~${base_price:6.0f} (raspon ${[r['price_usd'] for r in rows if r['device']==name and r['volume']==A['volumes'][0]][0]}"
              f"-${[r['price_usd'] for r in rows if r['device']==name and r['volume']==A['volumes'][0]][-1]})")
    # poredjenje: P3 (Qwen3-Next 80B, 128k) i P2 (Nemotron-H 56B, 128k)
    devices = []
    for name, p in A["products"].items():
        pr = next(r["price_usd"] for r in rows if r["device"] == name and r["memory_case"] == "base" and r["volume"] == A["volumes"][0])
        devices.append((name, p["variant"], pr, None))
    for name, c in A["competitors"].items():
        devices.append((name, c["variant"], c["price"], c.get("mem_gb")))
    out = []
    print(f"\n{'uredjaj':28}{'cena $':>8}{'P3 tok/s':>10}{'P3 /1000$':>11}{'P2 tok/s':>10}{'prompt 8k P2':>14}")
    for name, vn, price, mem in devices:
        p3, f3, _ = perf(vn, "P3", mem_gb=mem); p2, f2, tt = perf(vn, "P2", mem_gb=mem)
        m3 = p3 / price * 1000 if f3 else 0
        out.append(dict(device=name, price_usd=price, P3_tok_s=round(p3, 1) if f3 else "ne staje",
                        P3_tok_s_per_1000usd=round(m3, 1), P2_tok_s=round(p2, 1) if f2 else "ne staje",
                        P2_prompt8k_s=round(tt, 1)))
        print(f"{name:28}{price:>8}{(f'{p3:.0f}' if f3 else 'ne staje'):>10}{m3:>11.1f}{(f'{p2:.0f}' if f2 else 'ne staje'):>10}{tt:>13.1f}s")
    # server: 8 kartica, svaka sa svojom kopijom modela (D1: Qwen3-Next FP8, batch 64)
    s = A["server"]
    print("\nServer (8 kartica, svaka kartica svoja kopija modela; D1 = Qwen3-Next FP8, batch 64, kontekst 8k):")
    srv = []
    for name, p in A["products"].items():
        if p["chips"] < 2:
            continue
        pr = next(r["price_usd"] for r in rows if r["device"] == name and r["memory_case"] == "base" and r["volume"] == A["volumes"][0])
        d1, f1, _ = perf(p["variant"], "D1", ecc=True)
        total = s["cards"] * d1 if f1 else 0
        cost = s["cards"] * pr + s["host_usd"]
        srv.append((f"8 x {name} + ECC", cost, total))
    h, _, _ = perf("h100_sxm", "D1")
    srv.append(("8 x H100 (optimisticno: kao da model staje u 1 GPU)", s["h100_server_usd"], 8 * h))
    for n_, c, t in srv:
        print(f"  {n_:52} ${c:>8.0f}  {t:>8.0f} tok/s  {t / c * 1000:>6.1f} tok/s po 1000$")
    with open(os.path.join(HERE, "tco_cards.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    with open(os.path.join(HERE, "tco_comparison.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
    with open(os.path.join(HERE, "tco_server.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(["server", "cena_usd", "tok_s", "tok_s_po_1000usd"])
        w.writerows([[n_, round(c), round(t), round(t / c * 1000, 1)] for n_, c, t in srv])


def card_price(pname, usd_gb, volume=None):
    """Prodajna cena CRYODYNE kartice za zadatu cenu memorije (USD/GB) i seriju."""
    p = A["products"][pname]; die = A["die"][p["die"]]; n = A["nodes"][die["node"]]
    dc, _, _ = die_cost(die)
    bom = p["chips"] * (dc + A["package_test_usd"]) + p["mem_gb"] * usd_gb + A["board_usd"][p["board"]]
    nre = (n["masks_usd"] + n["ip_licenses_usd"]) / (volume or A["volumes"][0])
    return (bom + nre) * A["markup"], p["mem_gb"] * usd_gb / bom


def memory_sweep(prices):
    """Tabela: konkurentnost u zavisnosti od cene memorije.
    Mac Studio M5 Ultra 256 GB u dva slucaja: (a) Apple zadrzi cenu, (b) Apple prenese kupcima
    celu ustedu na sirovoj memoriji u odnosu na osnovnu cenu iz tco_assumptions.yaml."""
    base = A["memory_usd_per_gb"]["base"]
    mac = A["competitors"]["Mac Studio M5 Ultra 256 GB"]
    mac_tps, _, _ = perf(mac["variant"], "P3", mem_gb=mac["mem_gb"])
    rows = []
    print(f"{'USD/GB':>6} | " + " | ".join(f"{n} cena, udeo mem, tok/s/1000$" for n in A["products"]) + " | Mac fiks | Mac prenosi")
    for g in prices:
        line = [g]; vals = {}
        for name, p in A["products"].items():
            pr, share = card_price(name, g)
            tps, fits, _ = perf(p["variant"], "P3")
            m = tps / pr * 1000 if fits else 0
            vals[name] = m
            line += [round(pr), round(100 * share), round(m, 1)]
        mac_fix = mac_tps / mac["price"] * 1000
        mac_pass = mac_tps / (mac["price"] - mac["mem_gb"] * (base - g)) * 1000
        best = max(vals.values())
        line += [round(mac_fix, 1), round(mac_pass, 1), round(best / mac_fix, 2), round(best / mac_pass, 2)]
        rows.append(line)
        print(" | ".join(str(x) for x in line))
    hdr = ["usd_per_gb"]
    for n in A["products"]:
        hdr += [f"{n} cena", f"{n} udeo_memorije_%", f"{n} tok_s_po_1000usd"]
    hdr += ["Mac256 fiksna cena", "Mac256 prenosi ustedu", "najbolji K1 / Mac fiks", "najbolji K1 / Mac prenosi"]
    with open(os.path.join(HERE, "tco_memory_sweep.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(hdr); w.writerows(rows)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--mem-price", type=float, default=None, help="cena LPDDR5X u USD/GB (zamenjuje osnovnu)")
    ap.add_argument("--sweep", type=str, default=None, help="lista cena za tabelu, npr. 21,15,8,4")
    a = ap.parse_args()
    if a.mem_price is not None:
        A["memory_usd_per_gb"]["base"] = a.mem_price
    if a.sweep:
        memory_sweep([float(x) for x in a.sweep.split(",")])
    else:
        main()
