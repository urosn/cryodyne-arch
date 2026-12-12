#!/usr/bin/env python3
"""CRYODYNE korak 5d: CAPEX, OPEX i TCO po agentu, i brzina / energija po tokenu, za hibridni model
(Qwen3-Next, STU.GDN) i za cist transformer iste velicine. K1 na 14 nm prema GPU-u iz 2029, FuriosaAI RNGD
i Positron Asimov. (12. dec 2026, TASKS 82)

Agenti: simulacija roja (swarm_sim + revc_sensitivity, osnova ISA 0.3.8/0.3.9, kao node14_levers.py).
Kartice K1: povrsina, snaga i cena iz node14_levers.hw (14 nm, PHYS14/COST14, marza 1,8, NRE / 10.000).
C2 i C5: iste poluge kao node14_levers (C2 = 14 nm 0,9 GHz + FP4 2x + gating + LPDDR 4,5 pJ; C5 = 96 nizova,
0,75 GHz, 0,65 V). Ista simulacija daje broj agenata za osnovnu karticu i C2 (C2 menja samo snagu).

"Cist transformer" = Qwen3-Next 80B-A3B kod koga je svih 48 slojeva puna atencija (GQA 2 KV glave x 256),
isti MoE i isti broj parametara aktivnog dela - hipoteticki model koji izoluje "bonus hibrida".

RNGD i Asimov: javne specifikacije (izvori u docs/agent_tco/README.md); sve sto nije objavljeno (vektorska
snaga, cena Asimova, snaga kartice) je PRETPOSTAVKA i oznaceno. Oba nemaju rekurentnu jedinicu (opsta
putanja, kao GPU). RNGD nema FP4 x FP4 (radi u FP8); Asimov ima NVFP4 (pretpostavljeno 2x FP8).
RNGD (48 GB) ne moze da drzi tezine Qwen3-Next (~42 GB MXFP4 + KV) - racuna se par kartica (2x RNGD).

Izlaz: results/agent_tco.csv, results/agent_tco_agents.json (kes), results/agent_tco_sens.csv
Pokretanje: python3 agent_tco.py   (4 procesa, ~15 min prvi put)
"""
import copy, csv, json, math, os, sys
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import swarm_sim as s            # noqa: E402
import revc_sensitivity as r     # noqa: E402
import arch_model as am          # noqa: E402
import node14_levers as nl       # noqa: E402

CACHE = os.path.join(HERE, "results", "agent_tco_agents.json")

# ---------------- modeli ----------------
HYB = "qwen3_next_80b_a3b"
MODELS = {"hibrid": HYB, "transformer": HYB + "_all_attention"}


def model_dict(key):
    md = copy.deepcopy(s.CFG["models"][HYB])
    if key == "transformer":
        md["family"] = "transformer_moe (hipoteticki: Qwen3-Next, svi slojevi puna atencija)"
        md["layers"] = {"attention": 48}
        md.pop("gated_deltanet")
    return md


def set_model(key):
    s.MD = model_dict(key)
    s.MX = am.model_extra(s.MD)
    s.WEIGHTS_GB = (s.MX["body_total"] * s.CFG["formats"][s.FMT] + s.MX["emb"] * s.CFG["embedding_bits"]) / 8 / 1e9
    r.clear()


# ---------------- uredjaji ----------------
# Konkurenti kao varijante simulacije (ime ne pocinje sa "K1" ni "rtx": nema K1 mera ni GPU FP4 2x).
COMP = {
    "RNGD x2": dict(var=dict(mm_tflops=512, vec_tflops=64, rec_unit=False, sram_mb=256, state_fabric=False,
                             dram_gbs=1536, dram_gb=48, layer_overhead_us=4.0, chips=2),
                    pcie=50.0, w=2 * 180.0, price=2 * 10000.0, slots=2,
                    note="2 kartice: 512 TF FP8, 48 GB HBM3 1,5 TB/s, 180 W, 256 MB SRAM (Furiosa); cena ~10k/kartica (neformalno, Hot Chips 2024)"),
    "Asimov": dict(var=dict(mm_tflops=2 * 1049, vec_tflops=100, rec_unit=False, sram_mb=0, state_fabric=False,
                            dram_gbs=3000, dram_gb=864, layer_overhead_us=4.0, chips=1),
                   pcie=50.0, w=400.0, price=30000.0, slots=1,
                   note="1 cip: niz 512x512 na 2 GHz (~1 PF FP8, NVFP4 2x pretp.), 864 GB LPDDR5X ~3 TB/s, 400 W (Positron); cena PRETPOSTAVKA"),
}
GPU = dict(mm_tflops=1512, dram_gbs=2330)       # "2029 umereno", kao node14_levers
GPU_PRICE, GPU_PRICE_LO = 16500.0, 9000.0        # ulica dec 2026 / model "2029"
K1_OP = "14nm 0.90 GHz"
C_MAC = nl.FP4X2_MAC_POWER * 0.85

