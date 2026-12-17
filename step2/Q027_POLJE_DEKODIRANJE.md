# Q-027 — Korak dekodiranja nad poljem fiksne veličine i Xcry_Zkvrot

Datum: 13. dec 2026. Odgovara na sve tri tačke pitanja Q-027 i ispravlja procenu cene RoPE-a iz `P012_KV_SAZIMANJE.md`.
Program: `isa/examples/field_decode.py`; testovi: `isa/tests/test_field_decode.py`; brojke:
`results/q027_polje_gemma.json` (važeće), `results/q027_polje.json` (prvo merenje, PR #37); ceo token: `q027_token.py`;
površina: `isa/rtl/xcry_kvrot.v`, `isa/rtl/synth_kvrot.py`, `isa/rtl/results/area_kvrot.csv`.

## Ukratko

- **Pozicije se menjaju pojedinačno** (tačka 1, iz rada): ključevi polja čuvaju se bez RoPE-a i ponovo se rotiraju kad
  god se okvir pomeri (upijanje, spajanje, nov krug). Važi varijanta V2, ne V1.
- **Gemma 4 E2B rotira samo četvrtinu glave** (p-RoPE 0,25, D = 512). Zato je RoPE na VPU-u kod nje jeftin: globalni
  sloj je 1,25 puta sporiji, a ceo token **3–6 %** (48 i 264 agenta). Sa običnim RoPE-om (D = 128, rotira se sve)
  globalni sloj je **3,1 puta** sporiji.
- **Xcry_Zkvrot je mali**: 16 parova po taktu u BF16, sa tabelom u postojećem SRAM-u, ~1 mm² za ceo čip (0,2 %).
  Kod Gemma 4 E2B vraća ~2–5 % tokena, kod modela sa punim RoPE-om ~3 puta za globalne slojeve.
- Preporuka: specifikovati Zkvrot kao proširenje i ugraditi varijantu A' u čip na 14 nm kao jeftino osiguranje;
  ne dodavati novi SRAM za tabelu. Konačno pri zamrzavanju RTL-a (P-012).

## 1. Pozicije stavaka (iz rada, arXiv 2612.17084)

**Provereno (rad, verzija od 13. dec):** ključevi se čuvaju pre RoPE-a; pozicija stavke u okviru zavisi od njene
normalizovane starosti, a jedan prolaz razmiče mlade stavke; ključevi se ponovo rotiraju kad god se okvir pomeri
(upijanje, spajanje ili nov krug), a ključevi prozora pomeraju se složenom rotacijom R(x_okvir − x_sačuvano).
SGF služi 3 globalna sloja; Gemma 4 E2B ima jednu KV glavu po sloju. Broj stavaka polja rad ne daje. Kod nije objavljen.

**Provereno (config.json `google/gemma-4-E2B-it`):** 35 slojeva, 28 lokalnih (prozor 512, head_dim 256) i 7 globalnih
(global_head_dim 512, p-RoPE `partial_rotary_factor` 0,25, theta 10⁶); 1 KV glava, 8 upitnih glava; 20 slojeva deli
KV sa ranijim slojem (15 ima svoj: 12 lokalnih + 3 globalna). 6.144 B po tokenu za globalne slojeve iz rada se slaže
sa 3 sloja × (K + V) × 512 × 2 B.

**Pretpostavka u merenju:** polje od 1024 stavke (rad ne daje broj), rotira se prvih 128 dimenzija u rasporedu
„rotate-half“ (tačan raspored p-RoPE-a ne menja cenu).

## 2. Merenje u xcrysim-u

Tok koraka i varijante (V0 … V3, V2Z) opisani su u zaglavlju `field_decode.py`. Raspored je u odnosu na PR #37
poboljšan, da RoPE na VPU-u ne bi bio nepošteno spor: tri bafera po komadu (DMA ide dva komada unapred), cos / sin pre
V u redu DMA-a, a RoPE petlja u 8 delova sa nalozima nizova između (red naloga ima 8 mesta; inače jezgro stoji dok se
red ne isprazni). V0, V1 i V2Z se time ne menjaju; V2 za D = 128 pada sa 26,6 na 19,3 hiljade taktova.

**Izmereno, model zagušenja (`noc_model: mesh`), taktova po koraku jednog agenta po polju, FP8 polje:**

| sloj | var. | 48 agenata | 264 agenta | prema V1 (264) |
| --- | --- | --- | --- | --- |
| globalni Gemma 4 E2B (1024 × 512, rotira se 128) | V0 | 21.653 | — | — |
| | V1 | 22.497 | 21.808 | 1,00 |
| | V2Z | 23.184 | 22.779 | 1,04 |
| | V2 | 27.800 | 27.282 | 1,25 |
| | V3 | 48.646 | — | 2,16 (48) |
| lokalni Gemma 4 E2B (prozor 512 × 256) | V0 | 5.854 | 5.412 | — |
| obični RoPE (1024 × 128, rotira se sve) | V1 | 6.171 | 5.861 (PR #37) | 1,00 |
| | V2Z | 7.069 | 6.979 (PR #37) | 1,19 |
| | V2 | 19.372 | — | 3,14 (48) |
| | V3 | 25.102 | — | 4,07 (48) |

BF16 polje, Gemma 4 E2B, 48 agenata: V1 44.228, V2Z 45.190 (1,02), V2 47.763 (1,08). Sa BF16 se čitanje udvostručuje,
pa RoPE na VPU-u još manje smeta. Sve varijante se slažu sa NumPy referencom (greška ≤ 4,5·10⁻³).

**Zašto je razlika toliko velika:** po stavci se čitaju K i V cele glave, a rotira se samo 128 dimenzija. Kod D = 128
to je 256 B čitanja (~5 taktova) prema ~20 taktova VPU-a; kod Gemma 4 E2B 1024 B (~20 taktova) prema istih ~20
taktova, koje se preklapaju sa čitanjem. Ostatak cene V2 su sakupljanja cos / sin kroz isti DMA.

## 3. Ceo token (procena, `q027_token.py`)

Model: 7 čitanja polja i 28 čitanja prozora po tokenu (slojevi koji dele KV ga ipak čitaju), spajanje samo u 3 sloja sa
svojim KV, težine 2,3 G efektivnih parametara u FP8 jednom po koraku, 48 nizova pri iskorišćenju 0,8, bez
preklapanja atencije i težina. Za 264 agenta cena spajanja uzeta je iz merenja za 48.

| agenata | var. | težine ms | lokalni ms | globalni ms | korak ms | udeo globalnih | tok/s po agentu | prema V1 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 48 | V1 | 2,11 | 0,36 | 0,34 | 2,81 | 12 % | 356 | 1,000 |
| 48 | V2Z | 2,11 | 0,36 | 0,35 | 2,82 | 13 % | 354 | 1,004 |
| 48 | V2 | 2,11 | 0,36 | 0,42 | 2,89 | 15 % | 345 | 1,029 |
| 264 | V1 | 4,29 | 1,85 | 1,82 | 7,97 | 23 % | 126 | 1,000 |
| 264 | V2Z | 4,29 | 1,85 | 1,91 | 8,05 | 24 % | 124 | 1,010 |
| 264 | V2 | 4,29 | 1,85 | 2,29 | 8,43 | 27 % | 119 | 1,059 |

**Procena za model sa običnim RoPE-om:** ako bi globalni slojevi sa poljem činili istih ~23 % koraka, a RoPE na VPU-u
ih usporio 3,1 puta, ceo token bi bio ~1,5 puta sporiji; sa Zkvrot-om ~1,04 puta.

## 4. Površina Xcry_Zkvrot (Yosys + ASAP7, preračunato na 22 nm)

Jedna traka (`xcry_kvrot.v`) rotira jedan par u taktu: 4 množenja + 2 sabiranja, sa pomoćnim jedinicama iz `fp32.v`.
**Izmereno sintezom:** traka u BF16 301 µm² (ASAP7), u FP32 1.251 µm². Preračun na 22 nm kao u `synth_area.py`
(gustina × 6, iskorišćenje 70 %), D-48 ima 24 polja i ~457 mm² (`revd_22nm.py`):

| izvedba (BF16, 16 parova po taktu) | mm² po polju | mm² za čip | udeo čipa |
| --- | --- | --- | --- |
| A: trake + cela tabela cos / sin (268 KB) u novom SRAM-u | 0,460 | 11,0 | 2,4 % |
| **A': trake, tabela u postojećih 2,5 MB SRAM-a polja (zauzima ~11 %)** | **0,041** | **0,99** | **0,22 %** |
| B: dvostepena tabela (16,5 KB) + drugi skup traka | 0,108 | 2,6 | 0,57 % |

16 parova po taktu pokriva najgori slučaj (FP8, rotira se cela glava, 50 B/takt po polju); za Gemma 4 E2B dovoljna su
4 para (A' 0,25 mm²). FP32 trake su ~4 puta veće (A' 4,1 mm²). U procenu nisu uračunati pretvarači FP8 → BF16 i
upravljanje u DMA-u (mali), ni port SRAM-a za tabelu (16 parova × 4 B = 64 B po taktu, jedan od 4 porta). Traka nije
funkcionalno simulirana; ovo je red veličine, kao i ostale ASAP7 procene u repozitorijumu.

## 5. Šta to znači za odluku

- Zkvrot ne menja ništa za modele sa stalnim pozicijama (običan KV keš, hibridi sa SSM-om): oni rotiraju jednom.
- Za polja fiksne veličine kao SGF dobitak zavisi od toga koliki deo glave se rotira: Gemma 4 E2B 2–5 % tokena, model
  sa punim RoPE-om ~1,5 puta. Za ~1 mm² (0,2 % čipa) to je jeftino osiguranje, ako se ove metode prime.
- Tabelu ne treba plaćati novim SRAM-om (A, 11 mm²); ili postojeći SRAM (A'), ili dvostepena tabela (B) ako se SRAM
  pokaže tesnim.
- Kao proširenje (P-009), Zkvrot može ući u čip na 14 nm, a izostati iz jeftinije varijante; drajver bira VPU putanju
  kad bita nema.

## Šta ostaje otvoreno

- Broj stavaka polja i tačan raspored p-RoPE-a kod SGF-a (kod nije objavljen); proveriti kad izađe, ili na otvorenoj
  srodnoj metodi.
- ~~Funkcionalna specifikacija Zkvrot-a, model u xcrysim-u~~ — urađeno 17. dec 2026 u Xcry 0.4.4 (`DMA.ROPE`, varijanta
  V2R u `isa/examples/field_decode.py`, `isa/CHANGES_v0.4.4.md`). RTL u `xcry_dma.v` i broj traka (16 ili 32) ostaju otvoreni.
  Drugi prolaz kroz SRAM uklanja `DMA.ROPE2` (Xcry 0.4.5, varijanta V2D, `isa/CHANGES_v0.4.5.md`); otvorena je i širina DMA
  porta za upis (64 ili 128 B po taktu).
- Preklapanje atencije i težina i preklapanje uzastopnih agenata (ovde zbir i redom, pesimistično).
