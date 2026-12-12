# Registar pretpostavki — CRYODYNE™ K1

Stanje: 12. decembar 2026. Svaka važna pretpostavka iz modela, njen status i koliko bi se rezultat promenio ako je
pogrešna. Sortirano po prioritetu provere: prvo ono što najviše menja rezultat, a najmanje je provereno.
Uticaj je uzet iz postojećih analiza osetljivosti (fajl naveden u koloni), ne iz novih procena.

**Status:**
- **Provereno** — potvrđeno spoljnim izvorom (cena, specifikacija, objavljen podatak), uz datum.
- **Izmereno u modelu** — izmereno u našem simulatoru, sintezi ili skripti; ispravno koliko i model.
- **Procena** — inženjerska procena sa rasponom, bez merenja.
- **Nepoznato** — nema podatka; rezultat zavisi od toga, a ne znamo ni smer.

Osnova za uticaj, ako nije rečeno drugačije: D-48 Duo, 200 / 88 / 384 agenata (8k / 64k / alati),
`step2/results/node14_levers.csv`, odnosno tokeni u sekundi iz `step2/results/k1_sensitivity.csv`.

## Prioritet 1 — menja priču o proizvodu

| # | Pretpostavka | Vrednost u modelu | Status | Ako je pogrešna | Kako proveriti |
| --- | --- | --- | --- | --- | --- |
| A1 | Aktivacije u MXFP4 bez gubitka kvaliteta (FP4 × FP4 dvostrukom brzinom) | da (`k1_fp4x2 = True`) | **Nepoznato** (zadatak 32, Q-013) | 200 / 88 / 384 → **152 / 72 / 320** (−24 / −18 / −17 %); isto pogađa i GPU, ali se površina za FP4 × 2 u K1 ne isplati | korak 1: Qwen3-Next, W4A4 (MXFP4) prema W4A8, perpleksnost i zadaci za agente; iznajmljen GPU |
| A2 | LPDDR5X PHY na punoj brzini (8533 MT/s) na izabranom čvoru | 8533 MT/s, 1024 bita | **Nepoznato** za 22 nm i za Samsung 14LPP (Q-001; javno nađeno za SF5A / SF4X, N12/N16) | 6400 MT/s → **−25 %** tokena/s; 3200 MT/s → **−62 %** (`k1_sensitivity.csv`) | upit dobavljačima IP-a i DSP-u (zadaci 7, 9, 79): brzina, silicijumska potvrda, cena |
| A3 | Cena GPU-a 2029 (konkurent) | 16.500 USD (osnova TCO) / 9.000 USD | **Procena** (današnja cena RTX PRO 6000 nije sidro za 2029) | pri 16.500 USD K1 je 0,99–1,41× jeftiniji po agentu; pri 9.000 USD K1 Duo **gubi** (0,68–0,90×) (zadatak 82, `agent_tco_sens.csv`) | pratiti cene i najave; u materijalima uvek prikazati oba slučaja |
| A4 | Iskorišćenje propusnosti DRAM-a | 0,8 | **Procena** | 0,6 → **−25 %**; 0,9 → +12 % tokena/s (`k1_sensitivity.csv`) | merenje na sistemu sa LPDDR5X (npr. razvojna ploča), zatim FPGA prototip sa pravim kontrolerom |

## Prioritet 2 — menja brojeve, ne i smer

| # | Pretpostavka | Vrednost u modelu | Status | Ako je pogrešna | Kako proveriti |
| --- | --- | --- | --- | --- | --- |
| B1 | Rekurentno stanje u FP16 čuva tačnost | FP16 | **Izmereno u modelu**, preliminarno (sintetički test, procesor; Q-002) | u FP32: D3 288 → **179** tokena/s (−38 %) | perpleksnost na Nemotron-H 8B i Qwen3-Next sa stanjem u FP16 (`step1/state_precision.py`) |
| B2 | Takt na 14 nm | 1,15 GHz pri 0,80 V | **Procena** | pri 0,90 GHz: 256 / 112 / 512 → 200 / 88 / 384 (−22 %) (`node14_levers.csv`) | izveštaj DSP-a sa PDK-om (Samsung 14LPP), sinteza polja |
| B3 | Energija po FP8 MAC-u na 14 nm | 0,45 pJ (raspon 0,40–0,60) | **Procena** | 0,60 pJ: agenti po vatu prema GPU-u 1,02× → **0,83×** (`node14_levers.csv`) | sinteza PE-a na PDK-u za 14 nm (sada samo ASAP7 × faktor gustine) |
| B4 | Cena LPDDR5X | 15 USD/GB | **Provereno** 8. dec 2026 (14,3–15,0 USD/GB), ali se brzo menja | memorija je ~75 % BOM-a kartice Duo (128 GB ≈ 1.920 od ~2.550 USD); ±30 % cene ≈ ±23 % BOM-a | ponude dobavljača; pratiti mesečno |
| B5 | Jednokratni trošak razvoja i serija | 9 M USD na 14 nm, 10.000 komada | **Procena** | na 10.000 komada to je ~900 USD po komadu, na 3.000 komada ~3.000 USD (kako model raspoređuje NRE, `revd_22nm.py`) | ponuda DSP-a (maske, IP, usluga) |
| B6 | Efikasnost atencije u prefill-u na nizu | 0,80 (raspon 0,56–0,90) | **Izmereno u modelu** (`step4`: 0,97 idealno, 0,56 bez preklapanja; Q-012) | utiče uglavnom na dug kontekst (64k) | potvrda po taktu u xcrysim-u sa bankama i mrežom (korak 6) |

