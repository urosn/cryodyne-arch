#!/usr/bin/env python3
"""Q-027 (3): ceo token Gemma 4 E2B sa poljem fiksne veličine u globalnim slojevima, na D-48.

Koliki je udeo globalnih slojeva u vremenu jednog koraka dekodiranja, i koliko RoPE na VPU-u (V2) ili u DMA
(Xcry_Zkvrot, V2Z) produžava ceo token u odnosu na polje sa stalnim pozicijama (V1).

Ulaz: izmerena vremena iz isa/examples/field_decode.py (results/q027_polje_gemma.json):
  globalni sloj: polje 1024 stavke x D 512, 1 KV glava, 8 upitnih glava, p-RoPE (rotira se 128 dimenzija);
  lokalni sloj:  prozor 512 tokena x D 256, 1 KV glava, 8 upitnih glava (merena varijanta V0 nad 512 stavki).
Model tokena (procena, ne merenje):
  - 35 slojeva: 7 globalnih (3 sa svojim KV + 4 koji dele KV) i 28 lokalnih (12 + 16); svaki sloj čita KV koji
    koristi, pa po tokenu ima 7 čitanja polja i 28 čitanja prozora; spajanje novog tokena samo u 3 sloja sa svojim KV
    (sloj koji deli KV plaća korak bez spajanja: izmereno - (V1 - V0));
  - težine: 2,3 milijarde efektivnih parametara (bez PLE), FP8, čitaju se jednom po koraku za sve agente;
    računanje 2,3 G MAC po tokenu na 48 nizova x 4096 MAC x 0,9 GHz, iskorišćenje 0,8 (PHYS.mac_util);
  - atencija i težine se ne preklapaju (zbir); agenti se dele na 24 polja.
Izvori arhitekture: config.json google/gemma-4-E2B-it (35 slojeva, 28 + 7, head_dim 256 / 512, 1 KV glava,
prozor 512, p-RoPE 0,25, 20 slojeva deli KV); rad arXiv 2612.17084 (SGF služi 3 globalna sloja).

    python3 q027_token.py
"""
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
F_GHZ, TILES = 0.9, 24
BW = 1024 / 8 * 8533e6                 # B/s, LPDDR5X 1024 b x 8533 MT/s
MAC_RATE = 48 * 64 * 64 * F_GHZ * 1e9 * 0.8
W_PARAMS = 2.3e9
GLOB_OWN, GLOB_SHARED, LOC = 3, 4, 28


def load(path=os.path.join(HERE, "results", "q027_polje_gemma.json")):
    rows = json.load(open(path))["mesh"]
    t = {}
    for r in rows:
        t[(r["variant"], r["D"], r["dt"], r["agents"])] = r["cyc_per_agent"]
    return t


def step(t, var, agents, dt="FP8E4M3"):
    g = lambda v: t[(v, 512, dt, agents)]
    na = agents if ("V0", 512, dt, agents) in t else 48      # V0 za 264 nije meren: cena spajanja iz 48
    merge = t[("V1", 512, dt, na)] - t[("V0", 512, dt, na)]
    glob = GLOB_OWN * g(var) + GLOB_SHARED * (g(var) - merge)
    loc = LOC * t[("V0", 256, "FP8E4M3", agents)]
    per_tile = math.ceil(agents / TILES)
    t_att_g, t_att_l = per_tile * glob / (F_GHZ * 1e9), per_tile * loc / (F_GHZ * 1e9)
    t_w = max(W_PARAMS / BW, agents * W_PARAMS / MAC_RATE)
    tot = t_w + t_att_g + t_att_l
    return dict(variant=var, agents=agents, weights_ms=t_w * 1e3, local_ms=t_att_l * 1e3, global_ms=t_att_g * 1e3,
                step_ms=tot * 1e3, global_share=t_att_g / tot, tok_s_agent=1 / tot, tok_s_chip=agents / tot)


def main():
    t = load()
    out = []
    for agents in [a for a in (48, 264) if ("V2", 512, "FP8E4M3", a) in t]:
        base = step(t, "V1", agents)
        for var in ("V1", "V2Z", "V2"):
            r = step(t, var, agents)
            r["vs_V1"] = r["step_ms"] / base["step_ms"]
            out.append(r)
    print("| agenata | varijanta | težine ms | lokalni ms | globalni ms | korak ms | udeo globalnih | tok/s po agentu | prema V1 |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in out:
        print(f"| {r['agents']} | {r['variant']} | {r['weights_ms']:.2f} | {r['local_ms']:.2f} | {r['global_ms']:.2f} | "
              f"{r['step_ms']:.2f} | {100 * r['global_share']:.0f} % | {r['tok_s_agent']:.0f} | {r['vs_V1']:.3f} |")
    json.dump(out, open(os.path.join(HERE, "results", "q027_token.json"), "w"), indent=1)
    return out


if __name__ == "__main__":
    main()
