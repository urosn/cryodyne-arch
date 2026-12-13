#!/usr/bin/env python3
"""CRYODYNE: na cemu cip provodi vreme u roju agenata — obrada ulaza (prefill) prema generisanju (decode),
i koliko je pri tome iskoriscena memorija, a koliko racunanje. (13. dec 2026)

Pitanje: "Da li cip ceka podatke ili radi?" Odgovor zavisi od faze, pa se meri po fazama, u radnoj tacki
iz perf_per_cost.py (najveci broj agenata koji prolazi kriterijume, isti kes node14_agents.json).

Za svaki korak simulacije (spojeni prolaz, fuse=True) model daje:
  t_mem  = bajtovi (tezine + KV + stanje) / ostvariva propusnost
  t_cmp  = GEMM + atencija + rekurencija / ostvarivo racunanje
  korak  = max(t_mem, t_cmp) + fiksni trosak + MTP glava
"Iskoriscenje memorije" = t_mem / korak, "iskoriscenje racunanja" = t_cmp / korak. Oba su u odnosu na
OSTVARIVE brzine iz modela (dram_eff, mm_eff, attn_eff), ne na nominalne. Koraci se dele na:
  - samo generisanje (nijedan agent u tom koraku ne obradjuje ulaz),
  - sa obradom ulaza (bar jedan agent obradjuje novi izlaz alata; generisanje ostalih ide u istom prolazu).
Uredjaji: K1 D-64 Quad (14 nm, 1,15 GHz), Asimov-like 288 GB, GPU 2029 — isti kao perf_per_cost.py.
Izlaz: results/phase_util.csv. Pokretanje: python3 phase_util.py (~1 min)
"""
import csv, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import swarm_sim as s            # noqa: E402
import revc_sensitivity as r     # noqa: E402
import node14_levers as nl       # noqa: E402
import perf_per_cost as pc       # noqa: E402


class Rec:
    def __init__(self):
        self.acc = {}

    def __call__(self, vname, mem, pf_items, n_gen, ctx_gen, okey):
        p = s.iter_parts(vname, mem, pf_items, n_gen, ctx_gen, okey)
        ph = "obrada ulaza" if pf_items else "samo generisanje"
        a = self.acc.setdefault(ph, dict(t=0.0, mem=0.0, cmp=0.0, gemm=0.0, att=0.0, rec=0.0, recpf=0.0, recdec=0.0, ovh=0.0, mtp=0.0,
                                          w=0.0, kv=0.0, st=0.0, memb=0.0, steps=0))
        a["t"] += p["t"]; a["mem"] += p["t_mem"]; a["cmp"] += p["t_cmp"]; a["gemm"] += p["c_gemm"]
        a["recpf"] += p["c_rec_pf"]; a["recdec"] += p["c_rec_dec"]
        a["att"] += p["c_att"]; a["rec"] += p["c_rec"]; a["ovh"] += p["ovh"]; a["mtp"] += p["mtp"]
        a["w"] += p["w_bytes"]; a["kv"] += p["kv_bytes"]; a["st"] += p["st_bytes"]; a["steps"] += 1
        a["memb"] += p["t"] if p["t_mem"] >= p["t_cmp"] else 0.0
        return p["t"]


