#!/usr/bin/env python3
"""CRYODYNE korak 2a-agent: koliko pamcenje stanja (state/prefix caching) skracuje odziv agenta.

Agentska petlja: pocetni kontekst (sistemska poruka + zadatak) S0 tokena; u svakom krugu agent
dobije izlaz alata od NEW tokena i generise GEN tokena odgovora. Kontekst raste svaki krug.

Uporedjuju se dva nacina rada:
  bez kesa   - svaki krug ponovo obradjuje ceo kontekst (prefill svih tokena)
  sa kesom   - stanje (i KV retkih slojeva sa atencijom) se cuva posle kruga; obradjuju se samo
               novi tokeni, uz atenciju nad vec postojecim kontekstom

Racuna i velicinu snimka jedne sesije (stanje + KV) za hibrid i za cist transformer, i koliko
takvih snimaka staje u slobodnu memoriju kartice i u 256 GB RAM-a racunara domacina.
Model prvog reda, iste pretpostavke kao arch_model.py. Pokretanje: python3 agent_cache_model.py
"""
import csv, os, sys
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import arch_model as am  # noqa: E402

S0, NEW, GEN, TURNS = 8192, 2048, 300, 20
HOST_RAM_GB = 256


def prefill_time(mx, cfg, v, d, md, fmt, T, ctx):
    """Vreme obrade T novih tokena kada vec postoji kontekst ctx (sekunde), batch 1."""
    wbits = cfg["formats"][fmt]
    chips = v.get("chips", 1); link = 0.9 if chips > 1 else 1.0
    bw = v["dram_gbs"] * 1e9 * chips * d["dram_eff"] * link
    mm = v["mm_tflops"] * 1e12 * chips * link
    act = mx["non_expert_active"] + (mx["moe_layers"] * mx["moe"]["active"] * mx["expert_p"] if mx["moe"] else 0) + mx["lm_head"]
    w_all = (mx["body_total"] * wbits + mx["emb"] * cfg["embedding_bits"]) / 8
    kv_read = mx["kv_per_tok"] * cfg["kv_bits"] / 8 * ctx
    t_mm = 2 * act * T / (mm * d["mm_eff"])
    t_att = mx["att_per_ctx"] * T * (ctx + T / 2) / (mm * 0.5)
    t_rec = mx["rec_per_tok"] * T * 3 / (mm * 0.3)
    return max((w_all + kv_read) / bw, t_mm + t_att + t_rec) + mx["n_layers"] * v["layer_overhead_us"] * 4e-6


def decode_time(mx, cfg, v, d, md, fmt, ctx, n):
    sc = {"id": "Px", "segment": "individual", "model": None, "format": fmt, "batch": 1, "context": int(ctx)}
    r = am.eval_scenario(sc, md, mx, v, d, cfg)
    return n / r["tok_s_seq"]


def snapshot_gb(mx, cfg, ctx, state_bits, kv_bits):
    return (mx["state_per_seq"] * state_bits / 8 + mx["kv_per_tok"] * kv_bits / 8 * ctx) / 1e9


def main():
    cfg = yaml.safe_load(open(os.path.join(HERE, "..", "step0", "workloads.yaml")))
    vc = yaml.safe_load(open(os.path.join(HERE, "variants.yaml")))
    d = vc["defaults"]
    variants = ["K1_revB", "K1_22_Duo", "K1_16_Duo"]
    models = [("nemotron_h_56b", "mxfp4"), ("qwen3_next_80b_a3b", "mxfp4"), ("llama31_70b", "mxfp4")]
    rows = []
    for vn in variants:
        v = vc["variants"][vn]
        for mname, fmt in models:
            md = cfg["models"][mname]; mx = am.model_extra(md)
            ctx = S0; t_nc = t_c = 0.0; ttft_nc = []; ttft_c = []
            for turn in range(TURNS):
                ctx_before = ctx
                ctx += NEW
                a = prefill_time(mx, cfg, v, d, md, fmt, ctx, 0)                 # bez kesa: ceo kontekst
                b = prefill_time(mx, cfg, v, d, md, fmt, NEW if turn else ctx, ctx_before if turn else 0)
                g = decode_time(mx, cfg, v, d, md, fmt, ctx, GEN)
                ttft_nc.append(a); ttft_c.append(b)
                t_nc += a + g; t_c += b + g
                ctx += GEN
            weights_gb = (mx["body_total"] * cfg["formats"][fmt] + mx["emb"] * cfg["embedding_bits"]) / 8e9
            free = v["dram_gb"] * v.get("chips", 1) * 0.9 - weights_gb
            snap = snapshot_gb(mx, cfg, ctx, 16, 16)
            rows.append(dict(variant=vn, model=mname, turns=TURNS, final_context=ctx,
                             ttft_last_no_cache_s=round(ttft_nc[-1], 2), ttft_last_cache_s=round(ttft_c[-1], 2),
                             speedup_last_turn=round(ttft_nc[-1] / ttft_c[-1], 1),
                             total_no_cache_s=round(t_nc, 1), total_cache_s=round(t_c, 1),
                             snapshot_GB_at_final_ctx=round(snap, 3),
                             snapshots_in_card=int(free / snap) if free > 0 else 0,
                             snapshots_in_host_256GB=int(HOST_RAM_GB / snap)))
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "agent_cache.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    for r in rows:
        print(f"{r['variant']:10} {r['model']:20} odziv u {TURNS}. krugu: {r['ttft_last_no_cache_s']:6} s -> {r['ttft_last_cache_s']:5} s "
              f"(x{r['speedup_last_turn']})  ukupno {r['total_no_cache_s']:7} -> {r['total_cache_s']:6} s  "
              f"snimak {r['snapshot_GB_at_final_ctx']} GB  na kartici {r['snapshots_in_card']}  u RAM-u {r['snapshots_in_host_256GB']}")


if __name__ == "__main__":
    main()
