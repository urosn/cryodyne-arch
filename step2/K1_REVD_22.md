# K1-22 rev D — ciljna arhitektura na 22 nm (predlog P-006, 8. dec 2026)

Pokretanje: `python3 step2/revd_22nm.py` (rezultat `step2/results/revd_22nm.csv`).
Živi BOM sa formulama: Sheet „CRYODYNE K1-22 rev D — BOM“ (https://claude.ai/artifact/CUBPCcM5qj4UfRxQ6HBxNw).

## 1. Polazno pitanje

Q-019 je pokazao da rev C (16/12 nm) ne pobeđuje GPU za radne stanice iz 2029. Cilj je postavljen kao
≥ 1,5× agenata (krug < 10 s) nad pretpostavljenim GPU-om „2029 umereno“ (1,5× računanja i 1,3×
propusnosti RTX PRO 6000, 96 GB). Ciljni čvor je **22 nm**.

## 2. Šta 22 nm može (sve osim cene memorije su pretpostavke)

Takt 0,9 GHz; PE iz sinteze na ASAP7 × 6 (gustina 7 → 22 nm) / 0,7; SRAM 1,6 mm²/MB; PHY 2,5 mm² po 64 bita;
0,8 pJ po FP8 MAC; LPDDR5X 6 pJ/bit.

| Varijanta | TF FP8 (kartica) | TB/s | GB | Čip (mm²) | Snaga (W) | Krug < 10 s: 8k / 64k / alati | Prema GPU 2029 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| D-48 Duo | 708 | 2,18 | 256 | 384 | 465 | 136 / 56 / 448 | 0,39–0,54× |
| D-64 Duo | 944 | 2,18 | 256 | 484 | 578 | 184 / 72 / 576 | 0,43–0,69× |
| D-64 Duo, LPDDR5 6400 | 944 | 1,64 | 256 | 484 | 560 | 152 / 72 / 416 | 0,43–0,50× |
| D-96 Duo | 1.416 | 2,18 | 256 | 684 | 805 | 264 / 120 / 672 | 0,71–0,81× |
| D-48 Quad | 1.416 | 4,37 | 512 | 384 | 900 | 288 / 136 / 960 | 0,81–1,15× |
| D-48 Quad, 64 GB po čipu | 1.416 | 4,37 | 256 | 384 | 900 | 288 / 136 / 960 | 0,81–1,15× |
| D-64 Quad | 1.887 | 4,37 | 512 | 484 | 1.127 | 384 / 176 / 1.216 | 1,05–1,46× |
| GPU 2029 umereno (pretpostavka) | 1.512 | 2,33 | 96 | — | 600 | 352 / 168 / 832 | 1,0× |

Osetljivost D-48 Quad (64 GB po čipu): LPDDR5 6400 umesto 8533 → 288 / 128 / 960 (malo, jer odlučuje računanje);
takt 0,75 GHz → 787 W i 232 / 104 / 800.

**Nalaz 1: na 22 nm cilj od 1,5× nad GPU-om iz 2029 nije dostižan.** Paritet traži ~1.400–1.900 TF po
proizvodu, a to su četiri čipa i 0,9–1,1 kW: to nije PCIe kartica (granica ~600 W).

**Nalaz 2: kapacitet od 128 GB po čipu ne donosi agente u ovim scenarijima** (deljeni prefiks). 64 GB po čipu
daje isti broj agenata za upola manju memoriju, koja je 65–75% BOM-a (LPDDR5X ~15 USD/GB, dec 2026, +340% za godinu).

## 3. Cena i mere po dolaru (cene konkurenata provereno dec 2026)

| Uređaj | Cena (USD) | Agenata 8k / 64k / alati | Po 1000 USD: 8k / 64k / alati |
| --- | --- | --- | --- |
| K1-22 rev D Duo kartica (2× D-48, 128 GB) | ~5.200 (BOM ~2.650) | 136 / 56 / 448 | 26,1 / 10,7 / 86,0 |
| K1-22 rev D Quad uređaj (4× D-48, 256 GB, sa domaćinom) | ~12.600 (BOM ~6.750) | 288 / 136 / 960 | 22,9 / 10,8 / 76,2 |
| RTX PRO 6000 96 GB (samo kartica) | 16.000 | 240 / 104 / 576 | 15,0 / 6,5 / 36,0 |
| GPU 2029 umereno (cena pretpostavljena kao danas) | 16.000 | 352 / 168 / 832 | 22,0 / 10,5 / 52,0 |
| Mac Studio M5 Ultra 256 GB | 10.799 | 16 / 8 / 72 | 1,5 / 0,7 / 6,7 |
| DGX Spark 128 GB | 6.950 | 0 / 0 / 0 | — |

**Nalaz 3: po dolaru rev D drži prednost** — Quad 1,0–1,5× i Duo 1,0–1,7× nad GPU-om iz 2029 (ako mu cena ostane
16.000 USD), i 1,5–2,4× nad današnjim RTX PRO 6000. Po vatu gubi (22 nm protiv ~3 nm).
Ova prednost zavisi od cena memorije: ako GDDR7 i LPDDR5X pojeftine do 2029, pojeftinjuju i GPU i naš proizvod.

## 4. Predlog: jedan čip, dva proizvoda

- **Čip D-48:** 24 polja u mreži 6 × 4, po dva niza 64 × 64 (kao rev C), ~354 TF FP8 (~708 FP4) na 0,9 GHz,
  60 MB SRAM, LPDDR5X 1024 bita, ~384 mm², ~208 W, prinos ~74%, ~120 USD u kućištu.
  Isto polje, ista mreža i isti kompajler kao rev C: rad iz koraka 4, 6 i 8 se prenosi.
- **Duo kartica** (2 čipa, 128 GB, ~465 W): ulazni proizvod, za razvoj softvera i zajednicu.
- **Quad uređaj** (4 čipa, 256 GB, ~0,9 kW, sa domaćinom): glavni proizvod za lokalne agente,
  u klasi DGX Spark / Mac Studio, ali sa 10–20× više agenata.

Rev D zamenjuje K1-22 Duo na rev B (P-002) kao prvu generaciju. Rev C (16/12 nm) ostaje opcija za
drugu generaciju, ako se pokaže da je pristup čvoru i cena maski izvodljiva.

## 5. Rizici koji ostaju

- Snaga je iz pretpostavljene energije po operaciji (Q-014 važi i ovde); u nepovoljnom slučaju Duo prelazi 600 W.
- LPDDR5X PHY na 22 nm i 8533 MT/s nije potvrđen (Q-001); za Quad to malo menja, za Duo −17% na 8k.
- 1024 bita na dve ivice čipa od 19,6 mm: ~2,45 mm ivice po PHY-ju x64. Nije provereno da li staje (Q-020);
  izduženi čip (npr. 16 × 24 mm) daje više ivice.
- Četiri čipa: veza čip–čip i raspodela posla nisu modelovani za 4 čipa (simulator koristi isti faktor 0,9 kao za 2).
- Cena pločice na 22 nm nije proverena (3.500 USD, raspon 2.500–4.500).
