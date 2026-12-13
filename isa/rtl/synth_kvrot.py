"""Q-027: površina Xcry_Zkvrot (RoPE u DMA prenosu) — Yosys + ASAP7, preračunato na 22 nm kao u synth_area.py.

Meri jednu traku za rotaciju (xcry_kvrot.v, 4 množenja + 2 sabiranja po paru) u BF16 i FP32 obliku, pa iz toga
računa tri izvedbe po polju i za čip D-48 (24 polja):
  A  trake + cela tabela cos / sin (FRAME pozicija x 64 para, BF16) u NOVOM SRAM-u
  A' trake + cela tabela u POSTOJEĆEM SRAM-u polja (nema nove površine; zauzima ~11 % od 2,5 MB)
  B  dvostepena tabela (pozicija = 32 a + b; 34 + 32 reda) + drugi skup traka koji sklapa cos/sin(a + b)
Brzina: P parova po taktu; 16 parova pokriva čitanje FP8 ključeva pri 50 B/takt po polju i kada je rotirano
cela dimenzija glave (najgori slučaj, d = 128); za Gemma 4 E2B (D = 512, rotira se 128) dovoljno je 4.

    python3 synth_kvrot.py              # piše results/area_kvrot.csv i ispisuje tabelu
ASAP7 se ne može proizvesti; kao u step3 i synth_area.py služi za red veličine (gustina 7 -> 22 nm x6, iskorišćenje 70 %).
Yosys može biti i YoWASP (pip install yowasp-yosys): radi se u privremenom direktorijumu sa relativnim putanjama.
"""
import csv
import os
import re
import shutil
import subprocess
import tempfile

import synth_area as S

HERE = os.path.dirname(os.path.abspath(__file__))
FRAME, PAIRS = 1072, 64                 # pozicije okvira (rad o SGF-u, Gemma 4 E2B), parova po ključu (128 rotiranih dim.)
SRAM_MM2_PER_MB = 1.6                   # step2/revd_22nm.py
TILES, DIE_MM2 = 24, 457.1              # D-48, step2/revd_22nm.py die_area(48, 1024)


def lane_area(narrow):
    lib = S.fetch()
    with tempfile.TemporaryDirectory() as d:
        for f in ("fp32.v", "xcry_kvrot.v"):
            shutil.copy(os.path.join(HERE, f), d)
        for f in ("SEQ.lib", "MERGED.lib"):
            shutil.copy(os.path.join(lib, f), d)
        script = (f"read_verilog -sv fp32.v xcry_kvrot.v; chparam -set NARROW {narrow} xcry_kvrot_lane; "
                  "synth -top xcry_kvrot_lane -flatten -noabc; dfflegalize -cell $_DFF_P_ 01; "
                  "dfflibmap -liberty SEQ.lib; abc -liberty MERGED.lib; opt_clean; "
                  "tee -o stat.txt stat -liberty MERGED.lib -liberty SEQ.lib")
        subprocess.run(["yosys", "-q", "-p", script], cwd=d, capture_output=True, text=True, check=True)
        txt = open(os.path.join(d, "stat.txt")).read()
    return float(re.findall(r"Chip area for module '\\\w+': ([0-9.]+)", txt)[-1])


def run(out_csv=None, pairs_per_cycle=(16, 4)):
    lanes = {"BF16": lane_area(1), "FP32": lane_area(0)}
    to22 = S.DENS / S.UTIL / 1e6                                  # um2 ASAP7 -> mm2 na 22 nm
    table_full_mb = FRAME * PAIRS * 4 / 2 ** 20                    # cos + sin BF16
    table_2lvl_mb = (34 + 32) * PAIRS * 4 / 2 ** 20
    rows = []
    for prec, a in lanes.items():
        for p in pairs_per_cycle:
            lane = p * a * to22
            for name, tile in (("A: trake + cela tabela u novom SRAM-u", lane + table_full_mb * SRAM_MM2_PER_MB),
                               ("A': trake, tabela u postojećem SRAM-u", lane),
                               ("B: dvostepena tabela + drugi skup traka", 2 * lane + table_2lvl_mb * SRAM_MM2_PER_MB)):
                rows.append(dict(precision=prec, pairs_per_cycle=p, option=name, lane_um2_asap7=round(a, 1),
                                 tile_mm2=round(tile, 4), chip_mm2=round(TILES * tile, 2),
                                 die_pct=round(100 * TILES * tile / DIE_MM2, 2)))
    if out_csv:
        with open(out_csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader(); w.writerows(rows)
    return lanes, rows, table_full_mb, table_2lvl_mb


if __name__ == "__main__":
    lanes, rows, tf, t2 = run(os.path.join(HERE, "results", "area_kvrot.csv"))
    print({k: round(v, 1) for k, v in lanes.items()}, f"tabela: cela {tf * 1024:.0f} KB, dvostepena {t2 * 1024:.1f} KB po polju")
    for r in rows:
        print(f"{r['precision']:5s} {r['pairs_per_cycle']:3d} par/takt  {r['option']:45s} {r['tile_mm2']:.4f} mm2/polje"
              f"  {r['chip_mm2']:6.2f} mm2/čip  {r['die_pct']:.2f} % čipa")
