#!/usr/bin/env python3
"""CRYODYNE korak 2a-swarm: simulacija mnogo agenata na jednom uredjaju (swarm), sa cekanjem na alate.

Svaki agent radi u krugovima: dobije izlaz alata (NEW tokena) -> obrada novih tokena (prefill, uz
pamcenje stanja) -> generise GEN tokena -> poziva alat i ceka TOOL_MIN..TOOL_MAX sekundi -> ponovo.
Kontekst agenta raste svaki krug.

Uredjaj u svakom koraku: (1) obradi nove tokene agenata koji su upravo dobili izlaz alata,
(2) uradi jedan korak dekodiranja za sve agente koji generisu. Trajanje koraka racuna model iz
koraka 2a (arch_model.eval_scenario) za trenutni broj agenata koji generisu i njihov prosecan kontekst.

Memorija: na uredjaju su tezine + snimci (stanje + KV) agenata koji su "na kartici". Kada memorije
nema, snimci agenata koji cekaju alat se izbacuju u RAM racunara (najduze neaktivni prvi), a agent
kome stigne izlaz alata mora prvo da se vrati (swap-in) preko PCIe veze. PCIe veza je jedna i radi
redom. Mac Studio nema odvojen RAM (objedinjena memorija), pa kada memorija nema, agent ceka.

Meri se (bez prvog kruga, koji je hladan pocetak): odziv po krugu (od stizanja izlaza alata do prvog novog tokena), p50 i p95, ukupna brzina,
i najveci broj agenata za koji je p95 odziva ispod 1 s. SVE vrednosti za PCIe i fiksne troskove
premestanja su pretpostavke. Pokretanje: python3 swarm_sim.py
"""
import csv, os, random, sys
from functools import lru_cache
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import arch_model as am  # noqa: E402
from agent_cache_model import prefill_time  # noqa: E402

MODEL, FMT = "qwen3_next_80b_a3b", "mxfp4"
S0, NEW, GEN, TURNS = 8192, 2048, 300, 10
TOOL_MIN, TOOL_MAX = 1.0, 10.0
SIM_LIMIT_S = 400.0
SEED = 7

# uredjaj: varijanta iz variants.yaml, PCIe (GB/s efektivno), fiksni trosak premestanja (s), ima_li_RAM_izbacivanje
DEVICES = {
    "K1-22 Duo 128 GB": ("K1_22_Duo", None, 25.0, 0.001, True),     # PCIe Gen4 x16; hardverski upravljac stanja (assumption)
    "K1-16 Duo 256 GB": ("K1_16_Duo", None, 50.0, 0.001, True),     # PCIe Gen5 x16 (assumption)
    "RTX PRO 6000 96 GB": ("rtx_pro_6000", None, 50.0, 0.005, True), # PCIe Gen5 x16; softversko premestanje (assumption)
    "Mac M5 Ultra 256 GB": ("mac_m5_ultra", 256, 0.0, 0.0, False),   # objedinjena memorija, bez izbacivanja
}

CFG = yaml.safe_load(open(os.path.join(HERE, "..", "step0", "workloads.yaml")))
VC = yaml.safe_load(open(os.path.join(HERE, "variants.yaml")))
ALLV = dict(VC["variants"]); ALLV.update(VC["references"])
D = VC["defaults"]
MD = CFG["models"][MODEL]
MX = am.model_extra(MD)
SNAP_STATE_GB = MX["state_per_seq"] * 16 / 8 / 1e9          # stanje u FP16 (pretpostavka koraka 1c)
KV_GB_PER_TOK = MX["kv_per_tok"] * CFG["kv_bits"] / 8 / 1e9
WEIGHTS_GB = (MX["body_total"] * CFG["formats"][FMT] + MX["emb"] * CFG["embedding_bits"]) / 8 / 1e9


def snap_gb(ctx):
    return SNAP_STATE_GB + KV_GB_PER_TOK * ctx


@lru_cache(maxsize=None)
def step_s(vname, mem, batch, ctx_bucket):
    v = dict(ALLV[vname])
    if mem:
        v["dram_gb"] = mem / v.get("chips", 1)
    sc = {"id": "S", "segment": "x", "model": None, "format": FMT, "batch": batch, "context": ctx_bucket}
    return am.eval_scenario(sc, MD, MX, v, D, CFG)["step_ms"] / 1e3


@lru_cache(maxsize=None)
def prefill_s(vname, mem, T, ctx_bucket):
    v = dict(ALLV[vname])
    if mem:
        v["dram_gb"] = mem / v.get("chips", 1)
    return prefill_time(MX, CFG, v, D, MD, FMT, T, ctx_bucket)


