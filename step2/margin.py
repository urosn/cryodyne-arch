#!/usr/bin/env python3
"""CRYODYNE P-010: koliko rezerva u projektu (povrsina, snaga) menja cip i karticu na 14 nm (13. dec 2026).

Rezerva je budzet za stvari koje se jos ne vide dok se arhitektura menja; troši se kako se one dodaju i nestaje pri
konacnom rasporedu. Ovde se prikazuje odvojeno (kljuc "margin" u revd_22nm.die_area), da se vidi koliko je potroseno.
Agenti se ne menjaju (rezerva ne dodaje racunanje ni memoriju); menjaju se povrsina, prinos, cena i snaga.
Izlaz: results/margin.csv
"""
import csv, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import node14_levers as nl   # noqa: E402

LEVELS = [("bez rezerve", 0.0, 0.0), ("faza arhitekture: 15 % / 10 %", 0.15, 0.10),
          ("pocetak RTL-a: 10 % / 5 %", 0.10, 0.05), ("raspored: 4 % / 2 %", 0.04, 0.02)]
HOST_MM2 = (45.0, 75.0)   # P-008, procena na 14/16 nm

# Rezerva po bloku izvedena iz statusa u PRETPOSTAVKE.md (faza arhitekture). Kad se pretpostavka proveri, status
# se menja i rezerva bloka pada sama. Vrednosti po statusu su predlog, ne pravilo iz literature.
BY_STATUS = {"provereno": 0.03, "izmereno u modelu": 0.10, "procena": 0.20, "nepoznato": 0.30}
BLOCK_STATUS = {   # blok povrsine (revd_22nm.die_area): (status, zasto)
    "mac":  ("procena", "PE iz sinteze na ASAP7, ali gustina 7 -> 14 nm je procena (C4)"),
    "epi":  ("procena", "epilog iz sinteze na ASAP7 x gustina (C4)"),
    "skew": ("procena", "flip-flopovi iz RTL-a x gustina (C4)"),
    "tile": ("nepoznato", "upravljanje, vektorska jedinica, ruter, DMA: udeo 0,25 je pretpostavka"),
    "sram": ("izmereno u modelu", "gustina SRAM-a iz javnih podataka o bitceliji, bez memorijskog kompajlera"),
    "phy":  ("nepoznato", "LPDDR5X PHY na 14LPP nije potvrdjen (A2, Q-001)"),
    "misc": ("procena", "PCIe, C2C, CVA6, takt, test, ivica: 35 mm2 je procena"),
}
POWER_STATUS = {   # deo snage: (status, zasto)
    "mac":  ("procena", "energija po MAC-u na 14 nm (B3)"),
    "dram": ("procena", "6 pJ po bitu LPDDR5X (D1)"),
    "leak": ("nepoznato", "curenje nije modelovano; udeo ukupne snage"),
}
UNALLOC = 0.05             # neraspoređena rezerva za blokove koji se jos ne vide
LEAK_BY_STATUS = {"nepoznato": 0.08, "procena": 0.05, "izmereno u modelu": 0.03, "provereno": 0.0}


def main():
    rows = []
    for card in nl.CARDS:
        base = None
        for label, ma, mp in LEVELS:
            nl.PHYS14.update(margin_area=ma, margin_power=mp)
            h = nl.hw(card, "14nm 1.15 GHz", "lpddr", nl.FP4X2_MAC_POWER, None)
            margin_mm2 = h["area"] - h["area"] / (1 + ma)
            base = base or h
            rows.append(dict(card=card[0], level=label, margin_area=ma, margin_power=mp, die_mm2=round(h["area"]),
                             margin_mm2=round(margin_mm2), host_p008_share=f"{HOST_MM2[0] / margin_mm2:.0%}-{HOST_MM2[1] / margin_mm2:.0%}"
                             if margin_mm2 else "-", yield_=round(h["yield_"], 3), card_w=round(h["w"]), price_usd=round(h["price"]),
                             price_delta_pct=round(100 * (h["price"] / base["price"] - 1), 1),
                             w_delta_pct=round(100 * (h["w"] / base["w"] - 1), 1)))
        mb = {k: BY_STATUS[v[0]] for k, v in BLOCK_STATUS.items()}
        mpp = {k: (LEAK_BY_STATUS if k == "leak" else BY_STATUS)[v[0]] for k, v in POWER_STATUS.items()}
        nl.PHYS14.update(margin_area=0.0, margin_power=0.0, margin_blocks=mb, margin_unalloc=UNALLOC, margin_power_parts=mpp)
        h = nl.hw(card, "14nm 1.15 GHz", "lpddr", nl.FP4X2_MAC_POWER, None)
        nl.d.PHYS.update(nl.PHYS14, f_ghz=1.15)
        a = nl.d.die_area(card[1], nl.LPDDR["bus"])
        margin_mm2 = a["margin"]
        rows.append(dict(card=card[0], level="po statusu bloka (PRETPOSTAVKE.md) + 5 % nerasporedjeno", margin_area="po bloku",
                         margin_power="po delu", die_mm2=round(h["area"]), margin_mm2=round(margin_mm2),
                         host_p008_share=f"{HOST_MM2[0] / margin_mm2:.0%}-{HOST_MM2[1] / margin_mm2:.0%}",
                         yield_=round(h["yield_"], 3), card_w=round(h["w"]), price_usd=round(h["price"]),
                         price_delta_pct=round(100 * (h["price"] / base["price"] - 1), 1),
                         w_delta_pct=round(100 * (h["w"] / base["w"] - 1), 1)))
        if card == nl.CARDS[0]:
            print("rezerva po bloku (mm2):", {k: round(v * mb.get(k, 0), 1) for k, v in a.items() if k != "margin"},
                  "nerasporedjeno:", round(sum(v for k, v in a.items() if k != "margin") * UNALLOC, 1))
        nl.PHYS14.update(margin_blocks=None, margin_unalloc=0.0, margin_power_parts=None)
    out = os.path.join(HERE, "results", "margin.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    for r in rows:
        print(" | ".join(str(v) for v in r.values()))
    print("->", out)


if __name__ == "__main__":
    main()
