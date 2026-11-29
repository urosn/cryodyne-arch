#!/usr/bin/env python3
"""CRYODYNE korak 2a: analiticki (roofline) model varijanti arhitekture.

Za svaki scenario iz step0/workloads.yaml i svaku varijantu iz step2/variants.yaml racuna:
  - dekodiranje: bajtove po koraku (tezine sa MoE efektom batch-a, KV, stanje), FLOP-ove po vrsti
    (matricni, atencija, rekurencija), vreme koraka kao maksimum ogranicenja + fiksni trosak po sloju,
    tokene u sekundi i sta je usko grlo;
  - prefill (8192 tokena, batch 1): vreme do prvog tokena (TTFT);
  - grananje: vreme pravljenja nove grane (samo stanje iz SRAM-a / DRAM-a naspram punog kopiranja);
  - da li scenario staje u memoriju kartice; grubu povrsinu cipa.

Ovo je model PRVOG REDA: preklapanje je idealno (max umesto zbira), nema kasnjenja memorije,
nema nebalansa MoE eksperata. Sluzi za odbacivanje losih varijanti, ne za konacne brojke.
Pokretanje:  python3 arch_model.py   (iz direktorijuma step2)
"""
import csv, os, sys, yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "step0"))
from footprint import model_stats, mlp_params  # noqa: E402

GB = 1e9


def model_extra(md):
    """Dodatne velicine potrebne za korak 2 (pored footprint.model_stats)."""
    s = model_stats(md)
    h, L = md["hidden"], md["layers"]
    n_layers = sum(L.values())  # broj podslojeva (mesanje sekvence i MLP/MoE se broje odvojeno)
    moe = md.get("moe")
    expert_p = moe_layers = 0
    if moe:
        expert_p = mlp_params(h, moe["expert_intermediate"], True)
        moe_layers = sum(L.values()) - moe.get("first_dense_layers", 0)
    non_expert_active = s["body_active"] - (moe_layers * moe["active"] * expert_p if moe else 0)
    lm_head = md["vocab"] * h
    # FLOP-ovi atencije po tokenu po jedinici konteksta (QK^T i AV), po svim slojevima atencije
    att_per_ctx = 0
    if "attention" in L and "attention" in md:
        a = md["attention"]
        att_per_ctx += 4 * a["q_heads"] * a["head_dim"] * L["attention"]
    if "mla" in L:
        m = md["mla"]  # apsorbovana MLA: rad nad latentom ranga kv_lora_rank (+rope)
        att_per_ctx += 2 * m["heads"] * (2 * m["kv_lora_rank"] + m["qk_rope"]) * L["mla"]
    # FLOP-ovi rekurencije po tokenu (azuriranje + citanje stanja)
    rec = 0
    if "mamba2" in L:
        m = md["mamba2"]; rec += 6 * m["heads"] * m["head_dim"] * m["state"] * L["mamba2"]
    if "gated_deltanet" in L:
        g = md["gated_deltanet"]; rec += 8 * g["v_heads"] * g["k_dim"] * g["v_dim"] * L["gated_deltanet"]
    if "kda" in L:
        k = md["kda"]; rec += 8 * k["heads"] * k["head_dim"] ** 2 * L["kda"]
    return dict(s, n_layers=n_layers, moe=moe, expert_p=expert_p, moe_layers=moe_layers,
                non_expert_active=non_expert_active, lm_head=lm_head, att_per_ctx=att_per_ctx, rec_per_tok=rec)


def unique_experts(moe, batch_tokens):
    E, a = moe["experts"], moe["active"]
    return E * (1 - (1 - a / E) ** batch_tokens)


