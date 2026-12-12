#!/usr/bin/env python3
"""CRYODYNE korak 2a: da li vise SRAM-a po polju (2,5 -> 3,5 -> 5 MB) pomaze baferima i prefill-u? (12. dec 2026)

Analiticki roofline model po kernelu, sa parametrima iz repozitorijuma (revd_22nm.py, node14_levers.py) i oblikom
Qwen3-Next-80B-A3B (isa/xcc/qwen3next_layer.py). Za svaki kernel racuna koliki je blok koji SRAM dozvoljava, koliki
blok treba da cip bude ogranicen racunanjem a ne memorijom, i iskoriscenje racunanja = min(1, dozvoljeno / potrebno).
To je gornja granica dobitka od SRAM-a: kernel koji je vec ogranicen racunanjem ne ubrzava se vecim SRAM-om.

Pretpostavke (nisu izmerene): efikasnost LPDDR5X 0,8; po polju 0,5 MB rezervisano za dvostruke bafere tezina, izlaze,
statistike i tabele sesija; MXFP4 = 0,53 bajta po tezini sa skalama i dvostruka brzina (D-014).
Pokretanje: python3 step2/sram_buffers.py  -> step2/results/sram_buffers.csv
"""
import csv
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import revd_22nm as d  # noqa: E402

# ---------------- model (isa/xcc/qwen3next_layer.py)
HID, EXP, EI, TOPK = 2048, 512, 512, 10
ATT_LAYERS, GDN_LAYERS = 12, 36
QH, KVH, HD = 16, 2, 256              # attention: 16 upita, 2 KV glave po 256
G = QH // KVH                         # GQA grupa
ACTIVE_PARAMS = 3.0e9                 # A3B
TOTAL_PARAMS = 80e9
STATE_MB_FP16 = 36.0                  # stanje jednog agenta (DECISIONS Q-003)

# ---------------- cip
BUS_BITS, MTS = 1024, 8533
BW_EFF = 0.80
RESERVED_MB = 0.5
FP8_B, MX4_B = 1.0, 0.53

NODES = {  # cvor: (takt GHz, mm2 po MB SRAM-a, cena plocice USD, gustina gresaka po cm2)
    22: (0.90, d.PHYS["sram_mm2_per_mb"], d.COST["wafer_usd"], d.COST["d0_per_cm2"]),
    14: (1.15, 1.0, 6000.0, 0.10),    # kao node14_levers.py / tco_3y.py (PHYS14, COST14, radna tacka 1,15 GHz)
}
BASE_DIE = {(22, 48): 451, (22, 64): 573, (14, 48): 262, (14, 64): 327}   # step2/results/node14_levers.csv (ISA 0.3.8)
SRAM_PER_TILE = (2.5, 3.5, 5.0)


