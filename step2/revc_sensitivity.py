#!/usr/bin/env python3
"""CRYODYNE korak 2a-revC: K1-16 rev C prema RTX PRO 6000 sa izmerenim efikasnostima, i osetljivost
glavnog rezultata na sve sto jos nije izmereno.

Osnova v3 (vazi za SVE uredjaje): FP8 KV, deljeni prefiks, MTP (3 predloga, 2.5 prihvaceno), unapred
vracanje, spajanje obrade ulaza i dekodiranja u jedan prolaz tezina, izmerena efikasnost MoE GEMM-a
(step4/attn_tile_model.py). Atencija u obradi ulaza: K1 0.80 (model 0.97 x 0.85 za ono sto model ne vidi),
GPU 0.60 (FlashAttention-3 FP8 na H100 ~1.2 od 1.98 PFLOPS), Mac 0.60 (pretpostavka).

Glavni rezultat = najveci broj agenata sa p95 celog kruga < 10 s (i p95 prvog tokena < 1 s), na 8k i 64k.
Za svaku nepoznanicu menja se jedna stvar i meri promena odnosa K1-16C-640 Duo / RTX PRO 6000.
ISPRAVKA (30. nov): RTX PRO 6000 ima 1008 TFLOPS FP8 gusto (ranije u modelu 500).
Izlaz: results/revc_main.csv, results/revc_sensitivity.csv. Pokretanje: python3 revc_sensitivity.py
"""
import csv, os
import swarm_sim as s

NS = list(range(8, 321, 8)) + list(range(352, 1025, 32))
BASE = dict(kv_bits=8, share=True, mtp_draft=3, mtp_accept=2.5, prefetch=0.5, fuse=True, measured=True,
            k1_attn_eff=0.76, gpu_attn_eff=0.60, k1_fp4x2=True, gpu_fp4x2=True,  # 0.3.5 (task 28): ISA now has FP4 x FP4 at 2x, same assumption as the GPU
            k1_rec_pf=12.0, k1_rec_pf_fit=(10.07, 966),  # 0.3.7: remeasured with the per-cycle bank model and ring buffers, 256-2,048 tokens (12.0 at 512); 0.3.6: 11.9 (fit 10.16 + 906 / T); 0.3.5 used 8.75, a latency ratio
            pf_policy="adaptive")   # 0.3.5 (D-012): prefill cap only for long turns or a slow decode step
# ISA 0.3 (ispravka): K1 niz mnozi FP4 istom brzinom kao FP8 (ISA 0.2, odeljak 3); GPU (Blackwell) ima FP4 2x.
DEVS = ["K1-22 Duo 128 GB", "K1-16 Duo 256 GB", "K1-16C Duo 256 GB", "K1-16C-640 Duo 256 GB", "RTX PRO 6000 96 GB", "Mac M5 Ultra 256 GB"]
SCEN = {"8k": dict(S0=8192, NEW=2048), "64k": dict(S0=65536, NEW=2048), "alati 512": dict(S0=8192, NEW=512)}


def clear():
    for f in (s.step_s, s.prefill_s, s.iter_s, s.iter_parts):
        f.cache_clear()


def run(opt, scen, devs, glob=None, var_patch=None):
    saved = dict(s.OPT); g0 = {k: getattr(s, k) for k in ("S0", "NEW", "GEN", "TOOL_MIN", "TOOL_MAX", "WEIGHTS_GB")}
    d0 = dict(s.D); v0 = {k: dict(v) for k, v in s.ALLV.items()}
    s.OPT.update(opt)
    for k, v in dict(SCEN[scen], **(glob or {})).items():
        if k in ("dram_eff",):
            s.D[k] = v
        else:
            setattr(s, k, v)
    for vn, patch in (var_patch or {}).items():
        s.ALLV[vn].update(patch)
    clear()
    res = {}
    for dev in devs:
        b1, b2, rows = s.max_ok(dev, NS)
        res[dev] = (b1, b2)
    s.OPT.clear(); s.OPT.update(saved)
    for k, v in g0.items():
        setattr(s, k, v)
    s.D.clear(); s.D.update(d0)
    for k, v in v0.items():
        s.ALLV[k].clear(); s.ALLV[k].update(v)
    clear()
    return res