def eval_scenario(sc, md, mx, v, d, cfg):
    fmts = cfg["formats"]
    wbits, eb, kvb, sb = fmts[sc["format"]], cfg["embedding_bits"], cfg["kv_bits"], cfg["state_bits"]
    chips = v.get("chips", 1)
    link = 0.9 if chips > 1 else 1.0
    bw = v["dram_gbs"] * GB * chips * d["dram_eff"] * link
    mm = v["mm_tflops"] * 1e12 * chips * link
    vec = v["vec_tflops"] * 1e12 * chips * link
    rec_eff = d["rec_eff_unit"] if v["rec_unit"] else d["rec_eff_generic"]
    sram = v["sram_mb"] * 1e6 * chips

    nb, bt = sc.get("branches", 1), sc.get("branch_tokens", 0)
    B, C = sc["batch"], sc["context"]
    Be = B * nb                                     # broj sekvenci koje se dekodiraju u jednom koraku
    ctx_avg = C + (bt / 2 if nb > 1 else 0)         # prosecan kontekst grane tokom grananja

    # ---------- dekodiranje, jedan korak za ceo batch ----------
    if mx["moe"]:
        ue = unique_experts(mx["moe"], Be)
        w_params = mx["non_expert_active"] + mx["moe_layers"] * ue * mx["expert_p"]
    else:
        w_params = mx["non_expert_active"]
    w_bytes = w_params * wbits / 8 + mx["lm_head"] * eb / 8
    kv_tok = mx["kv_per_tok"] * kvb / 8
    kv_bytes = kv_tok * B * (C + (nb * bt / 2 if nb > 1 else 0))   # deljeni prefiks se cita jednom
    st_total = mx["state_per_seq"] * sb / 8 * Be
    resident = 0.0
    if v["state_fabric"] and st_total > 0:
        resident = min(1.0, sram * d["state_fabric_share"] / st_total)
    st_bytes = 2 * st_total * (1 - resident)
    dram_bytes = w_bytes + kv_bytes + st_bytes

    act_params = mx["non_expert_active"] + (mx["moe_layers"] * mx["moe"]["active"] * mx["expert_p"] if mx["moe"] else 0) + mx["lm_head"]
    f_mm = 2 * act_params * Be
    f_att = mx["att_per_ctx"] * ctx_avg * Be
    f_rec = mx["rec_per_tok"] * Be
    t_mem = dram_bytes / bw
    t_mm = f_mm / (mm * d["mm_eff"])
    t_att = f_att / (mm * d["attn_eff"])
    t_rec = f_rec / (vec * rec_eff)
    t_ovh = mx["n_layers"] * v["layer_overhead_us"] * 1e-6
    parts = {"memorija": t_mem, "matrice": t_mm, "atencija": t_att, "rekurencija": t_rec}
    bott = max(parts, key=parts.get)
    t_step = max(parts.values()) + t_ovh
    if t_ovh > max(parts.values()):
        bott = "fiksni trosak"
    tok_s_seq = 1 / t_step                         # tokena u sekundi po sekvenci (korisniku/grani)
    tok_s_total = Be / t_step

    # ---------- prefill: T tokena, jedna sekvenca ----------
    T = min(d["prefill_tokens"], C)
    w_all = (mx["body_total"] * wbits + mx["emb"] * eb) / 8
    pf_mm = 2 * act_params * T
    pf_att = mx["att_per_ctx"] * T * T / 2
    pf_rec = mx["rec_per_tok"] * T * 3              # chunked oblik: oko 3x vise rada, ali na matricnoj jedinici
    t_pf = max(w_all / bw, pf_mm / (mm * d["mm_eff"]), pf_att / (mm * 0.5),
               pf_rec / (mm * 0.3 if v["rec_unit"] else mm * 0.1)) + mx["n_layers"] * v["layer_overhead_us"] * 1e-6 * 4

    # ---------- grananje: pravljenje jedne nove grane ----------
    st1 = mx["state_per_seq"] * sb / 8
    sram_bw = 2e12 * chips                          # assumption: unutrasnji SRAM->SRAM kopiranje 2 TB/s
    if v["state_fabric"] and st1 <= sram * d["state_fabric_share"]:
        fork_cow = st1 / sram_bw                    # copy-on-write: kopira se samo stanje, na cipu
    else:
        fork_cow = 2 * st1 / bw                     # citanje + upis kroz DRAM
    fork_full = (kv_tok * C + st1) * 2 / bw         # naivno: kopira se i KV prefiksa

    # ---------- memorija ----------
    total = (mx["body_total"] * wbits + mx["emb"] * eb) / 8 + kv_tok * B * (C + nb * bt) + mx["state_per_seq"] * sb / 8 * Be
    cap = v["dram_gb"] * chips * GB
    fits = total <= cap * 0.9
    return dict(tok_s_seq=tok_s_seq, tok_s_total=tok_s_total, step_ms=t_step * 1e3, bottleneck=bott,
                dram_GB_step=dram_bytes / GB, w_GB=w_bytes / GB, kv_GB=kv_bytes / GB, st_GB=st_bytes / GB,
                state_resident=resident, ttft_s=t_pf, prefill_T=T, fork_cow_ms=fork_cow * 1e3,
                fork_full_ms=fork_full * 1e3, mem_GB=total / GB, fits=fits)


