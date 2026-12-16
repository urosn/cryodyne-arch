#!/usr/bin/env python3
"""CRYODYNE Q-030: JEPA model sveta (JEPA-WM) kao referentno opterecenje za cip D-48 (K1-22rD-48) i karticu Duo.

Sta se racuna (za svaki scenario W* iz step0/workloads.yaml, odeljak wm_scenarios):
  - prediktor u planiranju CEM-om: I iteracija x N uzoraka x H koraka; linearni slojevi 2 * P * tokeni,
    atencija 4 * dubina * sirina * suma(q * kv), sa poravnanjem blokova na 64 i kaznom za glavu < 64;
  - koder (ViT) jednom po akciji (trenutni kadar; cilj se koduje jednom po epizodi);
  - vektorska jedinica: LayerNorm, rezidualna sabiranja, energija L1 (|z - z_cilj|), statistika CEM-a;
  - jezgra: generator slucajnih brojeva (lowbias32, 13 taktova po broju - izmereno u isa/tests/test_jepa_wm.py);
  - DRAM: tezine prediktora po prolazu; ako ne staju u SRAM, ponovo se citaju za svaku grupu uzoraka;
  - kasnjenje jednog koraka za jedan uzorak (rezim male latencije).
Parametri cipa citaju se iz isa/xcry.yaml (timing, tile_profile). Efikasnost niza 0,80 (0,56-0,90) iz step4.
Referenca: RTX 4090, 16 s po akciji za W1 (provereno, rad V-JEPA 2); iz toga sledi iskoriscenje GPU-a.
Pokretanje: python3 step2/jepa_wm.py   ->   step2/results/jepa_wm.csv
"""
import csv, math, os
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WL = yaml.safe_load(open(os.path.join(ROOT, "step0", "workloads.yaml")))
ISA = yaml.safe_load(open(os.path.join(ROOT, "isa", "xcry.yaml")))
T, TP = ISA["timing"], ISA["tile_profile"]["T1"]

CLK = T["clock_ghz"] * 1e9
NT = T["ntiles"]
MAC_PER_CYC = NT * TP["mx_arrays"] * TP["mx_rows"] * TP["mx_cols"]
PEAK_FP8 = 2 * MAC_PER_CYC * CLK                       # FLOP/s: 354 TF
DRAM_BW = T["lpddr_bytes_per_cycle"] * CLK             # 1,09 TB/s
VPU_OPS = NT * T["vpu_lanes"] * CLK                    # lane-op/s
SRAM = NT * TP["sram_bytes"]                           # 60 MB
CORE_IPS = NT * CLK / T["core_cpi"]
RNG_CYC = 13                                           # izmereno: isa/tests/test_jepa_wm.py (lowbias32 na jezgru)
GAUSS_UNIFORMS = 4                                     # procena: Irwin-Hall sa 4 uniformna broja (CEM trpi aproksimaciju)
EFF = {"pes": 0.56, "osn": 0.80, "opt": 0.90}           # step4: 0,97 x 0,85, raspon 0,56-0,90
DUO_SCALE = 2 * 0.9                                     # kao u step2 (faktor 0,9 za dva cipa)
PASSES = {"fp8": 1, "bf16": T["mx_16bit_passes"]}       # D-010: BF16 kroz tri FP8 prolaza
WBYTES = {"fp8": 1, "bf16": 2}
ACT_BYTES = 2                                           # aktivacije u BF16
SRAM_ACT_SHARE = 0.5                                    # procena: polovina SRAM-a za aktivacije jedne grupe uzoraka
VPU_OPS_PER_ELEM_LAYER = 14                             # procena: 2 x LayerNorm (~6 op) + 2 rezidualna sabiranja
L1_OPS = 4                                              # VSUB, VMUL.F (-1), VMAX, VADD: nema VABS
PAD = 64
GPU2029_FP8_TF = 1512                                   # "GPU 2029 umereno" iz step2/revd_22nm.py (pretpostavka repozitorijuma)


def params(m):
    return m["depth"] * (4 * m["width"] ** 2 + 2 * m["width"] * m["mlp"])


def rup(x, a=PAD):
    return int(math.ceil(x / a) * a)