## Prioritet 3 — manji uticaj ili već delimično provereno

| # | Pretpostavka | Vrednost u modelu | Status | Ako je pogrešna | Kako proveriti |
| --- | --- | --- | --- | --- | --- |
| C1 | Rekurentni prefill faktor na GPU-u | 10 (K1 izmeren: 10,07 + 966 / T) | K1 **izmereno u modelu**; GPU **procena** | menja vreme do prvog tokena u poređenju sa GPU-om | zadatak 83: Qwen3-Next prefill na RTX PRO 6000 (vLLM / FLA) |
| C2 | KV keš u FP8 bez gubitka kvaliteta | FP8 | **Procena**, uobičajeno u industriji (Q-007) | BF16 umesto FP8: P3 −30 %, P4 −40 % (dug kontekst) (`k1_sensitivity.csv`, obrnuto od +43 / +67 %) | perpleksnost sa FP8 KV na Qwen3-Next |
| C3 | Prefill više agenata se grupiše (MoE) | grupisano u roju | **Izmereno u modelu** (`step2/SRAM_BUFFERS.md`, PR #29) | jedan agent od 8k: MoE iskorišćenje 0,74 (22 nm D-48) do 0,44 (14 nm D-64) | raspoređivač agenata u softveru; merenje u `prefill_batch.py` |
| C4 | Gustina logike 7 → 22 nm i 7 → 14 nm | 6 (raspon 5–8) i 3 | **Procena** | površina i cena čipa; čip je mali deo cene kartice | PDK i sinteza kod DSP-a |
| C5 | Cena pločice i gustina grešaka na 14 nm | 6.000 USD, 0,10 / cm² | **Procena** | cena čipa (~mali deo BOM-a) i prinos | ponuda livnice preko DSP-a |
| C6 | Hibridni modeli (rekurentni + atencija) preovlađuju za agente 2029. | Qwen3-Next kao osnova | **Procena** (Q-011: podržana je i retka atencija) | hibrid pojeftinjuje agente 2–5× na svakom uređaju, pa relativna prednost K1 zavisi manje od toga nego što izgleda; STU daje malo relativno (zadatak 82) | pratiti izlazak modela; uključiti DeepSeek-tip retke atencije u merenja |

## Prioritet 4 — mali uticaj

| # | Pretpostavka | Vrednost u modelu | Status | Ako je pogrešna | Kako proveriti |
| --- | --- | --- | --- | --- | --- |
| D1 | Energija LPDDR5X po bitu | 6,0 pJ | **Procena** („nije provereno“ u `revd_22nm.py`) | 4,5 ili 4,0 pJ: agenti isti, menja se samo snaga (`node14_levers.csv`) | podaci dobavljača PHY-ja |
| D2 | Fiksni trošak po podsloju | 0,5 µs | **Procena** | 3 µs: −1 % (`k1_sensitivity.csv`) | xcrysim / FPGA |
| D3 | Cena struje i opterećenje u TCO | 0,15 USD/kWh, 24/7 | **Procena** (zavisi od kupca) | 0,10–0,25 USD/kWh i 25–50 % opterećenja menjaju TCO po agentu od −17 % do +18 % (D-48 Duo, 8k, `tco_sensitivity.csv`) | parametar po kupcu |

## Šta iz ovoga sledi

1. **Četiri provere iz prioriteta 1 odlučuju o proizvodu**, i nijedna ne zahteva silicijum:
   - **A1:** merenje tačnosti na iznajmljenom GPU-u;
   - **A2:** odgovor dobavljača IP-a;
   - **A3:** cena GPU-a, koja se prati i u materijalima uvek prikazuje u oba slučaja;
   - **A4:** merenje propusnosti na postojećem LPDDR5X sistemu.
2. Brojevi prioriteta 2 traže PDK i izveštaj DSP-a. Isti upit pokriva B2, B3, B5, C4 i C5.
3. U materijalima za investitore uz svaki broj agenata navoditi od kojih pretpostavki zavisi. Najmanje: A1 i A2.

## Pesimistički zbirni scenario (13. dec 2026)

`step2/PESIMISTICKI.md`: kad su sve pretpostavke prioriteta 1 i 2 istovremeno nepovoljne, K1 ne opstaje (D-48 Duo
96 / 40 / 152 agenata, 2,9–4,5× skuplji agent od GPU-a; Quad 1,4–2,2×). Najveći deo pada dolazi od propusnosti:
A2 + A4 zajedno, bez ičeg drugog, obaraju D-48 Duo sa 256 / 112 / 512 na 120 / 80 / 224. **A2 i A4 su zato prve
provere.** U umereno nepovoljnom slučaju opstaje samo Quad i samo prema GPU-u od 16.500 USD.

## Rezerva u projektu po statusu (P-010)

Status iz ovog registra određuje i rezervu površine i snage po bloku (`step2/margin.py`): provereno 3 %, izmereno u
modelu 10 %, procena 20 %, nepoznato 30 %. Kad se pretpostavka proveri, rezerva bloka se smanjuje.

## Kako održavati registar

- Nova pretpostavka u modelu → novi red ovde, sa statusom i fajlom iz koga dolazi uticaj.
- Kad se pretpostavka proveri: status, datum i izvor; ako se vrednost promenila, i odluka u `DECISIONS.md`.
- Pri svakoj novoj analizi osetljivosti ažurirati kolonu „Ako je pogrešna“.