def area(v, am):
    if v.get("chips", 1) > 1:
        return None
    phy = v["dram_gbs"] / 273 * 8 * am["lpddr_phy_mm2_per_32bit"]   # 273 GB/s ~ 8 x 32 bita
    a = (v["sram_mb"] * am["sram_mm2_per_mb"] + v["mm_tflops"] * am["mm_mm2_per_tflops"]
         + v["vec_tflops"] * am["vec_mm2_per_tflops"] + phy + am["fixed_mm2"])
    return a


def main():
    cfg = yaml.safe_load(open(os.path.join(HERE, "..", "step0", "workloads.yaml")))
    vc = yaml.safe_load(open(os.path.join(HERE, "variants.yaml")))
    d = vc["defaults"]
    allv = dict(vc["variants"]); allv.update(vc["references"])
    rows = []
    for vname, v in allv.items():
        for sc in cfg["scenarios"]:
            md = cfg["models"][sc["model"]]
            r = eval_scenario(sc, md, model_extra(md), v, d, cfg)
            rows.append(dict(variant=vname, scenario=sc["id"], segment=sc["segment"], model=sc["model"],
                             format=sc["format"], **r))
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "decode_prefill.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(x, 4) if isinstance(x, float) else x) for k, x in r.items()})
    # povrsina
    am = vc["area_model"]
    with open(os.path.join(HERE, "results", "area.csv"), "w", newline="") as f:
        wr = csv.writer(f); wr.writerow(["variant", "area_mm2_est", "low_-25%", "high_+40%", "over_limit"])
        for vname, v in vc["variants"].items():
            a = area(v, am)
            if a is None:
                wr.writerow([vname, "2 x V5", "", "", ""]); continue
            wr.writerow([vname, round(a), round(a * 0.75), round(a * 1.4), "DA" if a > am["die_limit_mm2"] else "ne"])
    # kratak ispis: tokena/s po korisniku (P) i ukupno (D)
    scen = [s["id"] for s in cfg["scenarios"]]
    print(f"{'varijanta':18}" + "".join(f"{s:>9}" for s in scen))
    for vname in allv:
        line = f"{vname:18}"
        for s in scen:
            r = next(x for x in rows if x["variant"] == vname and x["scenario"] == s)
            val = r["tok_s_seq"] if s.startswith("P") else r["tok_s_total"]
            line += f"{(('%.0f' % val) + ('' if r['fits'] else '*')):>9}"
        print(line)
    print("\nP: tokena/s po korisniku (za P7: po grani); D: ukupno tokena/s. * = ne staje u memoriju kartice.")


if __name__ == "__main__":
    main()


def sensitivity():
    """Osetljivost na dve kljucne pretpostavke: preciznost stanja i velicinu State Fabric-a."""
    cfg = yaml.safe_load(open(os.path.join(HERE, "..", "step0", "workloads.yaml")))
    vc = yaml.safe_load(open(os.path.join(HERE, "variants.yaml")))
    d = vc["defaults"]
    base = dict(vc["variants"]["V5_sram128_bw512"])
    cases = [("V5 stanje FP32 (osnova)", 32, 128), ("V5 stanje BF16", 16, 128),
             ("V5 stanje FP32, SRAM 512 MB (eDRAM/3D?)", 32, 512),
             ("V5 stanje BF16, SRAM 512 MB", 16, 512),
             ("granica: neograniceni State Fabric", 32, 10 ** 7)]
    out = []
    for label, sbits, sram in cases:
        c2 = dict(cfg); c2["state_bits"] = sbits
        v = dict(base); v["sram_mb"] = sram
        for sc in cfg["scenarios"]:
            md = cfg["models"][sc["model"]]
            r = eval_scenario(sc, md, model_extra(md), v, d, c2)
            val = r["tok_s_seq"] if sc["id"].startswith("P") else r["tok_s_total"]
            out.append([label, sc["id"], round(val), round(r["state_resident"], 3), round(r["st_GB"], 2)])
    with open(os.path.join(HERE, "results", "sensitivity_state.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(["slucaj", "scenario", "tok_s", "udeo_stanja_na_cipu", "stanje_GB_po_koraku"]); w.writerows(out)
    scen = [s["id"] for s in cfg["scenarios"]]
    print("\nOSETLJIVOST (V5): tokena/s")
    for label, *_ in cases:
        print(f"{label:42}" + "".join(f"{next(o[2] for o in out if o[0]==label and o[1]==s):>7}" for s in scen))


if __name__ == "__main__" and "--sens" in sys.argv:
    sensitivity()
