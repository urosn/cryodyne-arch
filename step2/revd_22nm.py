#!/usr/bin/env python3
"""CRYODYNE korak 2a-revD: varijante rev D na 22 nm (ciljni cvor) prema GPU-u iz 2029.

Cilj iz Q-019: >= 1,5x agenata (krug < 10 s) nad pretpostavljenim GPU-om za radne stanice iz 2029
("umereno": 1,5x racunanja i 1,3x propusnosti RTX PRO 6000, 96 GB). Ovde se za svaku varijantu
cipa na 22 nm racuna: broj agenata (simulacija roja, iste softverske mere kao osnova), povrsina,
snaga kartice, cena kartice (BOM) i mere po dolaru i po vatu.

Svaka brojka osim cene memorije je PRETPOSTAVKA (vidi PHYS i COST). Cena LPDDR5X proverena
8. dec 2026: ~14-15 USD/GB (memorymarket.com, memoryindex.io).
Izlaz: results/revd_22nm.csv. Pokretanje: python3 revd_22nm.py
"""
import csv, math, os

import swarm_sim as s
import revc_sensitivity as r

# ---------------- fizicke pretpostavke za 22 nm (GF 22FDX ili slicno) ----------------
PHYS = dict(
    f_ghz=0.90,              # takt nizova na 22 nm (rev C na 16 nm: 1,22 GHz)
    pe_um2_asap7=96.6,       # izmereno sintezom (step3): PE FP8 + FP4x2 na ASAP7
    dens_7_to_22=6.0,        # odnos gustine 7 -> 22 nm (raspon 5-8)
    util=0.70,               # iskoriscenje povrsine u nizu
    skew_um2_asap7_per_array=14100,  # task 52: SWAP token + skewed LDW delay lines, 48.5k flip-flops per 64 x 64 array (rtl/xcry_mx.v SKEW = 1) x 0.29 um2 (ASAP7 DFFHQNx1)
    epi_um2_asap7_per_array=162500,  # 0.3.8 (D-016): MX.ST epilogue, 64 basic lanes (BF16 multipliers) + 32 shared exp / 1/x lanes + row tree (D-015 with 16: 97,300)
    tile_overhead=0.25,      # VU, Snitch, ruter, DMA po polju, kao udeo povrsine nizova
    sram_mm2_per_mb=1.6,     # SRAM makroi na 22 nm (bitcelija ~0,11 um2, sa periferijom)
    sram_mb_per_array=1.25,  # kao rev C (2,5 MB po polju sa dva niza)
    phy_mm2_per_64bit=2.5,   # LPDDR5X PHY + kontroler na 22 nm, po 64 bita
    misc_mm2=45.0,           # PCIe 5 x16, C2C, CVA6, takt, test, ivica
    pj_per_mac=0.80,         # FP8 MAC na 22 nm (rev C, 16 nm: 0,40 srednje)
    pj_per_bit_dram=6.0,     # LPDDR5X (nije provereno)
    mac_util=0.80, dram_util=0.60, sram_noc=0.25, rest=0.20,
    stu_macs=128,            # ISA 0.3: STU.GDN sirina W po polju (OTVORENA ODLUKA 1: 64 / 128 / 256)
    stu_mac_per_elem=3,      # ISA 0.3: STU.GDN radi 3 MAC po elementu stanja po tokenu (isa/xcrysim, izmereno)
    board_w=40.0, board_w_per_extra_chip=10.0,
    margin_area=0.0, margin_power=0.0,   # P-010: jedinstvena rezerva (npr. 0,15 / 0,10 u fazi arhitekture); 0 = bez rezerve, kao ranije
    margin_blocks=None,      # P-010: rezerva po bloku povrsine, npr. {"phy": 0.30, "sram": 0.10, ...}; ako je zadato, zamenjuje margin_area
    margin_unalloc=0.0,      # P-010: neraspoređena rezerva povrsine za blokove koji se jos ne vide (udeo zbira)
    margin_power_parts=None, # P-010: rezerva snage po delu {"mac": .., "dram": .., "leak": ..}; leak = udeo ukupne snage (curenje nije modelovano)
)
COST = dict(
    usd_per_gb=15.0,          # PROVERENO 8. dec 2026: LPDDR5X ~14,3-15,0 USD/GB
    wafer_usd=3500.0,         # 22 nm, pretpostavka (raspon 2500-4500; livnice najavljuju +5-10%)
    d0_per_cm2=0.08,          # gustina gresaka, pretpostavka
    pkg_test_usd_base=55.0, pkg_test_usd_per_100mm2=10.0,
    board_usd={2: 380.0, 4: 650.0},   # PCB, VRM, hladnjak, konektori, pretpostavka
    markup=1.8, nre_usd=4.5e6, volume=10000,   # maske + IP licence na 22 nm, amortizacija
)
GPU_PRICE_2029 = 9000.0       # pretpostavka (RTX PRO 6000 danas ~8500-10000, NIJE PROVERENO)
RETICLE_MM2 = 800.0           # prakticna granica (fizicka ~858 mm2)
CARD_W_MAX = 600.0            # 12V-2x6 + slot, kartica za radne stanice