# (oznaka, vrsta, kljuc simulacije, ...)
ROWS = [
    ("D-48 Duo", "k1", ("D-48 Duo", 48, 2), K1_OP, nl.FP4X2_MAC_POWER, None),
    ("D-64 Duo", "k1", ("D-64 Duo", 64, 2), K1_OP, nl.FP4X2_MAC_POWER, None),
    ("D-64 Quad", "k1", ("D-64 Quad", 64, 4), K1_OP, nl.FP4X2_MAC_POWER, None),
    ("D-48 Duo C2", "k1", ("D-48 Duo", 48, 2), K1_OP, C_MAC, 4.5),
    ("D-64 Duo C2", "k1", ("D-64 Duo", 64, 2), K1_OP, C_MAC, 4.5),
    ("D-64 Quad C2", "k1", ("D-64 Quad", 64, 4), K1_OP, C_MAC, 4.5),
    ("D-96 Duo C5", "k1", ("D-96 Duo", 96, 2), "14nm 0.75 GHz", C_MAC, 4.5),
    ("D-96 Quad C5", "k1", ("D-96 Quad", 96, 4), "14nm 0.75 GHz", C_MAC, 4.5),
    ("GPU 2029 600 W", "gpu", 1.0, 600.0, GPU_PRICE, None),
    ("GPU 2029 Max-Q 300 W", "gpu", nl.GPU_MAXQ["mm_scale"], 300.0, GPU_PRICE, None),
    ("RNGD x2", "comp", "RNGD x2", None, None, None),
    ("Asimov", "comp", "Asimov", None, None, None),
]

# ---------------- server i struja (PRETPOSTAVKE) ----------------
SERVER = dict(usd_per_slot=3750.0, w_per_slot=125.0)   # 8 slotova: 2 CPU, 1 TB DDR5 (izbacivanje stanja), NIC, kuciste ~30k USD, ~1 kW bez kartica
SLOTS = {"Duo": 1, "Quad": 2, "GPU": 1}                # Quad = ploca dvostruke sirine (2 slota)
BASE = dict(years=3, kwh=0.15, pue=1.4, load=1.0, idle_frac=0.15, colo_kw_month=0.0, gpu_price=GPU_PRICE,
            asimov_price=30000.0, rngd_price=10000.0)
SENS = [
    ("osnova", "Osnova: 3 god., 0,15 USD/kWh, PUE 1,4, 24/7, GPU 16.500 USD", {}),
    ("gpu9k", "GPU 9.000 USD (pad cene do 2029)", dict(gpu_price=GPU_PRICE_LO)),
    ("kwh010", "Struja 0,10 USD/kWh", dict(kwh=0.10)),
    ("kwh025", "Struja 0,25 USD/kWh", dict(kwh=0.25)),
    ("pue12", "PUE 1,2 (tecno hladjenje)", dict(pue=1.2)),
    ("load50", "Opterecenje 50 %", dict(load=0.5)),
    ("y5", "Pet godina", dict(years=5)),
    ("colo", "Kolokacija 150 USD po kW mesecno", dict(colo_kw_month=150.0)),
    ("asimov20", "Asimov 20.000 USD po cipu", dict(asimov_price=20000.0)),
    ("asimov45", "Asimov 45.000 USD po cipu", dict(asimov_price=45000.0)),
]
SCN = {"8k": "8k", "64k": "64k", "alati 512": "alati"}