def main():
    os.makedirs(os.path.join(s.HERE, "results"), exist_ok=True)
    # ---------------- glavni rezultat
    print("Osnova v3 (iste softverske mere za sve, izmerene efikasnosti). Celija: prvi token<1s / krug<10s")
    main_rows = []
    hdr = "  ".join(f"{d.split(' ')[0] + (' ' + d.split(' ')[1] if d.startswith(('K1', 'RTX')) else ''):>14}" for d in DEVS)
    print(f"  {'scenario':10} {hdr}")
    for sc in SCEN:
        r = run(BASE, sc, DEVS)
        print(f"  {sc:10} " + "  ".join(f"{r[d][0]:>6}/{r[d][1]:<7}" for d in DEVS))
        for d in DEVS:
            main_rows.append(dict(scenario=sc, device=d, max_agents_ttft_lt_1s=r[d][0], max_agents_turn_lt_10s=r[d][1]))
    with open(os.path.join(s.HERE, "results", "revc_main.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(main_rows[0].keys())); w.writeheader(); w.writerows(main_rows)

    # ---------------- osetljivost: odnos K1-16C Duo / RTX PRO 6000 (krug < 10 s)
    K, G = "K1-16C-640 Duo 256 GB", "RTX PRO 6000 96 GB"
    cases = [
        ("K1 atencija 0.56 (bez preklapanja i dvostrukog bafera)", dict(k1_attn_eff=0.56), None, None),
        ("K1 atencija 0.70", dict(k1_attn_eff=0.70), None, None),
        ("K1 atencija 0.90", dict(k1_attn_eff=0.90), None, None),
        ("GPU atencija 0.50", dict(gpu_attn_eff=0.50), None, None),
        ("GPU atencija 0.75 (kao FA3 FP16 / FA4)", dict(gpu_attn_eff=0.75), None, None),
        ("MoE GEMM 0.5 svima", dict(mm_eff=0.5), None, None),
        ("MoE GEMM 0.9 svima", dict(mm_eff=0.9), None, None),
        ("MTP prihvatanje 1.8", dict(mtp_accept=1.8), None, None),
        ("MTP prihvatanje 3.5", dict(mtp_accept=3.5), None, None),
        ("KV u BF16 (FP8 ne prodje test tacnosti)", dict(kv_bits=16), None, None),
        ("KV u NVFP4", dict(kv_bits=4.5), None, None),
        ("bez deljenja prefiksa", dict(share=False), None, None),
        ("DRAM iskoriscenje 0.70 svima", {}, dict(dram_eff=0.70), None),
        ("DRAM iskoriscenje 0.90 svima", {}, dict(dram_eff=0.90), None),
        ("K1 PHY 6400 MT/s (-25% propusnosti)", {}, None, {"K1_16C_640": dict(dram_gbs=819)}),
        ("RTX takt -15% (radna temperatura, 600 W granica)", {}, None, {"rtx_pro_6000": dict(mm_tflops=857)}),
        ("K1 takt -15% (1.04 umesto 1.22 GHz)", {}, None, {"K1_16C_640": dict(mm_tflops=544)}),
        ("K1 bez FP4x2 (aktivacije FP4 ne prodju tacnost)", dict(k1_fp4x2=False, gpu_fp4x2=False), None, None),
        ("alati brzi: 0.5-3 s", {}, dict(TOOL_MIN=0.5, TOOL_MAX=3.0), None),
        ("alati spori: 5-30 s", {}, dict(TOOL_MIN=5.0, TOOL_MAX=30.0), None),
        ("duzi odgovori: 1000 tokena", {}, dict(GEN=1000), None),
        ("model sa retkom atencijom top-2048", dict(topk=2048), None, None),
        ("veci model: tezine 70 GB umesto 42 (isti aktivni deo)", {}, dict(WEIGHTS_GB=70.0), None),
    ]
    out = []
    print("\nOsetljivost odnosa K1-16C-640 Duo / RTX PRO 6000 (krug < 10 s):")
    base = {sc: run(BASE, sc, [K, G]) for sc in ("8k", "64k")}
    rb = {sc: base[sc][K][1] / max(1, base[sc][G][1]) for sc in base}
    print(f"  {'osnova v3':58}  8k {base['8k'][K][1]:>4}/{base['8k'][G][1]:<4} = {rb['8k']:.2f}x   "
          f"64k {base['64k'][K][1]:>4}/{base['64k'][G][1]:<4} = {rb['64k']:.2f}x")
    for name, opt, glob, vp in cases:
        line = f"  {name:58}"
        row = dict(case=name)
        for sc in ("8k", "64k"):
            r = run(dict(BASE, **opt), sc, [K, G], glob, vp)
            ratio = r[K][1] / max(1, r[G][1]); ch = (ratio / rb[sc] - 1) * 100
            line += f"  {sc} {r[K][1]:>4}/{r[G][1]:<4} = {ratio:.2f}x ({ch:+4.0f}%)"
            row.update({f"{sc}_k1c": r[K][1], f"{sc}_rtx": r[G][1], f"{sc}_ratio": round(ratio, 2), f"{sc}_change_pct": round(ch)})
        print(line); out.append(row)
    with open(os.path.join(s.HERE, "results", "revc_sensitivity.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
    print("\nzapisano: results/revc_main.csv, results/revc_sensitivity.csv")


if __name__ == "__main__":
    main()