# varijante: (ime, broj nizova po cipu, cipova po kartici, sirina magistrale po cipu, MT/s, GB po cipu)
VARIANTS = [
    ("D-48 Duo",        48, 2, 1024, 8533, 128),
    ("D-64 Duo",        64, 2, 1024, 8533, 128),
    ("D-64 Duo 6400",   64, 2, 1024, 6400, 128),
    ("D-96 Duo",        96, 2, 1024, 8533, 128),
    ("D-48 Quad",       48, 4, 1024, 8533, 128),
    ("D-48 Quad 64 GB", 48, 4, 1024, 8533, 64),
    ("D-64 Quad",       64, 4, 1024, 8533, 128),
]


def die_area(arrays, bus_bits):
    p = PHYS
    pe = p["pe_um2_asap7"] * p["dens_7_to_22"] / p["util"]
    mac = arrays * 4096 * pe / 1e6
    epi = arrays * p["epi_um2_asap7_per_array"] * p["dens_7_to_22"] / p["util"] / 1e6
    skew = arrays * p.get("skew_um2_asap7_per_array", 0) * p["dens_7_to_22"] / p["util"] / 1e6
    a = dict(mac=mac, epi=epi, skew=skew, tile=mac * p["tile_overhead"], sram=arrays * p["sram_mb_per_array"] * p["sram_mm2_per_mb"],
             phy=bus_bits / 64 * p["phy_mm2_per_64bit"], misc=p["misc_mm2"])
    mb = p.get("margin_blocks")                                     # P-010: rezerva prikazana odvojeno
    total = sum(a.values())
    a["margin"] = (sum(v * mb.get(k, 0.0) for k, v in a.items()) if mb else total * p.get("margin_area", 0.0)) \
        + total * p.get("margin_unalloc", 0.0)
    return a