# ---------------- simulacija ----------------
def _job(job):
    model, kind, key = job
    set_model(model)
    r.NS[:] = sorted(set(r.NS + list(range(1088, 1601, 64))))
    if kind == "gpu":
        vname, dev, patch = "rtx_pro_6000", "RTX PRO 6000 96 GB", {"rtx_pro_6000": dict(mm_tflops=GPU["mm_tflops"] * key,
                                                                                         dram_gbs=GPU["dram_gbs"])}
    elif kind == "comp":
        c = COMP[key]
        vname, dev, patch = "CMP_" + key.replace(" ", "_"), key, None
        s.ALLV[vname] = dict(c["var"])
        s.DEVICES[dev] = (vname, None, c["pcie"], 0.005, True)
    else:
        f, arrays, chips, gbs, gb = key
        perf = dict(mm_tflops=arrays * 4096 * 2 * f / 1e3, vec_tflops=8 * 128 / 3 * (arrays // 2) * f / 1e3, rec_unit=True,
                    sram_mb=arrays * 1.25, state_fabric=False, dram_gbs=gbs, dram_gb=gb, layer_overhead_us=0.5)
        vname, dev, patch = "K1_X", "K1 X", None
        s.ALLV[vname] = dict(perf, chips=chips)
        s.DEVICES[dev] = (vname, None, 50.0, 0.001, True)
    out = {}
    for sc in r.SCEN:
        # max_ok + red pri najvecem broju agenata (krug < 10 s), i odziv pri malom opterecenju (8 agenata)
        saved = dict(s.OPT); g0 = {k: getattr(s, k) for k in ("S0", "NEW", "GEN", "TOOL_MIN", "TOOL_MAX")}
        v0 = {k: dict(v) for k, v in s.ALLV.items()}
        s.OPT.update(r.BASE)
        for k, v in r.SCEN[sc].items():
            setattr(s, k, v)
        for vn, p in (patch or {}).items():
            s.ALLV[vn].update(p)
        r.clear()
        b1, b2, rows = s.max_ok(dev, r.NS)
        at = next((x for x in rows if x["agents"] == b2), None)
        lo = s.simulate(dev, 8)
        okey = tuple(sorted(s.OPT.items()))
        ctx = s.S0 + 4096
        one = s.OPT["mtp_accept"] / s.step_s(vname, None, 1, ctx, okey)     # jedan agent sam na uredjaju
        out[sc] = dict(agents=b2, agents_ttft1s=b1, tok_s=at["tok_s_total"] if at else 0,
                       p50_ttft=at["p50_ttft_s"] if at else None, p95_ttft=at["p95_ttft_s"] if at else None,
                       p95_turn=at["p95_turn_s"] if at else None, ttft8_p50=lo["p50_ttft_s"], ttft8_p95=lo["p95_ttft_s"],
                       tok_s_1agent=round(one, 1), weights_gb=round(s.WEIGHTS_GB, 1))
        s.OPT.clear(); s.OPT.update(saved)
        for k, v in g0.items():
            setattr(s, k, v)
        for k, v in v0.items():
            s.ALLV[k].clear(); s.ALLV[k].update(v)
        r.clear()
    return job, out


def sim_key(model, row):
    _, kind, key, op, *_ = row
    if kind == "k1":
        h = nl.hw(key, op)
        return [model, "k1", [nl.OP[op][1], key[1], key[2], round(h["gbs"], 1), h["gb"]]]
    return [model, kind, key]


def jk(j):
    return json.dumps(j, sort_keys=True)


def solve():
    jobs = [sim_key(m, row) for m in MODELS for row in ROWS]
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    todo = [j for j in dict.fromkeys(jk(j) for j in jobs) if j not in cache]
    if todo:
        print(f"simulacija: {len(todo)} pokretanja", flush=True)
        with Pool(4) as p:
            for job, res in p.imap_unordered(_job, [json.loads(t) for t in todo]):
                cache[jk(job)] = res
                print("  gotovo", job, {k: (v["agents"], v["tok_s"]) for k, v in res.items()}, flush=True)
                json.dump(cache, open(CACHE, "w"), indent=1)
    return cache


# ---------------- troskovi ----------------
def device_cost(row, cfg):
    """(cena uredjaja USD, snaga uredjaja W, slotova servera)"""
    label, kind, key, op, mac, pjb = row
    if kind == "k1":
        h = nl.hw(key, op, "lpddr", mac, pjb)
        return h["price"], h["w"], SLOTS["Quad" if key[2] == 4 else "Duo"]
    if kind == "gpu":
        return cfg["gpu_price"], op, SLOTS["GPU"]
    c = COMP[key]
    price = 2 * cfg["rngd_price"] if key == "RNGD x2" else cfg["asimov_price"]
    return price, c["w"], c["slots"]


def costs(row, cfg):
    price, w, slots = device_cost(row, cfg)
    srv_usd, srv_w = SERVER["usd_per_slot"] * slots, SERVER["w_per_slot"] * slots
    capex = price + srv_usd
    duty = cfg["load"] + (1 - cfg["load"]) * cfg["idle_frac"]
    wall_w = (w + srv_w) * cfg["pue"]
    kwh = wall_w / 1000 * 24 * 365 * cfg["years"] * duty
    opex_e = kwh * cfg["kwh"]
    opex_colo = (w + srv_w) / 1000 * cfg["colo_kw_month"] * 12 * cfg["years"]
    return dict(price=price, w=w, slots=slots, server_usd=srv_usd, capex=capex, wall_w=wall_w,
                opex=opex_e + opex_colo, tco=capex + opex_e + opex_colo)


def evaluate(cache, cfg):
    out = []
    for m in MODELS:
        for row in ROWS:
            sim = cache[jk(sim_key(m, row))]
            c = costs(row, cfg)
            for sc in r.SCEN:
                a = sim[sc]
                n = max(a["agents"], 1)
                tps = a["tok_s"]
                out.append(dict(model=m, device=row[0], scen=SCN[sc], agents=a["agents"], price_usd=round(c["price"]),
                                card_w=round(c["w"]), wall_w=round(c["wall_w"]), capex_usd=round(c["capex"]),
                                opex_usd=round(c["opex"]), tco_usd=round(c["tco"]),
                                capex_ag=round(c["capex"] / n, 1), opex_ag=round(c["opex"] / n, 1), tco_ag=round(c["tco"] / n, 1),
                                tok_s=tps, tok_s_ag=round(tps / n, 1), tok_s_1agent=a["tok_s_1agent"],
                                tok_per_j_card=round(tps / c["w"], 2), mj_per_tok_card=round(c["w"] / max(tps, 1) * 1e3, 1),
                                mj_per_tok_wall=round(c["wall_w"] / max(tps, 1) * 1e3, 1),
                                p95_ttft_s=a["p95_ttft"], ttft8_p50_s=a["ttft8_p50"], ttft8_p95_s=a["ttft8_p95"],
                                agents_ttft1s=a["agents_ttft1s"], p95_turn_s=a["p95_turn"]))
    return out


def write_csv(path, rows):
    keys = []
    for row in rows:
        keys += [k for k in row if k not in keys]
    with open(path, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=keys); wr.writeheader(); wr.writerows(rows)


def main():
    cache = solve()
    base = evaluate(cache, BASE)
    write_csv(os.path.join(HERE, "results", "agent_tco.csv"), base)
    sens = []
    for key, label, patch in SENS:
        for row in evaluate(cache, dict(BASE, **patch)):
            sens.append(dict(case=key, label=label, **row))
    write_csv(os.path.join(HERE, "results", "agent_tco_sens.csv"), sens)
    for x in base:
        print(f"{x['model']:11} {x['device']:21} {x['scen']:5} ag {x['agents']:5} capex/ag {x['capex_ag']:7} "
              f"opex/ag {x['opex_ag']:6} tco/ag {x['tco_ag']:7} tok/s {x['tok_s']:6} ttft8 {x['ttft8_p50_s']} "
              f"mJ/tok {x['mj_per_tok_card']}")


if __name__ == "__main__":
    main()
