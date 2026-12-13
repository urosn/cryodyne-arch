#!/usr/bin/env python3
"""CRYODYNE korak 2a-revD-14: iste kartice (D-48 Duo, D-64 Duo, D-64 Quad) na Samsung 14 nm, i poluge
koje vracaju prednost po vatu nad GPU-om iz 2029. (11. dec 2026)

Agenti: simulacija roja (swarm_sim + revc_sensitivity, osnova v3), kao revd_22nm.py, sa osnovom ISA 0.3.8
(TASKS 67): faktor rekurentnog prefill-a 10.07 + 966 / T, FP4 x2 (MXFP4, D-014), efikasnost atencije 0,76
(D-016), povrsina epiloga D-016. PR 8 (0.3.3) je imao 10.3, FP8 brzinu i bez epiloga. Povrsina, snaga i cena: formule iz revd_22nm.py; 14 nm vrednosti
iz tco_3y.py (PHYS14/COST14) osim energije po MAC-u, koja je ovde razdvojena po radnoj tacki (napon).

Sve osim cene LPDDR5X (8. dec 2026), cene RTX PRO 6000 (dec 2026) i specifikacija RTX PRO 6000 / Max-Q
je PRETPOSTAVKA. Izvori i obrazlozenja: docs/perf_per_watt/.
Izlaz: results/node14_levers.csv, results/node14_agents.json (kes simulacija).
Pokretanje: python3 node14_levers.py   (4 procesa, ~15 min prvi put; posle iz kesa)
"""
import csv, json, math, os, sys
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import swarm_sim as s            # noqa: E402
import revc_sensitivity as r     # noqa: E402
import revd_22nm as d            # noqa: E402

CACHE = os.path.join(HERE, "results", "node14_agents.json")

# ---------------- cvorovi i radne tacke ----------------
PHYS22 = dict(d.PHYS)
PHYS14 = dict(d.PHYS, dens_7_to_22=3.0, sram_mm2_per_mb=1.0, phy_mm2_per_64bit=2.0, misc_mm2=35.0)  # kao tco_3y.PHYS14
COST22 = dict(d.COST)
COST14 = dict(d.COST, wafer_usd=6000.0, d0_per_cm2=0.10, nre_usd=9.0e6)                           # kao tco_3y.COST14
# radne tacke: (cvor, takt GHz, napon V, pJ po FP8 MAC). Energija ~ C V^2: 22 nm 0,8 pJ pri 0,80 V (revd_22nm);
# 14 nm 0,45 pJ pri 0,80 V (izmedju 0,40 iz tco_3y i 0,60 "lose"); nizi napon skalira sa (V/0,8)^2.
OP = {
    "22nm 0.90 GHz": (22, 0.90, 0.80, 0.80),
    "22nm 0.75 GHz": (22, 0.75, 0.70, 0.80 * (0.70 / 0.80) ** 2),
    "14nm 0.90 GHz": (14, 0.90, 0.70, 0.45 * (0.70 / 0.80) ** 2),
    "14nm 1.15 GHz": (14, 1.15, 0.80, 0.45),
    "14nm 0.75 GHz": (14, 0.75, 0.65, 0.45 * (0.65 / 0.80) ** 2),   # "siroko i sporo": vise nizova, nizi napon
    "14nm 1.15 GHz lo": (14, 1.15, 0.80, 0.40),     # osetljivost: vrednost iz tco_3y.py
    "14nm 1.15 GHz hi": (14, 1.15, 0.80, 0.60),     # osetljivost: "lose" iz docs/tco
}
CARDS = [("D-48 Duo", 48, 2), ("D-64 Duo", 64, 2), ("D-64 Quad", 64, 4)]
WIDE = [("D-96 Duo", 96, 2), ("D-96 Quad", 96, 4)]
LPDDR = dict(bus=1024, mts=8533, gb=128, pj=6.0, usd_gb=15.0)
HBM = dict(gbs=2400.0, gb=72, pj=3.5, usd_gb=30.0, interposer_usd=250.0, phy_mm2=24.0)   # 2x HBM3E 12-hi po cipu (pretpostavka)
FP4X2_MAC_POWER = 1.10      # niz u FP4 2x: 2x operacija, ~0,55x energije po operaciji -> ~+10% snage niza (pretpostavka)
GPU = dict(mm_tflops=1512, dram_gbs=2330, w=600.0, price=9000.0, price_now=16500.0)        # "2029 umereno"; cena: model / ulica dec 2026
GPU_MAXQ = dict(mm_scale=3511 / 4000, w=300.0)   # RTX PRO 6000 Max-Q: 3511 prema 4000 AI TOPS pri 300 W (NVIDIA)


