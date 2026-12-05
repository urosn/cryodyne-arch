#!/usr/bin/env python3
"""CRYODYNE korak 7a: kartica Duo sa PODELJENIM ULOGAMA (cip A samo obrada ulaza, cip B samo dekodiranje)
prema ZAJEDNICKOM radu (oba cipa rade oba posla, spojeni prolaz - osnova iz step2/revc_sensitivity.py).

Ideja potice iz DUET-a (Kanani i dr., UW-Madison, arXiv 2603.15530), ali tamo su dva paketa RAZLICITA
(racunanje + GDDR7 prema vektorskim jedinicama + HBM3e). Ovde su oba cipa ista (K1-16 rev C, 640 TFLOPS
FP8, 128 GB LPDDR5X, ~1.1 TB/s), pa se proverava da li podela uloga ima smisla i sa istim silicijumom.

Model (PRETPOSTAVKE):
- Oba cipa drze SVE tezine (svaki obradjuje sve slojeve) -> svakom ostaje 128*0.9 - tezine - deljeni prefiks.
- Snimci agenata (stanje FP16 + sopstveni KV FP8) zive na cipu B (dekodiranje). Za obradu ulaza cip A
  preko veze C2C cita snimak (stanje + KV konteksta), a vraca novo stanje i KV novih tokena.
  Prenos se preklapa sa racunanjem sloj po sloj: vreme = max(prenos unutra, racunanje, prenos napolje).
- Deljeni prefiks postoji na oba cipa. Izbacivanje u RAM racunara (PCIe 50 GB/s) kao u osnovi.
- Prvi token proizvodi cip A na kraju obrade ulaza; ostatak (GEN) generise cip B.
Iste softverske mere kao osnova (FP8 KV, deljenje prefiksa, MTP, spajanje prolaza, izmerene efikasnosti).
Izlaz: results/disagg.csv. Pokretanje: python3 disagg_sim.py
"""
import csv, os, random, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "step2"))
import swarm_sim as s          # noqa: E402
import revc_sensitivity as r   # noqa: E402

ONE = "K1_16C_640_1"
s.ALLV[ONE] = dict(s.ALLV["K1_16C_640"], chips=1)
POOLED = "K1-16C-640 Duo 256 GB"
PCIE, SWAP_FIX, C2C_FIX = 50.0, 0.001, 20e-6