def attn_pairs(tpf, ctx, new_frames, zmask):
    """Suma q * kv za jedan prolaz: ctx kadrova konteksta, onda new_frames kadrova (svaki vidi sebe i sve pre sebe,
    blokovski kauzalno). Bez Zmask-a svaki kadar se poravnava na 64 (granica kadra mora pasti na granicu bloka);
    sa Zmask-om (maska iz bitne mape) poravnava se samo ceo niz."""
    f = tpf if zmask else rup(tpf)
    tot = 0
    for i in range(1, ctx + new_frames + 1):
        tot += f * (i * f)
    if zmask:                                          # poravnanje samo na kraju niza (gornja granica)
        n = (ctx + new_frames) * tpf
        tot *= (rup(n) / n) ** 2
    return tot


def predictor_flops(m, tokens, pairs):
    lin = 2 * params(m) * tokens
    att = 4 * m["width"] * pairs * m["depth"]         # Q K^T i P V: 2 * sirina FLOP po paru, po sloju
    hd = m["width"] / m["heads"]
    att_eff = min(1.0, hd / 64)                         # glava 32 koristi pola niza u Q K^T i P V
    return lin, att, att_eff


def scenario(sc, prec, eff, zmask=False, chips=1.0):
    m = WL["world_models"][sc["predictor"]]
    tpf, c = m["tokens_per_frame"], sc["context_frames"]
    N, I, H, k = sc["N"], sc["I"], sc["H"], sc["k"]
    # prvi korak: ceo kontekst; sledeci koraci: jedan nov kadar uz KV kes (procena: kes po uzorku staje)
    lin0, att0, ae = predictor_flops(m, c * tpf, attn_pairs(tpf, c - 1, 1, zmask))
    lin_s, att_s = 0.0, 0.0
    for h in range(1, H):
        prev = attn_pairs(tpf, c + h - 1, 0, zmask)
        allp = attn_pairs(tpf, c + h - 1, 1, zmask)
        l_, a_, _ = predictor_flops(m, tpf, allp - prev)
        lin_s += l_; att_s += a_
    lin = (lin0 + lin_s) * N * I
    att = (att0 + att_s) * N * I
    flops_useful = lin + att
    tok_total = (c * tpf + (H - 1) * tpf) * N * I
    # koder: jedan kadar po akciji (cilj se koduje jednom po epizodi)
    enc_flops = 0.0
    if sc.get("encoder"):
        e = WL["world_models"][sc["encoder"]]
        nt = (e["image"] // e["tubelet"][1]) ** 2
        enc_flops = 2 * params(e) * nt + 4 * e["width"] * e["depth"] * rup(nt) ** 2
    peak = PEAK_FP8 * chips / PASSES[prec]
    t_mx = (lin / (peak * eff) + att / (peak * eff * ae) + enc_flops / (peak * eff))
    # VPU
    out_tok = tpf - 2
    vpu_ops = tok_total * m["depth"] * m["width"] * VPU_OPS_PER_ELEM_LAYER + N * I * out_tok * m["out_dim"] * L1_OPS
    t_vpu = vpu_ops / (VPU_OPS * chips)
    # jezgra: slucajni brojevi za CEM
    gauss = N * I * H * m["action_dim"]
    t_core = gauss * GAUSS_UNIFORMS * RNG_CYC / (CORE_IPS * chips) + (N / 64) * 4 * I / CLK
    # DRAM: tezine; grupa uzoraka po SRAM-u
    P = params(m)
    wbytes = P * WBYTES[prec]
    per_sample_act = c * tpf * m["width"] * ACT_BYTES * 3       # ulaz, izlaz i medjurezultat jednog sloja
    group = max(1, int(SRAM_ACT_SHARE * SRAM * chips // per_sample_act))
    resident = wbytes <= (1 - SRAM_ACT_SHARE) * SRAM * chips
    passes = I * H * (1 if resident else math.ceil(N / group))
    dram_bytes = (wbytes if resident else wbytes * passes)
    t_dram = dram_bytes / (DRAM_BW * chips)
    t_serial = t_mx + t_vpu + t_core + t_dram
    t_overlap = max(t_mx, t_vpu, t_core, t_dram)
    # jedan korak, jedan uzorak (rezim male latencije)
    one_flops = (lin0 + att0)
    t_one = max(one_flops / (peak * eff), (0 if resident else wbytes) / (DRAM_BW * chips))
    return dict(id=sc["id"], prec=prec, eff=eff, zmask=int(zmask), chips=chips,
                pflop=(flops_useful + enc_flops) / 1e15, t_mx=t_mx, t_vpu=t_vpu, t_core=t_core, t_dram=t_dram,
                t_overlap=t_overlap, t_serial=t_serial, vpu_share=t_vpu / t_serial,
                group=group, resident=int(resident), dram_gb=dram_bytes / 1e9, t_one_ms=t_one * 1e3,
                pred_params_m=P / 1e6, att_share=att / flops_useful)


def gpu_ref():
    g = WL["wm_reference_gpu"]["rtx4090"]
    w1 = next(s for s in WL["wm_scenarios"] if s["id"] == "W1")
    r = scenario(w1, "bf16", 1.0)
    util = r["pflop"] * 1e15 / (g["measured_W1_s_per_action"] * g["bf16_tflops_fp32acc"] * 1e12)
    return util, g


def main():
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    util, g = gpu_ref()
    rows = []
    for sc in WL["wm_scenarios"]:
        for prec in ("fp8", "bf16"):
            for en, e in EFF.items():
                for chips in (1.0, DUO_SCALE):
                    for zm in (False, True):
                        r = scenario(sc, prec, e, zm, chips)
                        r["eff_name"] = en
                        r["gpu4090_s"] = r["pflop"] * 1e15 / (g["bf16_tflops_fp32acc"] * 1e12 * util)
                        # procena: GPU 2029 u FP8 sa istim iskoriscenjem kao izmereni RTX 4090
                        r["gpu2029_fp8_s"] = r["pflop"] * 1e15 / (GPU2029_FP8_TF * 1e12 * util)
                        rows.append(r)
    keys = list(rows[0].keys())
    with open(os.path.join(HERE, "results", "jepa_wm.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, keys); w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()})
    print(f"D-48: {PEAK_FP8/1e12:.0f} TF FP8, DRAM {DRAM_BW/1e12:.2f} TB/s, SRAM {SRAM/2**20:.0f} MiB, "
          f"VPU {VPU_OPS/1e12:.2f} Top/s")
    print(f"RTX 4090 iskoriscenje izvedeno iz 16 s za W1: {util:.2f}")
    print(f"{'sc':3} {'prec':4} {'PFLOP':>6} {'att%':>5} {'D-48 s':>7} {'(raspon)':>14} {'Duo s':>6} "
          f"{'VPU%':>5} {'DRAM GB':>8} {'1 korak ms':>10} {'4090 s':>7} {'GPU29 s':>7}")
    for sc in WL["wm_scenarios"]:
        for prec in ("fp8", "bf16"):
            def g_(en, ch, zm=False):
                return next(r for r in rows if r["id"] == sc["id"] and r["prec"] == prec and r["eff_name"] == en
                            and r["chips"] == ch and r["zmask"] == int(zm))
            b, lo, hi, duo = g_("osn", 1.0), g_("opt", 1.0), g_("pes", 1.0), g_("osn", DUO_SCALE)
            print(f"{sc['id']:3} {prec:4} {b['pflop']:6.3f} {100*b['att_share']:5.1f} {b['t_overlap']:7.2f} "
                  f"{lo['t_overlap']:6.2f}-{hi['t_serial']:6.2f} {duo['t_overlap']:6.2f} {100*b['vpu_share']:5.1f} "
                  f"{b['dram_gb']:8.1f} {b['t_one_ms']:10.2f} {b['gpu4090_s']:7.2f} {b['gpu2029_fp8_s']:7.2f}")
    # efekat Zmask-a na W2 (blokovski kauzalno, 4 kadra)
    a = next(r for r in rows if r["id"] == "W2" and r["prec"] == "fp8" and r["eff_name"] == "osn" and r["chips"] == 1.0 and r["zmask"] == 0)
    b = next(r for r in rows if r["id"] == "W2" and r["prec"] == "fp8" and r["eff_name"] == "osn" and r["chips"] == 1.0 and r["zmask"] == 1)
    print(f"W2 FP8: bez Zmask {a['t_mx']:.2f} s niza, sa Zmask {b['t_mx']:.2f} s ({100*(a['t_mx']/b['t_mx']-1):.1f} % razlike)")


if __name__ == "__main__":
    main()
