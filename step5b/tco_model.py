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


if __name__ == "__main__":
    main()
