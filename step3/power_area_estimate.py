#!/usr/bin/env python3
"""CRYODYNE korak 3 (pre PDK-a): gruba povrsina MAC nizova i snaga cipa K1-16 rev C (Q-014).

Ulazi:
  - IZMERENO (sinteza, rtl/pe_fp8.v, Yosys + ASAP7 7 nm prediktivni PDK, RVT, TT; rtl/pe_fp4x2_*.stat):
    povrsina jednog PE-a sa FP8 mnozenjem i sa FP4 x 2 rezimom. ASAP7 se NE moze proizvesti; sluzi samo
    za odnos izmedju varijanti i za red velicine.
  - PRETPOSTAVKE (rasponi): odnos gustine 7 nm -> 16 nm, iskoriscenje povrsine, energija po MAC-u,
    energija LPDDR5X po bitu, udeo SRAM/mreze/vektorske jedinice/upravljanja/curenja.
Izlaz: results/power_area.csv i ispis. Pokretanje: python3 power_area_estimate.py
"""
import csv, os, re

HERE = os.path.dirname(os.path.abspath(__file__))


def pe_area(path):
    txt = open(path).read()
    return float(re.search(r"Chip area for module '\\pe': ([0-9.]+)", txt).group(1))


def main():
    a8 = pe_area(os.path.join(HERE, "rtl", "pe_fp4x2_0.stat")); a4 = pe_area(os.path.join(HERE, "rtl", "pe_fp4x2_1.stat"))
    arrays = 64; pes = 64 * 64 * arrays; f_ghz = 1.22
    rows = []
    print(f"PE u ASAP7 (izmereno sintezom): FP8 {a8:.1f} um2, FP8 + FP4x2 {a4:.1f} um2 (+{(a4 / a8 - 1) * 100:.0f}%)")
    for name, dens, util, e_mac, e_bit, util_dram in [
        ("povoljno", 2.5, 0.75, 0.25, 4.0, 0.6),
        ("srednje", 3.0, 0.70, 0.40, 6.0, 0.6),
        ("nepovoljno", 3.5, 0.60, 0.60, 8.0, 0.8),
    ]:
        mac_mm2 = pes * a4 * dens / util / 1e6
        p_mac = pes * f_ghz * 1e9 * 0.8 * e_mac * 1e-12           # 80% iskoriscenja pri obradi ulaza
        p_sram_noc = 0.25 * p_mac                                   # pretpostavka
        p_dram = 1092e9 * 8 * util_dram * e_bit * 1e-12            # 1024 bita LPDDR5X-8533
        p_rest = 0.20 * (p_mac + p_sram_noc + p_dram)              # VU, upravljanje, PCIe, curenje (pretpostavka)
        chip = p_mac + p_sram_noc + p_dram + p_rest
        card = 2 * chip + 40                                        # +40 W: plocica, napajanje, 256 GB (pretpostavka)
        rows.append(dict(scenario=name, density_7_to_16=dens, area_util=util, pJ_per_mac=e_mac, pJ_per_bit_dram=e_bit,
                         mac_arrays_mm2_16nm=round(mac_mm2), chip_W=round(chip), card_duo_W=round(card),
                         p_mac_W=round(p_mac), p_dram_W=round(p_dram)))
        print(f"  {name:10}: MAC nizovi ~{mac_mm2:4.0f} mm2 na 16 nm | cip ~{chip:4.0f} W (MAC {p_mac:3.0f}, DRAM {p_dram:3.0f}) "
              f"| kartica Duo ~{card:4.0f} W")
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "power_area.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