def simulate(dev, n_agents):
    vname, mem, pcie, swap_fix, can_offload = DEVICES[dev]
    v = ALLV[vname]
    cap = (mem or v["dram_gb"] * v.get("chips", 1)) * 0.9 - WEIGHTS_GB
    rnd = random.Random(SEED)
    # stanje agenta: phase in {"tool","need_prefill","gen","done"}
    ag = [dict(ctx=S0, phase="need_prefill", t_ready=rnd.uniform(0, 2.0), gen_left=GEN, turns=0,
               resident=False, last_active=0.0, t_arrive=None) for _ in range(n_agents)]
    for a in ag:
        a["t_arrive"] = a["t_ready"]
    t = 0.0; link_free = 0.0; used = 0.0
    ttft = []; tokens = 0
    while t < SIM_LIMIT_S and any(a["phase"] != "done" for a in ag):
        # agenti kojima je stigao izlaz alata
        for a in ag:
            if a["phase"] == "tool" and a["t_ready"] <= t:
                a["phase"] = "need_prefill"; a["t_arrive"] = a["t_ready"]; a["ctx"] += NEW
        # vracanje na karticu (swap-in) agenata koji treba da rade
        waiting = sorted([a for a in ag if a["phase"] in ("need_prefill", "gen") and not a["resident"]],
                         key=lambda a: a["t_arrive"])
        for a in waiting:
            need = snap_gb(a["ctx"])
            if used + need > cap:
                if not can_offload:
                    continue
                victims = sorted([b for b in ag if b["resident"] and b["phase"] in ("tool", "done")],
                                 key=lambda b: b["last_active"])
                for b in victims:
                    if used + need <= cap:
                        break
                    sz = snap_gb(b["ctx"]); b["resident"] = False; used -= sz
                    if b["phase"] == "tool":   # izbacivanje u RAM koristi istu PCIe vezu
                        link_free = max(link_free, t) + swap_fix + sz / pcie
                if used + need > cap:
                    continue
            if can_offload and a["turns"] > 0 and pcie > 0:
                link_free = max(link_free, t) + swap_fix + need / pcie
                a["swap_done"] = link_free
            else:
                a["swap_done"] = t
            a["resident"] = True; used += need
        # rad uredjaja u ovom koraku
        pf = [a for a in ag if a["phase"] == "need_prefill" and a["resident"] and a.get("swap_done", 0) <= t]
        gens = [a for a in ag if a["phase"] == "gen" and a["resident"]]
        dt = 0.0
        for a in pf:
            T = a["ctx"] if a["turns"] == 0 else NEW
            ctxb = 0 if a["turns"] == 0 else int(a["ctx"] - NEW) // 4096 * 4096
            dt += prefill_s(vname, mem, int(T), ctxb)
        if gens:
            avg = int(sum(a["ctx"] for a in gens) / len(gens)) // 4096 * 4096 + 4096
            dt += step_s(vname, mem, len(gens), avg)
        if dt == 0.0:
            # nista za raditi: skok do sledeceg dogadjaja
            nxt = [a["t_ready"] for a in ag if a["phase"] == "tool"] + \
                  [a.get("swap_done", t) for a in ag if a["phase"] == "need_prefill" and a["resident"]] + \
                  [link_free if link_free > t else SIM_LIMIT_S]
            t = max(t + 1e-3, min(nxt))
            continue
        t += dt
        for a in pf:
            a["phase"] = "gen"; a["gen_left"] = GEN; a["last_active"] = t
            if a["turns"] > 0:            # hladan pocetak (prvi krug) se ne racuna u odziv
                ttft.append(t - a["t_arrive"])
        for a in gens:
            a["gen_left"] -= 1; tokens += 1; a["last_active"] = t
            if a["gen_left"] <= 0:
                a["ctx"] += GEN; a["turns"] += 1
                if a["turns"] >= TURNS:
                    a["phase"] = "done"
                else:
                    a["phase"] = "tool"; a["t_ready"] = t + rnd.uniform(TOOL_MIN, TOOL_MAX)
    ttft.sort()
    p = lambda q: ttft[min(len(ttft) - 1, int(q * len(ttft)))] if ttft else float("nan")
    return dict(device=dev, agents=n_agents, turns_done=len(ttft), p50_ttft_s=round(p(0.5), 2),
                p95_ttft_s=round(p(0.95), 2), tok_s_total=round(tokens / max(t, 1e-9)), sim_time_s=round(t, 1))


def main():
    import argparse
    global S0, NEW, TURNS
    ap = argparse.ArgumentParser()
    ap.add_argument("--s0", type=int, default=S0); ap.add_argument("--new", type=int, default=NEW)
    ap.add_argument("--turns", type=int, default=TURNS); ap.add_argument("--tag", default="")
    ap.add_argument("--ns", default="8,16,32,48,64,80,96,112,128,160,192,256")
    a = ap.parse_args(); S0, NEW, TURNS = a.s0, a.new, a.turns
    ns = [int(x) for x in a.ns.split(",")]
    print(f"Pocetni kontekst {S0}, novih tokena po krugu {NEW}, krugova {TURNS}")
    rows = []
    for dev in DEVICES:
        for n in ns:
            r = simulate(dev, n); rows.append(r)
            print(f"{dev:22} {n:4} agenata: odziv p50 {r['p50_ttft_s']:6} s, p95 {r['p95_ttft_s']:6} s, "
                  f"ukupno {r['tok_s_total']:5} tok/s, krugova {r['turns_done']}")
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", f"swarm_sim{a.tag}.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print("\nNajveci broj agenata sa p95 odziva < 1 s:")
    for dev in DEVICES:
        ok = [r["agents"] for r in rows if r["device"] == dev and r["p95_ttft_s"] < 1.0]
        print(f"  {dev:22} {max(ok) if ok else '< ' + str(ns[0])}")


if __name__ == "__main__":
    main()
