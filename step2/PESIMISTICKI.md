# Pesimistički zbirni scenario (13. dec 2026)

Skripta `step2/pessimistic.py`, rezultat `step2/results/pessimistic.csv`. Ista simulacija roja i iste formule kao
`node14_levers.py`, 14 nm, D-48 Duo / D-64 Duo / D-64 Quad. Pretpostavke prioriteta 1 i 2 iz `PRETPOSTAVKE.md` se
pomeraju na nepovoljnu stranu raspona, prvo jedna po jedna, zatim zajedno. Svi brojevi su iz modela, ne iz silicijuma.

TCO po agentu je ovde samo za karticu (cena + struja 3 godine, 0,15 USD/kWh, PUE 1,4), isto za K1 i GPU. Odnos > 1
znači da je K1 jeftiniji po agentu. Domaćin nije uračunat, pa se brojevi ne porede direktno sa `agent_tco.py`.

## Rezultat (agenti 8k / 64k / alati; GPU 2029 u osnovi 320 / 192 / 800)

| Scenario | D-48 Duo | TCO prema GPU 9k / 16,5k | D-64 Quad | TCO prema GPU 9k / 16,5k |
| --- | --- | --- | --- | --- |
| osnova (14 nm, 1,15 GHz) | 256 / 112 / 512 | 0,74 / 1,19 | 544 / 352 / 1344 | 0,97 / 1,56 |
| A1 strogo: K1 bez FP4 × 2, GPU zadržava | 208 / 96 / 416 | 0,62 / 1,00 | 544 / 312 / 1152 | 0,90 / 1,45 |
| A2: PHY 6400 MT/s | 200 / 104 / 416 | 0,63 / 1,01 | 416 / 352 / 1024 | 0,82 / 1,32 |
| A4: iskorišćenje DRAM-a 0,6 | 200 / 104 / 416 | 0,62 / 1,00 | 416 / 352 / 1024 | 0,81 / 1,30 |
| B1: stanje FP32 (oba uređaja) | 248 / 112 / 448 | 0,81 / 1,31 | 480 / 352 / 1088 | 1,00 / 1,61 |
| B2 + B3: 0,90 GHz, 0,60 pJ | 200 / 88 / 384 | 0,59 / 0,95 | 544 / 272 / 1088 | 0,86 / 1,38 |
| B4 + B5: memorija +30 %, serija 3.000 | 256 / 112 / 512 | 0,54 / 0,87 | 544 / 352 / 1344 | 0,76 / 1,22 |
| B6: atencija 0,56 | 232 / 88 / 512 | 0,66 / 1,07 | 544 / 296 / 1280 | 0,90 / 1,45 |
| **samo propusnost: A2 + A4** | **120 / 80 / 224** | **0,39 / 0,64** | 312 / 304 / 768 | 0,64 / 1,03 |
| zbirno bez A2 i A4 | 136 / 56 / 320 | 0,35 / 0,57 | 416 / 208 / 896 | 0,61 / 0,98 |
| zbirno bez B4 i B5 (samo tehnika) | 96 / 40 / 152 | 0,31 / 0,49 | 272 / 208 / 544 | 0,59 / 0,94 |
| **ZBIRNO strogo (sve nepovoljno)** | **96 / 40 / 152** | **0,22 / 0,35** | **272 / 208 / 544** | **0,45 / 0,73** |
| ZBIRNO pošteno (FP4 pada i GPU-u) | 96 / 40 / 152 | 0,23 / 0,36 | 272 / 208 / 544 | 0,46 / 0,75 |
| zbirno bez A1 (FP4 × 2 prođe) | 96 / 40 / 152 | 0,22 / 0,35 | 272 / 232 / 544 | 0,46 / 0,74 |
| **UMERENO nepovoljno** | 200 / 80 / 384 | 0,50 / 0,80 | 416 / 288 / 1088 | 0,69 / **1,10** |

UMERENO = MXFP4 ne prođe (GPU zadržava FP4), 7500 MT/s, iskorišćenje DRAM-a 0,7, 0,60 pJ po MAC-u, atencija 0,66,
memorija +15 %, stanje FP16 prolazi, serija 10.000. (D-64 Duo za sve redove je u CSV-u.)

## Šta iz ovoga sledi

1. **Kad sve ode na lošu stranu, K1 ne opstaje ni u jednom obliku.** D-48 Duo ima trećinu agenata GPU-a, a 2,9–4,5×
   skuplji agent. Čak i Quad je 1,4–2,2× skuplji po agentu.
2. **Najopasnija je propusnost memorije (A2 + A4).** Sama, bez ičeg drugog, obara D-48 Duo sa 256 / 112 / 512 na
   120 / 80 / 224, jer je dekodiranje ograničeno memorijom. Kad je propusnost loša, FP4 × 2 više ne igra ulogu
   (zbirno sa i bez A1 daje iste brojeve). Zato je provera PHY-ja i stvarne propusnosti kontrolera (A2, A4) prva.
3. **Cena i serija (B4 + B5) same pomeraju Duo ispod GPU-a od 16.500 USD** (1,19 → 0,87). Serija od 3.000 komada
   podiže jednokratni trošak po komadu sa ~900 na ~3.000 USD; to je poslovna, ne tehnička pretpostavka.
4. **U umereno nepovoljnom slučaju opstaje samo Quad i samo prema skupom GPU-u** (1,10 pri 16.500 USD; 0,69 pri
   9.000 USD). Duo gubi u oba slučaja. Ovo podržava Q-021 (Quad kao glavni proizvod druge generacije).
5. **Prema GPU-u od 9.000 USD K1 gubi već u osnovi** (0,74–0,97), što se slaže sa zadatkom 82.

## Za materijale i plan

- Uz svaki broj agenata navoditi da važi pri potvrđenom PHY-ju na 8533 MT/s i iskorišćenju DRAM-a od ~0,8.
- Prvi korak pre pre-seed materijala: upit za PHY (A2) i merenje iskorišćenja LPDDR5X (A4).
- Glavni proizvod u pričama za data centar: Quad; Duo prikazivati kao karticu za razvoj softvera, ne kao proizvod
  koji pobeđuje GPU po ceni agenta.