def simulate_split(n_agents, c2c_gbs):
    o = s.OPT; okey = tuple(sorted(o.items()))
    v = s.ALLV[ONE]
    cap = v["dram_gb"] * 0.9 - s.WEIGHTS_GB - s.shared_gb()          # cip B (snimci agenata)
    kvt = s.kv_gb_tok(); st = s.state_gb()
    rnd = random.Random(s.SEED)
    ag = [dict(ctx=s.S0, phase="need_prefill", t_ready=rnd.uniform(0, 2.0), gen_left=s.GEN, turns=0,
               resident=False, last_active=0.0, t_arrive=None, gen_start=0.0) for _ in range(n_agents)]
    for a in ag:
        a["t_arrive"] = a["t_ready"]
    tA = tB = 0.0; link = 0.0; used = 0.0
    ttft = []; turn_t = []; tokens = 0; c2c_bytes = 0.0
    LIM = s.SIM_LIMIT_S
    while min(tA, tB) < LIM and any(a["phase"] != "done" for a in ag):
        if tA <= tB:
            t = tA
            for a in ag:
                if a["phase"] == "tool" and a["t_ready"] <= t:
                    a["phase"] = "need_prefill"; a["t_arrive"] = a["t_ready"]; a["ctx"] += s.NEW
            for a in sorted([a for a in ag if a["phase"] == "need_prefill" and not a["resident"]], key=lambda a: a["t_arrive"]):
                need = s.snap_gb(a["ctx"])
                if used + need > cap:
                    for b in sorted([b for b in ag if b["resident"] and b["phase"] in ("tool", "done")], key=lambda b: b["last_active"]):
                        if used + need <= cap:
                            break
                        sz = s.snap_gb(b["ctx"]); b["resident"] = False; used -= sz; b["evicted"] = True
                        if b["phase"] == "tool":
                            link = max(link, t) + SWAP_FIX + sz / PCIE
                    if used + need > cap:
                        continue
                if a["turns"] > 0 and a.get("evicted"):
                    link = max(link, t) + SWAP_FIX + need / PCIE; a["swap_done"] = link
                else:
                    a["swap_done"] = t
                a["resident"] = True; used += need
            pf = [a for a in ag if a["phase"] == "need_prefill" and a["resident"] and a.get("swap_done", 0) <= t]
            if not pf:
                nxt = [a["t_ready"] for a in ag if a["phase"] == "tool"] + \
                      [a["swap_done"] for a in ag if a["phase"] == "need_prefill" and a["resident"] and a.get("swap_done", 0) > t] + \
                      ([tB] if tB > t else [])
                tA = max(t + 1e-3, min(nxt)) if nxt else tB + 1e-3; continue
            items = tuple(sorted((int(a["ctx"] if a["turns"] == 0 else s.NEW),
                                  0 if a["turns"] == 0 else int(a["ctx"] - s.NEW) // 4096 * 4096) for a in pf))
            t_cmp = s.iter_s(ONE, None, items, 0, 0, okey)
            own = lambda a, c: (c - s.S0) if o["share"] else c
            b_in = sum(st + kvt * own(a, a["ctx"] - s.NEW) for a in pf if a["turns"] > 0)
            b_out = sum(st + kvt * (s.NEW if a["turns"] > 0 else own(a, a["ctx"])) for a in pf)
            c2c_bytes += b_in + b_out
            dt = max(b_in / c2c_gbs, t_cmp, b_out / c2c_gbs) + C2C_FIX
            tA = t + dt
            for a in pf:
                a["phase"] = "gen"; a["gen_left"] = s.GEN - 1; a["gen_start"] = tA; a["last_active"] = tA
                tokens += 1
                if a["turns"] > 0:
                    ttft.append(tA - a["t_arrive"])
        else:
            t = tB
            gens = [a for a in ag if a["phase"] == "gen" and a["gen_start"] <= t]
            if not gens:
                nxt = [a["gen_start"] for a in ag if a["phase"] == "gen"] + ([tA] if tA > t else [])
                tB = max(t + 1e-3, min(nxt)) if nxt else tA + 1e-3; continue
            avg = int(sum(a["ctx"] for a in gens) / len(gens)) // 4096 * 4096 + 4096
            tB = t + s.iter_s(ONE, None, (), len(gens), avg, okey)
            for a in gens:
                em = min(o["mtp_accept"], a["gen_left"]); a["gen_left"] -= em; tokens += em; a["last_active"] = tB
                if a["gen_left"] <= 0:
                    if a["turns"] > 0:
                        turn_t.append(tB - a["t_arrive"])
                    a["ctx"] += s.GEN; a["turns"] += 1
                    if a["turns"] >= s.TURNS:
                        a["phase"] = "done"
                    else:
                        a["phase"] = "tool"; a["t_ready"] = tB + rnd.uniform(s.TOOL_MIN, s.TOOL_MAX)
    T = max(tA, tB, 1e-9)
    ttft.sort(); turn_t.sort()
    p = lambda q, x: x[min(len(x) - 1, int(q * len(x)))] if x else float("nan")
    return dict(p95_ttft_s=p(0.95, ttft), p95_turn_s=p(0.95, turn_t), c2c_gbs_avg=c2c_bytes / T, tok_s=tokens / T,
                turns=len(turn_t))


def max_ok_split(ns, c2c):
    b1 = b2 = 0; c2c_at = 0.0
    for n in ns:
        res = simulate_split(n, c2c)
        if res["turns"] < 0.5 * n * (s.TURNS - 1):   # zastoj: vecina agenata ne stigne na red (nema mesta) - ne racuna se
            break
        if res["p95_ttft_s"] < 1.0:
            b1 = n
        if res["p95_turn_s"] < s.TURN_LIMIT_S:
            b2 = n; c2c_at = res["c2c_gbs_avg"]
        if res["p95_ttft_s"] > 5 and res["p95_turn_s"] > 3 * s.TURN_LIMIT_S:
            break
    return b1, b2, c2c_at


def main():
    rows = []
    base = dict(s.OPT); g0 = {k: getattr(s, k) for k in ("S0", "NEW")}
    print("Kartica Duo, K1-16 rev C. Celija: agenata sa p95 prvog tokena < 1 s / p95 kruga < 10 s")
    for sc in r.SCEN:
        pooled = r.run(r.BASE, sc, [POOLED])[POOLED]
        rows.append(dict(scenario=sc, rezim="zajednicki (osnova)", c2c_gbs="-", ttft_ok=pooled[0], krug_ok=pooled[1], c2c_prosek_gbs="-"))
        print(f"  {sc:9} zajednicki rad            {pooled[0]:4}/{pooled[1]:4}", flush=True)
        s.OPT.clear(); s.OPT.update(base); s.OPT.update(r.BASE)
        for k, val in r.SCEN[sc].items():
            setattr(s, k, val)
        r.clear()
        for c2c in (32.0, 64.0, 128.0):
            b1, b2, avg = max_ok_split(r.NS, c2c * 1e9 / 1e9)
            rows.append(dict(scenario=sc, rezim="podeljene uloge", c2c_gbs=c2c, ttft_ok=b1, krug_ok=b2, c2c_prosek_gbs=round(avg, 1)))
            print(f"  {sc:9} podeljene uloge, C2C {c2c:5.0f} GB/s  {b1:4}/{b2:4}   prosecan saobracaj C2C {avg:5.1f} GB/s", flush=True)
        s.OPT.clear(); s.OPT.update(base)
        for k, val in g0.items():
            setattr(s, k, val)
        r.clear()
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "disagg.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