def chip_perf(arrays, bus_bits, mts, gb):
    f = PHYS["f_ghz"]
    tf = arrays * 4096 * 2 * f / 1e3                     # FP8 TFLOPS; ISA 0.3: FP4 ide istom brzinom kao FP8
    # ISA 0.3 (ispravka): rekurencija ide na STU, ne na "TF/8". Model broji 8 FLOP po elementu stanja po tokenu,
    # a STU.GDN obradi W/3 elemenata po taktu po polju -> 8 * W / 3 FLOP po taktu po polju.
    stu = 8 * PHYS["stu_macs"] / PHYS["stu_mac_per_elem"] * (arrays // 2) * f / 1e3
    return dict(mm_tflops=tf, vec_tflops=stu, rec_unit=True, sram_mb=arrays * PHYS["sram_mb_per_array"],
                state_fabric=False, dram_gbs=bus_bits * mts / 8 / 1e3, dram_gb=gb, layer_overhead_us=0.5)


def chip_power(perf):
    p = PHYS
    mac = perf["mm_tflops"] / 2 * 1e12 * p["mac_util"] * p["pj_per_mac"] * 1e-12
    dram = perf["dram_gbs"] * 1e9 * 8 * p["dram_util"] * p["pj_per_bit_dram"] * 1e-12
    mp = p.get("margin_power_parts")
    if mp:
        mac, dram = mac * (1 + mp.get("mac", 0.0)), dram * (1 + mp.get("dram", 0.0))
    w = mac * (1 + p["sram_noc"]) + dram
    return w * (1 + p["rest"]) * (1 + (mp.get("leak", 0.0) if mp else p.get("margin_power", 0.0)))


def die_cost(area_mm2):
    c = COST; d = 300.0
    gross = math.pi * (d / 2) ** 2 / area_mm2 - math.pi * d / math.sqrt(2 * area_mm2)
    yld = math.exp(-c["d0_per_cm2"] * area_mm2 / 100)
    return c["wafer_usd"] / (gross * yld), yld


def bom(arrays, chips, bus_bits, gb, area):
    c = COST
    die, yld = die_cost(area)
    pkg = c["pkg_test_usd_base"] + c["pkg_test_usd_per_100mm2"] * area / 100
    mem = chips * gb * c["usd_per_gb"]
    board = c["board_usd"][chips]
    total = chips * (die + pkg) + mem + board
    price = total * c["markup"] + c["nre_usd"] / c["volume"]
    return dict(die_usd=die, yield_=yld, pkg_usd=pkg, mem_usd=mem, board_usd=board, bom_usd=total, price_usd=price)


def main():
    r.NS[:] = sorted(set(r.NS + list(range(1088, 1601, 64))))
    rows = []
    gpu_patch = {"rtx_pro_6000": {"mm_tflops": 1512, "dram_gbs": 2330}}
    gpu = {sc: r.run(r.BASE, sc, ["RTX PRO 6000 96 GB"], var_patch=gpu_patch)["RTX PRO 6000 96 GB"][1] for sc in r.SCEN}
    print("GPU 2029 umereno (krug < 10 s):", gpu, flush=True)
    rows.append(dict(varijanta="GPU 2029 umereno (pretpostavka)", cvor="-", nizova=0, cipova=1, tflops_fp8_kartica=1512,
                     tbs_kartica=2.33, gb_kartica=96, povrsina_mm2=0, snaga_w=600, bom_usd=0, cena_usd=GPU_PRICE_2029,
                     **{f"agenata_{k}": v for k, v in gpu.items()}))
    for name, arrays, chips, bits, mts, gb in VARIANTS:
        perf = chip_perf(arrays, bits, mts, gb)
        a = die_area(arrays, bits); area = sum(a.values())
        w = chips * chip_power(perf) + PHYS["board_w"] + PHYS["board_w_per_extra_chip"] * (chips - 1)
        b = bom(arrays, chips, bits, gb, area)
        vn = "K1_REVD_" + name.replace(" ", "_").replace("-", "_")   # ISA 0.3: prefiks K1 -> model koristi K1 putanju
        s.ALLV[vn] = dict(perf, chips=chips, note=name)
        dev = f"{name} {chips * gb} GB"
        s.DEVICES[dev] = (vn, None, 50.0, 0.001, True)
        ag = {sc: r.run(r.BASE, sc, [dev])[dev][1] for sc in r.SCEN}
        row = dict(varijanta=name, cvor="22 nm", nizova=arrays, cipova=chips, tflops_fp8_kartica=round(perf["mm_tflops"] * chips),
                   tbs_kartica=round(perf["dram_gbs"] * chips / 1e3, 2), gb_kartica=gb * chips, povrsina_mm2=round(area),
                   snaga_w=round(w), bom_usd=round(b["bom_usd"]), cena_usd=round(b["price_usd"]),
                   **{f"agenata_{k}": v for k, v in ag.items()})
        rows.append(row)
        rel = " ".join(f"{k}:{ag[k] / gpu[k]:.2f}x" for k in r.SCEN)
        print(f"  {name:16} {row['tflops_fp8_kartica']:5} TF {row['tbs_kartica']:4} TB/s {row['gb_kartica']:4} GB | "
              f"cip {area:4.0f} mm2 (prinos {b['yield_']:.2f}) | kartica {w:4.0f} W | BOM {b['bom_usd']:6.0f} cena {b['price_usd']:6.0f} | "
              f"agenata {ag} | prema GPU 2029: {rel}", flush=True)
    for row in rows:
        for k in r.SCEN:
            row[f"odnos_{k}"] = round(row[f"agenata_{k}"] / gpu[k], 2)
            row[f"agenata_{k}_po_1000usd"] = round(row[f"agenata_{k}"] / row["cena_usd"] * 1000, 1)
    os.makedirs(os.path.join(s.HERE, "results"), exist_ok=True)
    with open(os.path.join(s.HERE, "results", "revd_22nm.csv"), "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[-1].keys())); wr.writeheader(); wr.writerows(rows)


if __name__ == "__main__":
    main()