def chip(arrays, node):
    f = NODES[node][0]
    fp8 = arrays * 4096 * 2 * f * 1e9          # FLOP/s
    bw = BUS_BITS * MTS / 8 * 1e6 * BW_EFF     # B/s
    return dict(tiles=arrays // 2, fp8=fp8, fp4=2 * fp8, bw=bw)


def dense_gemm(c, act_mb, k_bytes, w_bytes, fl, T):
    """Tezine iz DRAM-a, blok aktivacija od Tb tokena u svakom polju; svaka tezina se koristi Tb puta po prolazu."""
    tb_max = act_mb * 1e6 / k_bytes
    tb = min(T, tb_max)
    tb_need = fl / (2 / w_bytes * c["bw"])    # 2 FLOP po tezini po tokenu
    return tb_max, tb_need, min(1.0, tb / tb_need)


def moe(c, act_mb, w_bytes, fl, T):
    """Ekspert vidi samo svoje tokene: T * TOPK / EXP; SRAM ogranicava tek kad bi tokena po ekspertu bilo vise od bloka."""
    tpe = T * TOPK / EXP
    tb_max = act_mb * 1e6 / HID
    tb = min(tpe, tb_max)
    tb_need = fl / (2 / w_bytes * c["bw"])
    return tpe, tb_need, min(1.0, tb / tb_need)


def attention(c, act_mb, fl):
    """Flash-atencija sa GQA pakovanjem: blok od Bq redova za svih G glava jedne KV glave; K, V u FP8 iz DRAM-a.
    Intenzitet = 2 * G * Bq FLOP po bajtu K/V. Po redu bloka: Q (FP8) + izlaz (FP32) + statistike."""
    row_bytes = G * HD * (1 + 4) + G * 16
    bq_max = act_mb * 1e6 / row_bytes
    bq_need = fl / (2 * G * c["bw"])
    return bq_max, bq_need, min(1.0, min(bq_max, 64 * max(1, int(bq_max // 64))) / bq_need)


def decode_prefix(c, sram_mb_total, prefix_tok, batch):
    """Dekodiranje: deo saobracaja po koraku koji se usteda ako KV zajednickog prefiksa stoji u SRAM-u."""
    prefix_mb = prefix_tok * ATT_LAYERS * KVH * HD * 2 * FP8_B / 1e6
    frac_exp = 1 - (1 - TOPK / EXP) ** batch                   # udeo eksperata koje batch dotakne po sloju
    moe_share = (TOTAL_PARAMS - ACTIVE_PARAMS) / TOTAL_PARAMS
    weights_mb = (ACTIVE_PARAMS * (1 - moe_share) + TOTAL_PARAMS * moe_share * frac_exp) * MX4_B / 1e6
    weights_mb = max(weights_mb, ACTIVE_PARAMS * MX4_B / 1e6)
    traffic_mb = weights_mb + prefix_mb + batch * STATE_MB_FP16
    fits = prefix_mb <= sram_mb_total
    return prefix_mb, traffic_mb, (prefix_mb / traffic_mb if fits else 0.0)


def die_cost(area, node):
    _, _, wafer, d0 = NODES[node]
    dd = 300.0
    gross = math.pi * (dd / 2) ** 2 / area - math.pi * dd / math.sqrt(2 * area)
    yld = math.exp(-d0 * area / 100)
    return wafer / (gross * yld), yld


def main():
    rows = []
    for node in (22, 14):
        for arrays in (48, 64):
            c = chip(arrays, node)
            base_area = BASE_DIE[(node, arrays)]
            base_cost, _ = die_cost(base_area, node)
            for mb in SRAM_PER_TILE:
                act = mb - RESERVED_MB
                extra_mm2 = (mb - 2.5) * c["tiles"] * NODES[node][1]
                area = base_area + extra_mm2
                cost, yld = die_cost(area, node)
                tb8, need8, e8 = dense_gemm(c, act, 4096, FP8_B, c["fp8"], 8192)
                tb4, need4, e4 = dense_gemm(c, act, 4096, MX4_B, c["fp4"], 8192)
                tpe, needm, em = moe(c, act, MX4_B, c["fp4"], 8192)
                _, needm32, em32 = moe(c, act, MX4_B, c["fp4"], 32 * 8192)   # zajednicki prefill 32 agenta
                bq, needq, ea = attention(c, act, c["fp8"])
                sram_total = mb * c["tiles"] - RESERVED_MB * c["tiles"]
                pfx, tr1, s1 = decode_prefix(c, sram_total, 8192, 1)
                _, tr32, s32 = decode_prefix(c, sram_total, 8192, 32)
                rows.append(dict(
                    node=node, chip=f"D-{arrays}", sram_mb_tile=mb, sram_mb_chip=round(mb * c["tiles"], 1),
                    extra_mm2=round(extra_mm2, 1), die_mm2=round(area), die_usd=round(cost, 1),
                    die_usd_delta_pct=round(100 * (cost / base_cost - 1), 1), yield_=round(yld, 3),
                    gemm_tb_max=int(tb8), gemm_tb_need_fp8=int(math.ceil(need8)), gemm_eff_fp8=round(e8, 3),
                    gemm_tb_need_mx4=int(math.ceil(need4)), gemm_eff_mx4=round(e4, 3),
                    moe_tok_per_expert_8k=round(tpe, 1), moe_tb_need=int(math.ceil(needm)), moe_eff_8k=round(em, 3),
                    moe_eff_32x8k=round(em32, 3),
                    attn_bq_max=int(bq), attn_bq_need=int(math.ceil(needq)), attn_eff=round(ea, 3),
                    prefix8k_mb=round(pfx), decode_saved_b1_pct=round(100 * s1, 1), decode_saved_b32_pct=round(100 * s32, 2)))
    out = os.path.join(HERE, "results", "sram_buffers.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    keys = ["node", "chip", "sram_mb_tile", "extra_mm2", "die_usd_delta_pct", "gemm_tb_max", "gemm_tb_need_mx4",
            "gemm_eff_mx4", "moe_eff_8k", "moe_eff_32x8k", "attn_bq_max", "attn_bq_need", "attn_eff",
            "decode_saved_b1_pct", "decode_saved_b32_pct"]
    print(" | ".join(keys))
    for r in rows:
        print(" | ".join(str(r[k]) for k in keys))
    print("->", out)


if __name__ == "__main__":
    main()
