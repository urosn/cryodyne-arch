# Q-030 — JEPA modeli sveta kao referentno opterećenje (16. dec 2026)

Pitanje: da li K1-22rD-48 i Xcry 0.4.0 efikasno izvršavaju JEPA modele sveta (JEPA-WM), konkretno
planiranje V-JEPA 2-AC, i šta od šest zahteva za ISA (razgovor 16. dec) već postoji.

Pokretanje:

```
python3 step2/jepa_wm.py                          # rezultat step2/results/jepa_wm.csv
python3 -m pytest -q isa/tests/test_jepa_wm.py    # stavke 1, 3 i 4 u xcrysim-u
```

Pretpostavke su u `step0/workloads.yaml` (odeljci `world_models`, `wm_scenarios`, `wm_reference_gpu`).
Oznake: **provereno** (izvor ili pokretanje), **izračunato** (skripta), **procena**.

## 1. Opterećenje

**Provereno** (arXiv 2506.09985, V-JEPA 2): koder ViT-g ima 1B parametara, širinu 1408, 40 slojeva,
22 glave i MLP 6144, sa ugradnjom delova 2 × 16 × 16 (Tabela 12). Prediktor V-JEPA 2-AC ima ~300M
parametara, 24 sloja, 16 glava, širinu 1024, GELU i blokovski kauzalnu atenciju (odeljak 3.1). Planiranje
koristi CEM sa 800 uzoraka, 10 iteracija i horizontom 1 i traje ~16 s po akciji na RTX 4090 (Tabela 3);
uzima se 10 najboljih uzoraka (Dodatak B.2). Energija je L1 rastojanje do reprezentacije cilja.

Glava je 64 i u koderu (1408 / 22) i u prediktoru (1024 / 16): tačno visina niza 64 × 64.

| Scenario | Šta je | Izvor |
| --- | --- | --- |
| W1 | V-JEPA 2-AC kako je objavljen: N 800, I 10, H 1, 1 kadar konteksta | provereno |
| W2 | isto, 4 kadra konteksta (blokovski kauzalno) | procena: kontekst pri planiranju rad ne navodi |
| W3 | smanjen budžet za upravljanje u petlji: N 64, I 5 | procena |
| W4 | mali laboratorijski model sveta (ViT-s 22M, 66 tokena, H 5) | procena |

## 2. Rezultat (izračunato, `jepa_wm.py`)

Vreme po akciji; „D-48“ je jedan čip, uz preklapanje niza, VPU-a, jezgara i DRAM-a; raspon je od
efikasnosti 0,90 sa preklapanjem do 0,56 bez preklapanja. RTX 4090 je izmeren samo za W1, a ostalo je
preračunato sa istim iskorišćenjem (0,50). „GPU 2029“ je pretpostavka repozitorijuma (1.512 TF FP8,
`revd_22nm.py`) sa istim iskorišćenjem.