def setup(kind, key):
    """Isto podesavanje uredjaja kao node14_levers._agents_job; vraca (ime uredjaja, opcije, var_patch)."""
    if kind == "gpu":
        opt, mm_scale = key
        patch = {"rtx_pro_6000": dict(mm_tflops=nl.GPU["mm_tflops"] * mm_scale, dram_gbs=nl.GPU["dram_gbs"])}
        return "RTX PRO 6000 96 GB", dict(r.BASE, **dict(opt)), patch
    f, arrays, chips, gbs, gb, opt = key
    perf = dict(mm_tflops=arrays * 4096 * 2 * f / 1e3, vec_tflops=8 * 128 / 3 * (arrays // 2) * f / 1e3, rec_unit=True,
                sram_mb=arrays * 1.25, state_fabric=False, dram_gbs=gbs, dram_gb=gb, layer_overhead_us=0.5)
    s.ALLV["K1_X"] = dict(perf, chips=chips)
    s.DEVICES["K1 X"] = ("K1_X", None, 50.0, 0.001, True)
    return "K1 X", dict(r.BASE, **dict(opt)), None


def measure(kind, key, scen, n):
    """Jedna simulacija sa n agenata uz beleske po koraku. Ista mehanika kao revc_sensitivity.run."""
    dev, opt, patch = setup(kind, key)
    saved = dict(s.OPT); g0 = {k: getattr(s, k) for k in ("S0", "NEW")}
    v0 = {k: dict(v) for k, v in s.ALLV.items()}
    s.OPT.update(opt)
    for k, v in r.SCEN[scen].items():
        setattr(s, k, v)
    for vn, p in (patch or {}).items():
        s.ALLV[vn].update(p)
    r.clear()
    rec = Rec(); orig = s.iter_s; s.iter_s = rec
    try:
        res = s.simulate(dev, n)
    finally:
        s.iter_s = orig
        s.OPT.clear(); s.OPT.update(saved)
        for k, v in g0.items():
            setattr(s, k, v)
        for k, v in v0.items():
            s.ALLV[k].clear(); s.ALLV[k].update(v)
        r.clear()
    return res, rec.acc


def devices():
    sim_gbs = round(pc.ASIMOV["realized_gbs"] / 0.8, 1)
    quad = [c for c in nl.CARDS if c[0] == "D-64 Quad"][0]
    return [
        ("K1 D-64 Quad 14 nm", ["k1", [1.15, quad[1], quad[2], 1092.2, 128, []]]),
        ("Asimov-like 288 GB", ["k1", [pc.ASIMOV["f"], pc.ASIMOV["arrays"], 1, sim_gbs, 288, []]]),
        ("GPU 2029", ["gpu", [[], 1.0]]),
    ]


def main():
    cache = json.load(open(nl.CACHE))
    rows = []
    for name, job in devices():
        ag = cache[nl.jkey(job)]
        for scen in r.SCEN:
            n = ag[scen]
            res, acc = measure(job[0], job[1], scen, n)
            T = sum(a["t"] for a in acc.values())
            for ph, a in sorted(acc.items()):
                b = a["w"] + a["kv"] + a["st"]
                row = dict(device=name, scenario=scen, agents=n, phase=ph, time_share=round(a["t"] / T, 3),
                           mem_util=round(a["mem"] / a["t"], 3), cmp_util=round(a["cmp"] / a["t"], 3),
                           mem_bound_share=round(a["memb"] / a["t"], 3),
                           cmp_gemm=round(a["gemm"] / a["t"], 3), cmp_att=round(a["att"] / a["t"], 3),
                           cmp_rec=round(a["rec"] / a["t"], 3),
                           cmp_rec_prefill=round(a["recpf"] / a["t"], 3), cmp_rec_decode_vpu=round(a["recdec"] / a["t"], 3), overhead=round((a["ovh"] + a["mtp"]) / a["t"], 3),
                           bytes_weights=round(a["w"] / b, 3), bytes_kv=round(a["kv"] / b, 3), bytes_state=round(a["st"] / b, 3),
                           steps=a["steps"], p95_turn_s=res["p95_turn_s"], p95_ttft_s=res["p95_ttft_s"])
                rows.append(row)
                print(f"{name:20} {scen:9} {n:4} ag | {ph:16} vreme {row['time_share']:5.0%} | memorija {row['mem_util']:5.0%} "
                      f"racunanje {row['cmp_util']:5.0%} (GEMM {row['cmp_gemm']:4.0%} att {row['cmp_att']:4.0%} rec {row['cmp_rec']:4.0%}: niz {row['cmp_rec_prefill']:4.0%} VPU {row['cmp_rec_decode_vpu']:4.0%}) "
                      f"| vezano za mem. {row['mem_bound_share']:5.0%} | bajtovi tez/KV/st {row['bytes_weights']:.0%}/"
                      f"{row['bytes_kv']:.0%}/{row['bytes_state']:.0%}", flush=True)
    out = os.path.join(HERE, "results", "phase_util.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print("zapisano:", out)


if __name__ == "__main__":
    main()