# ---------------- agenti (simulacija) ----------------
def _agents_job(job):
    """Posao bez opcije "model" radi kao do sada (Qwen3-Next 80B). Sa ["model", ime] menja model roja (model_size.py)."""
    kind, key = job
    opts = key[0] if kind == "gpu" else key[5]
    model = dict((o[0], o[1]) for o in opts).get("model")
    if model:
        m0 = s.MODEL
        s.set_model(model); r.clear()
        try:
            j2 = [kind, ([[k, v] for k, v in key[0] if k != "model"], *key[1:]) if kind == "gpu"
                  else [*key[:5], [[k, v] for k, v in key[5] if k != "model"]]]
            return job, _agents_job(j2)[1]
        finally:
            s.set_model(m0); r.clear()
    if kind == "gpu":
        opt, mm_scale = key
        n_gpu = dict((o[0], o[1]) for o in opt).get("n_gpu", 1)     # dec 2026: vise GPU-a kao jedan uredjaj (veza 0,9)
        opt = [o for o in opt if o[0] != "n_gpu"]
        patch = {"rtx_pro_6000": dict(mm_tflops=GPU["mm_tflops"] * mm_scale, dram_gbs=GPU["dram_gbs"], chips=n_gpu)}
        dev = "RTX PRO 6000 96 GB"
        res = {sc: r.run(dict(r.BASE, **dict(opt)), sc, [dev], var_patch=patch)[dev][1] for sc in r.SCEN}
        return job, res
    f, arrays, chips, gbs, gb, opt = key
    perf = dict(mm_tflops=arrays * 4096 * 2 * f / 1e3, vec_tflops=8 * 128 / 3 * (arrays // 2) * f / 1e3, rec_unit=True,
                sram_mb=arrays * 1.25, state_fabric=False, dram_gbs=gbs, dram_gb=gb, layer_overhead_us=0.5)
    vn = "K1_X"
    s.ALLV[vn] = dict(perf, chips=chips)
    dev = "K1 X"
    s.DEVICES[dev] = (vn, None, 50.0, 0.001, True)
    opt = [(k, tuple(v) if isinstance(v, list) else v) for k, v in opt]   # JSON vraca liste; kes simulacije trazi tuple
    base = dict(r.BASE, **dict(opt))   # 0.3.8: BASE nosi faktor (fit), FP4 x2 i atenciju 0,76
    res = {sc: r.run(base, sc, [dev])[dev][1] for sc in r.SCEN}
    return job, res


def jkey(job):
    return json.dumps(job, sort_keys=True)


def solve(jobs):
    r.NS[:] = sorted(set(r.NS + list(range(1088, 2561, 64))))   # dec 2026: do 2560 (ranije 1600 je bio plafon)
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    todo = [j for j in dict.fromkeys(jkey(j) for j in jobs) if j not in cache]
    if todo:
        print(f"simulacija: {len(todo)} pokretanja", flush=True)
        with Pool(4) as p:
            for job, res in p.imap_unordered(_agents_job, [json.loads(t) for t in todo]):
                cache[jkey(job)] = res
                print("  gotovo", job, res, flush=True)
                json.dump(cache, open(CACHE, "w"), indent=1)
    return cache


# ---------------- povrsina, snaga, cena ----------------
def hw(card, op, mem="lpddr", mac_mul=1.0, pj_bit=None):
    name, arrays, chips = card
    node, f, v, pj = OP[op]
    P = PHYS22 if node == 22 else PHYS14
    d.PHYS.clear(); d.PHYS.update(P, f_ghz=f, pj_per_mac=pj)
    d.COST.clear(); d.COST.update(COST22 if node == 22 else COST14)
    a = d.die_area(arrays, LPDDR["bus"])
    if mem == "hbm":
        a["phy"] = HBM["phy_mm2"]
        gbs, gb, pjb = HBM["gbs"], HBM["gb"], HBM["pj"]
    else:
        gbs, gb, pjb = LPDDR["bus"] * LPDDR["mts"] / 8 / 1e3, LPDDR["gb"], LPDDR["pj"]
    pjb = pj_bit or pjb
    area = sum(a.values())
    tf = arrays * 4096 * 2 * f / 1e3
    mac_w = tf / 2 * 1e12 * P["mac_util"] * pj * 1e-12 * mac_mul
    dram_w = gbs * 1e9 * 8 * P["dram_util"] * pjb * 1e-12
    mp = P.get("margin_power_parts")                       # P-010: rezerva snage po delu ili jedinstvena
    if mp:
        mac_w, dram_w = mac_w * (1 + mp.get("mac", 0.0)), dram_w * (1 + mp.get("dram", 0.0))
    chip_w = (mac_w * (1 + P["sram_noc"]) + dram_w) * (1 + P["rest"]) * (1 + (mp.get("leak", 0.0) if mp else P.get("margin_power", 0.0)))
    w = chips * chip_w + P["board_w"] + P["board_w_per_extra_chip"] * (chips - 1)
    b = d.bom(arrays, chips, LPDDR["bus"], gb, area)
    if mem == "hbm":
        extra = chips * (gb * (HBM["usd_gb"] - LPDDR["usd_gb"]) + HBM["interposer_usd"])
        b["bom_usd"] += extra; b["price_usd"] += extra * d.COST["markup"]
    split = dict(mac=chips * mac_w * (1 + P["rest"]), sram_noc=chips * mac_w * P["sram_noc"] * (1 + P["rest"]),
                 dram=chips * dram_w * (1 + P["rest"]), board=w - chips * chip_w)
    return dict(area=area, w=w, price=b["price_usd"], bom=b["bom_usd"], yield_=b["yield_"], tf=tf * chips,
                gbs=gbs, gb=gb, split=split, f=f, arrays=arrays, chips=chips)


# ---------------- scenariji ----------------
# (sekcija, oznaka, op, mem, mac_mul, pj_bit, opt K1, opt GPU, gpu mm_scale, gpu W, gpu cena)
BASEK = ()
def S(sec, label, op="22nm 0.90 GHz", mem="lpddr", mac_mul=FP4X2_MAC_POWER, pj_bit=None, opt=(), gopt=(), gmm=1.0,
      gw=GPU["w"], gprice=GPU["price"], cards=None):
    return dict(cards=cards or CARDS, sec=sec, label=label, op=op, mem=mem, mac_mul=mac_mul, pj_bit=pj_bit, opt=tuple(opt), gopt=tuple(gopt),
                gmm=gmm, gw=gw, gprice=gprice)


FP4 = (("k1_fp4x2", True),)
SCEN = [
    S("A", "22 nm, 0.90 GHz (reference, ISA 0.3.8)"),
    S("A", "14 nm, 0.90 GHz, 0.70 V (iso-clock)", op="14nm 0.90 GHz"),
    S("A", "14 nm, 1.15 GHz, 0.80 V (iso-voltage)", op="14nm 1.15 GHz"),
    S("A", "14 nm, 1.15 GHz, 0.40 pJ/MAC (optimistic)", op="14nm 1.15 GHz lo"),
    S("A", "14 nm, 1.15 GHz, 0.60 pJ/MAC (pessimistic)", op="14nm 1.15 GHz hi"),
    S("B", "Without FP4 x FP4 at 2x (FP8 rate, e.g. if MXFP4 fails task 32)", mac_mul=1.0, opt=(("k1_fp4x2", False),)),
    S("B", "KV cache NVFP4, both sides", opt=(("kv_bits", 4.5),), gopt=(("kv_bits", 4.5),)),
    S("B", "2:4 weight sparsity, K1 only", opt=(("k1_sparse", 1.6),)),
    S("B", "2:4 weight sparsity, both sides", opt=(("k1_sparse", 1.6),), gopt=(("gpu_sparse", 1.6),)),
    S("B", "Operand / clock gating, -15% MAC energy", mac_mul=FP4X2_MAC_POWER * 0.85),
    S("B", "HBM3E, 2 stacks per chip (2.4 TB/s, 72 GB)", mem="hbm"),
    S("B", "Lower V/f: 0.75 GHz at 0.70 V", op="22nm 0.75 GHz"),
    S("B", "LPDDR5X at 4.5 pJ/bit (vs 6.0)", pj_bit=4.5),
    S("B", "LPDDR5X at 4.0 pJ/bit (Grace-class)", pj_bit=4.0),
    S("G", "GPU check: street price 16,500 USD", gprice=GPU["price_now"]),
    S("G", "GPU check: power-capped like Max-Q (300 W, 0.88x)", gmm=GPU_MAXQ["mm_scale"], gw=GPU_MAXQ["w"]),
    S("C", "C1: 14 nm 1.15 GHz + FP4 2x + LPDDR 4.5 pJ + gating", op="14nm 1.15 GHz", mac_mul=FP4X2_MAC_POWER * 0.85,
      pj_bit=4.5, opt=FP4),
    S("C", "C2: 14 nm 0.90 GHz + FP4 2x + LPDDR 4.5 pJ + gating", op="14nm 0.90 GHz", mac_mul=FP4X2_MAC_POWER * 0.85,
      pj_bit=4.5, opt=FP4),
    S("C", "C3: C1 + 2:4 sparsity (K1 only)", op="14nm 1.15 GHz", mac_mul=FP4X2_MAC_POWER * 0.85, pj_bit=4.5,
      opt=FP4 + (("k1_sparse", 1.6),)),
    S("C", "C4: C2 + 2:4 sparsity (K1 only)", op="14nm 0.90 GHz", mac_mul=FP4X2_MAC_POWER * 0.85, pj_bit=4.5,
      opt=FP4 + (("k1_sparse", 1.6),)),
    S("C", "C1 vs power-capped GPU (300 W, 0.88x)", op="14nm 1.15 GHz", mac_mul=FP4X2_MAC_POWER * 0.85, pj_bit=4.5,
      opt=FP4, gmm=GPU_MAXQ["mm_scale"], gw=GPU_MAXQ["w"]),
    S("C", "C2 vs power-capped GPU (300 W, 0.88x)", op="14nm 0.90 GHz", mac_mul=FP4X2_MAC_POWER * 0.85, pj_bit=4.5,
      opt=FP4, gmm=GPU_MAXQ["mm_scale"], gw=GPU_MAXQ["w"]),
    S("C", "C4 vs power-capped GPU (300 W, 0.88x)", op="14nm 0.90 GHz", mac_mul=FP4X2_MAC_POWER * 0.85, pj_bit=4.5,
      opt=FP4 + (("k1_sparse", 1.6),), gmm=GPU_MAXQ["mm_scale"], gw=GPU_MAXQ["w"]),
    S("C", "C5: wide and slow, 96 arrays, 14 nm 0.75 GHz 0.65 V + FP4 2x + LPDDR 4.5 pJ + gating", op="14nm 0.75 GHz",
      mac_mul=FP4X2_MAC_POWER * 0.85, pj_bit=4.5, opt=FP4, cards=WIDE),
    S("C", "C5 vs power-capped GPU (300 W, 0.88x)", op="14nm 0.75 GHz", mac_mul=FP4X2_MAC_POWER * 0.85, pj_bit=4.5,
      opt=FP4, gmm=GPU_MAXQ["mm_scale"], gw=GPU_MAXQ["w"], cards=WIDE),
]


def k1_job(card, sc):
    h = hw(card, sc["op"], sc["mem"])
    return ["k1", [OP[sc["op"]][1], card[1], card[2], round(h["gbs"], 1), h["gb"], [list(x) for x in sc["opt"]]]]


def gpu_job(sc):
    return ["gpu", [[list(x) for x in sc["gopt"]], sc["gmm"]]]


def main():
    jobs = []
    for sc in SCEN:
        jobs.append(gpu_job(sc))
        for c in sc["cards"]:
            jobs.append(k1_job(c, sc))
    cache = solve(jobs)
    rows = []
    keys = list(r.SCEN)
    for sc in SCEN:
        g = cache[jkey(gpu_job(sc))]
        for c in sc["cards"]:
            h = hw(c, sc["op"], sc["mem"], sc["mac_mul"], sc["pj_bit"])
            a = cache[jkey(k1_job(c, sc))]
            ratio = {k: a[k] / g[k] for k in keys}
            pw = {k: (a[k] / h["w"]) / (g[k] / sc["gw"]) for k in keys}
            pd = {k: (a[k] / h["price"]) / (g[k] / sc["gprice"]) for k in keys}
            gm = lambda x: math.exp(sum(math.log(v) for v in x.values()) / len(x))
            row = dict(section=sc["sec"], scenario=sc["label"], card=c[0], node=OP[sc["op"]][0], f_ghz=OP[sc["op"]][1],
                       vdd=OP[sc["op"]][2], pj_mac=round(OP[sc["op"]][3], 3), tflops_fp8=round(h["tf"]),
                       die_mm2=round(h["area"]), yield_=round(h["yield_"], 2), card_w=round(h["w"]),
                       w_mac=round(h["split"]["mac"]), w_sram_noc=round(h["split"]["sram_noc"]), w_dram=round(h["split"]["dram"]),
                       w_board=round(h["split"]["board"]), bom_usd=round(h["bom"]), price_usd=round(h["price"]),
                       gpu_w=sc["gw"], gpu_price=sc["gprice"],
                       **{f"agents_{k}": a[k] for k in keys}, **{f"gpu_agents_{k}": g[k] for k in keys},
                       **{f"x_gpu_{k}": round(ratio[k], 2) for k in keys},
                       **{f"per_w_x_{k}": round(pw[k], 2) for k in keys},
                       **{f"per_usd_x_{k}": round(pd[k], 2) for k in keys},
                       per_w_x_gmean=round(gm(pw), 3), per_usd_x_gmean=round(gm(pd), 3), x_gpu_gmean=round(gm(ratio), 3))
            rows.append(row)
            print(f"{sc['sec']} {sc['label'][:52]:52} {c[0]:10} {row['die_mm2']:4} mm2 {row['card_w']:5} W "
                  f"{row['price_usd']:6} $ | {a['8k']:4}/{a['64k']:4}/{a['alati 512']:4} (GPU {g['8k']}/{g['64k']}/{g['alati 512']}) "
                  f"| x{row['x_gpu_gmean']:.2f} | /W x{row['per_w_x_gmean']:.2f} | /$ x{row['per_usd_x_gmean']:.2f}")
    with open(os.path.join(HERE, "results", "node14_levers.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print("zapisano: results/node14_levers.csv")


if __name__ == "__main__":
    main()