| Sc. | Prec. | PFLOP | D-48 (s) | Raspon (s) | Duo (s) | Udeo VPU | RTX 4090 (s) | GPU 2029 (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| W1 | FP8 | 1,33 | 4,69 | 4,17–7,34 | 2,61 | 10 % | 16,0 (izmereno) | 1,75 |
| W1 | BF16 | 1,33 | 14,07 | 12,51–20,86 | 7,82 | 4 % | 16,0 (izmereno) | 1,75 |
| W2 | FP8 | 5,79 | 20,46 | 18,19–31,84 | 11,37 | 9 % | 69,8 | 7,63 |
| W3 | FP8 | 0,054 | 0,19 | 0,17–0,30 | 0,11 | 10 % | 0,65 | 0,07 |
| W4 | FP8 | 0,056 | 0,24 | 0,22–0,40 | 0,14 | 16 % | 0,67 | 0,07 |

**Nalaz 1: planiranje JEPA modelom sveta je ograničeno računanjem, ne memorijom.** Prediktor se izvršava
nad N × 258 tokena odjednom, pa se težine ponovo koriste stotinama puta. Ni u W1 težine (302 MB u FP8)
ne staju u SRAM (60 MB), ali ponovno čitanje po grupi od 19 uzoraka košta 130 GB po akciji, odnosno
~0,12 s od 4,7 s. Veličina SRAM-a ovde skoro ništa ne menja. U razgovoru sam rekao da je važno da
prediktor stane u SRAM. To važi samo za rad sa malim N i za kasnjenje jednog koraka (W4, stavka 5).

**Nalaz 2: K1 nije brži od GPU-a iz 2029 na ovom opterećenju.** Duo u FP8 je ~1,5× sporiji od
pretpostavljenog GPU-a iz 2029 (2,6 prema 1,75 s za W1). To se slaže sa nalazom 1 iz `K1_REVD_22.md`:
gde odlučuje računanje, 22 nm gubi. Prema RTX 4090 (2022) D-48 je 3,4× brži u FP8, a u BF16 približno
isti. Prednost K1 na modelima sveta zato nije brzina, nego deterministično i dokazivo vreme planiranja
(fiksni N, I, H daju fiksan broj operacija) i cena po jedinici.

**Nalaz 3: sve zavisi od toga da li prediktor radi u FP8.** BF16 je 3× sporiji (D-010: tri FP8 prolaza).
Tačnost V-JEPA 2-AC u FP8 nije merena, i to je prvo što treba izmeriti na GPU-u (korak 1).

**Nalaz 4: W3 pokazuje upravljanje u petlji.** Sa N 64 i I 5 Duo planira za ~0,11 s (~9 Hz) u FP8.
Brže od toga traži manji prediktor ili manje tokena po kadru (W4).

## 3. Šest stavki za Xcry

| # | Zahtev | Xcry 0.4.0 | Kako je provereno | Vrsta (Q-028) |
| --- | --- | --- | --- | --- |
| 1 | dvosmerna atencija, mnogo tokena | **ima**: `mask = 0` uz online softmax, `RSCALE`, `NORM`; glava 64 = niz | xcrysim: 64 upita × 256 ključeva (jedan kadar), greška 2,1 % (P u FP8), razlika od „samo prvog bloka“ > 30 % | 1 |
| 2 | ugradnja delova 2 × 16 × 16 | **ima** preko DMA-a i GEMM-a: K = 1536 (12 × 128), širine 1408 i 1024 su deljive sa 64 | izračunato: 512 `DMA.2D` po kadru (16 redova × 48 B), ~10 hiljada taktova, ~11 µs; koder po akciji ~0,52 TFLOP, ~2 ms | 1 |
| 3 | generator slučajnih brojeva | **nema** instrukciju; dovoljan je softver | xcrysim: brojački heš `lowbias32` na jezgru (samo `mul`, `xor`, `srli`), bit-tačan prema NumPy-ju, 13 taktova po broju; isto seme daje iste brojeve | 1 |
| 4 | top-k i redukcije za CEM | **ima**: `VTOPK` (lista 16), `VREDSUM` sa fiksnim redosledom | xcrysim: 10 najboljih od 800 tačno prema `np.argsort`, 159 taktova | 1 |
| 5 | rad sa malim kašnjenjem | **ima** | izračunato: jedan korak prediktora od 300M za jedan uzorak ~0,6 ms (FP8; DRAM 0,28 ms, računanje 0,57 ms) | 1 |
| 6 | unazadni prolaz | **delimično**: transponovane težine postoje (`layout` T, task 76, LDW ~2× duže); izvod GELU-a nema | procena: gradijent po akciji u softveru, ~2–3× cena prolaza unapred | 1 (sporo) |

Detalji koji nisu očigledni iz tabele:

- **Stavka 3:** `mulhu` ne postoji u podskupu RV32 simulatora, pa Philox (koji traži gornjih 32 bita
  proizvoda) ne prolazi. Heš `lowbias32` traži samo donja 32 bita i zato radi. Gausovi brojevi:
  VPU nema `log` ni `cos` (Box–Muller), pa je procena Irwin–Hall sa 4 uniformna broja (CEM trpi
  aproksimaciju). Za W1 to je 56 hiljada brojeva po akciji, ~0,1 ms na 24 jezgra. Sopstvena instrukcija
  (`Xcry_Zrng`) nije potrebna.
- **Stavka 4 i energija L1:** nema `VABS`, pa |x| ide kao `VMUL.F` (−1) i `VMAX`: 4 operacije po elementu
  umesto 3. Energija nad 256 × 1408 za 800 uzoraka i 10 iteracija je ~8 ms; nebitno.
- **VPU ukupno:** LayerNorm i rezidualna sabiranja daju 9–16 % vremena (FP8). Bez preklapanja sa nizom
  to je direktan gubitak. To je drugi razlog (posle step4) za VPU od 128 operacija po taktu po nizu.
- **Blokovska kauzalna maska (W2):** bez `Xcry_Zmask` (P-014) svaki kadar od 258 tokena poravnava se
  na 320. Izračunato: 4 % sporije u W2, a u W1 razlike nema. Zmask nije presudan za modele sveta.
- **Glava 32 (W4):** Q K^T i P V koriste pola niza; atencija je 24 % posla u W4, pa je W4 ~24 % sporiji nego sa glavom 64.

## 4. Granice ove procene

- Test atencije je jedan niz i serijski raspored (čekanje na semafor posle svakog `MX.ST`): meri
  ispravnost, ne brzinu. Efikasnost niza je preuzeta iz step4 (0,80; raspon 0,56–0,90).
- Uzeto je da prediktor pri planiranju vidi jedan kadar (W1); rad to ne navodi. Sa 4 kadra posao raste
  4,4× (W2).
- KV keš po uzorku u W4 (H 5) pretpostavljen je kao da staje; nije modelovan.
- Iskorišćenje RTX 4090 (0,50) izvedeno je iz jednog broja (16 s), koji uključuje i sve van prediktora.
- GPU 2029 je pretpostavka repozitorijuma, a ne proizvod.

## 5. Šta sledi

1. Korak 1: tačnost V-JEPA 2-AC u FP8 (prediktor), na GPU-u (nalaz 3).
2. Ceo sloj prediktora (24 polja, ping-pong) u xcrysim-u, preko `xcc/gemm.py`, za stvarnu efikasnost.
3. Ako modeli sveta uđu u poslovnu priču: tražiti oblast gde odlučuje vreme odluke i dokaz o njemu
   (roboti, dronovi, sertifikovani sistemi), a ne sirova brzina (nalaz 2).
