"""Whole Qwen3-Next-80B-A3B layer on one K1 D-48 chip (24 tiles, 0.9 GHz), prefill of T tokens.

Every row says whether it is simulated (xcrysim, numbers checked against NumPy) or estimated.
Model shape (config of Qwen3-Next-80B-A3B): hidden 2048, 48 layers = 36 Gated DeltaNet + 12 full
attention, GDN 16 key / 32 value heads of 128, attention 16 query / 2 KV heads of 256, MoE with 512
experts of intermediate size 512, 10 routed + 1 shared per token.
"""
import math

HID, EXP, EI, TOPK = 2048, 512, 512, 10


def measure(T=512, tiles=24, quick=False):
    import gemm
    import gdn_layer
    import attn_prefill
    rows = []

    def add(layer, part, cyc, how):
        rows.append(dict(layer=layer, part=part, cycles=int(cyc), how=how))
    blocks = T / 256
    g_in = gemm.run_gemm(256, HID, 12288, tiles)["cycles"]
    add("GDN", "in_proj_qkvz + ba (2048 -> 12288 + 64), FP8", g_in * blocks * (12288 + 64) / 12288, "simulated (256-token blocks)")
    pr, _ = gdn_layer.tune_head(T, iters=0 if quick else 4)
    rec = gdn_layer.run_layer(T, prio=pr, check=not quick)
    add("GDN", "chunked recurrence, 32 heads (LPDDR5X streamed)", rec["cycles"], "simulated, err %.2f %%" % (100 * rec["err"]))
    g_out = gemm.run_gemm(256, 4096, 2048, 8)["cycles"] * 8 / tiles
    add("GDN", "out_proj (4096 -> 2048), FP8", g_out * blocks, "simulated on 8 tiles, scaled to 24")
    vpu = (8192 * 4 + 4096 * 6) * T / (tiles * 64)
    add("GDN", "conv1d (k = 4) + gated RMSNorm on the VPU", vpu, "estimate: ops / (24 x 64 lanes)")
    add("ATT", "q (+gate), k, v projections (2048 -> 9216), FP8", g_in * blocks * 9216 / 12288, "scaled from in_proj")
    at = attn_prefill.run_attn(T, 256)
    heads_per_tile = math.ceil(16 / tiles)
    add("ATT", "causal attention, 16 heads of 256", at["cycles"] * heads_per_tile, "simulated per head, err %.2f %%" % (100 * at["err"]))
    add("ATT", "o_proj (4096 -> 2048), FP8", g_out * blocks, "simulated on 8 tiles, scaled to 24")
    m_tok = max(1, round(T * TOPK / EXP))
    gu = gemm.run_gemm(max(16, m_tok), HID, 2 * EI, 1)["cycles"]
    dn = gemm.run_gemm(max(16, m_tok), EI, HID, 1)["cycles"]
    per_tile = math.ceil(EXP / tiles)
    add("MoE", f"512 routed experts, ~{m_tok} tokens each, {per_tile} per tile", (gu + dn) * per_tile,
        "simulated per expert (weights from LPDDR5X)")
    sh = (gemm.run_gemm(256, HID, 2 * EI, 1)["cycles"] + gemm.run_gemm(256, EI, HID, 1)["cycles"]) * blocks / tiles
    add("MoE", "shared expert", sh, "simulated on 1 tile, split over 24")
    add("MoE", "router (2048 -> 512) + top-10", HID * EXP * T / (tiles * 2 * 4096) + 2 * T * EXP / (tiles * 64),
        "estimate")
    return rows


def summary(rows, T):
    tot = {}
    for r in rows:
        tot[r["layer"]] = tot.get(r["layer"], 0) + r["cycles"]
    gdn = tot["GDN"] + tot["MoE"]
    att = tot["ATT"] + tot["MoE"]
    model = 36 * gdn + 12 * att
    return dict(gdn_layer=gdn, att_layer=att, model_cycles=model, model_ms=model / 0.9e6,
                tok_per_s=T / (model / 0.9e9), moe_share=48 * tot["MoE"] / model)
