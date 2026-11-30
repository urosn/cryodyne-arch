# K1-16 rev C: predlog arhitekture druge generacije (30. nov 2026)

Status: **predlog (P-004), nije zamrznuto.** Brojke su iz modela prvog reda i simulacije roja
agenata (`swarm_sim.py`, `revc_sensitivity.py`), uz izmerene efikasnosti iz `step4/`. Ništa
od ovoga nije izmereno na silicijumu.

## 1. Zašto nova revizija: ispravka u poređenju sa GPU-om

U modelu je RTX PRO 6000 imao 500 TFLOPS FP8. Zvanična specifikacija (NVIDIA RTX Blackwell
PRO GPU Architecture v1.1, Tabela 4) daje **1007,6 TFLOPS FP8 gusto, isto i sa FP32
akumulacijom, i 2015 TFLOPS FP4**. Greška je išla u korist K1. Sa ispravkom i istim softverskim
merama na obe strane (FP8 KV, deljenje prefiksa, MTP, spajanje obrade ulaza):

| Krug < 10 s (broj agenata) | K1-16 Duo (plan P-002) | RTX PRO 6000 | Odnos |
| --- | --- | --- | --- |
| 8k | 192 | 240 | **0,80×** |
| 64k, deljeni prefiks | 72 | 104 | **0,69×** |

**Dosadašnji plan druge generacije gubi od RTX PRO 6000.** Za agente je usko grlo računanje
pri obradi ulaza (izlazi alata), a K1-16 Duo ima 640 TFLOPS FP8 prema 1008.

## 2. Šta je izmereno pre predloga

- **Atencija na polju** (`step4/README.md`): 0,97 u idealnom toku podataka, ali samo uz
  preklapanje faza, dvostruki bafer stacionarnih vrednosti i brzu eksponencijalnu funkciju; bez
  toga 0,36–0,56. U simulaciji se koristi 0,80. GPU: 0,60 (FlashAttention-3 FP8 na H100).
- **MoE množenje u obradi ulaza:** 0,62 za jednog agenta, ~1,0 kada se spoje dva i više.
- **Prostor dizajna:** 320, 480 i 640 TFLOPS po čipu, sa FP4 × FP4 dvostrukom brzinom i bez nje:

| Krug < 10 s | K1-16 (320) | rev C 480 | rev C 640 | RTX PRO 6000 |
| --- | --- | --- | --- | --- |
| 8k, K1 FP4×2, GPU FP4×2 | 192 | 280 | **320** | 240 |
| 64k, K1 FP4×2, GPU FP4×2 | 72 | 112 | **160** | 104 |
| alati 512, K1 FP4×2, GPU FP4×2 | 608 | 672 | 672 | 576 |

Tek **640 TFLOPS po čipu** daje prednost koja preživljava i kada GPU koristi FP4.

## 3. Predlog: K1-16 rev C (po čipu; kartica Duo = dva čipa)

| Blok | Rev C | K1-16 (P-002) | Zašto |
| --- | --- | --- | --- |
| Polja (tiles) | **32, mreža 8 × 4** | 16 | više računanja; ista mreža na čipu (XY), duža po jednoj osi |
| Matrična jedinica | **2 sistolička niza 64 × 64 po polju**, ~1,22 GHz | 64 × 64 | 640 TFLOPS FP8 po čipu |
| FP4 × FP4 | **dvostruka brzina (1280 TFLOPS)** | ne | GEMM u obradi ulaza sa NVFP4/MXFP4 aktivacijama; Blackwell to ima |
| Vektorska jedinica (VU) | **≥ 128 op/takt po nizu + jedinica za exp2** | 40 TFLOPS ukupno | izmereno: ispod 128 op/takt atencija pada na 0,79, sa sporim exp na 0,36 |
| Raspoređivanje | **preklapanje faza (ping-pong) i senka registara** su obavezni | — | bez toga atencija 0,56 |
| SRAM | ~80 MB (≈ 2,5 MB po polju) | 64 MB | blok upita, dvostruki K/V bafer, FP32 akumulator izlaza |
| Memorija | LPDDR5X 1024 bita, 128 GB po čipu, ~1,1 TB/s | isto | propusnost odlučuje kod kratkih izlaza alata |
| Upravljač sesija (session engine) | skroman, kao u P-003 | — | stranice KV-a, brojač referenci, DMA sa formatima, sakupljanje stranica |
| State Fabric | **izbačen** kao skladište stanja | da | stanje agenta ~36 MB, ne staje (Q-003) |
| Mreža na čipu | 2D mreža, veze 512 bita, multicast K/V | 4 × 4 | jedan dovedeni K/V blok koristi više polja |

**Površina i cena (gruba procena):** +320 TFLOPS ≈ +77 mm², FP4 × 2 ≈ +23 mm², SRAM i
mreža ≈ +13 mm², ukupno **~+110 mm² (360 → ~470 mm² na 16 nm)**. Po TCO modelu čip košta
~94 USD umesto ~62 (prinos 70% → 62,5%), pa je kartica Duo skuplja za ~1% (~9.900 USD; memorija
256 GB i dalje čini većinu cene). Potrošnja nije modelovana i biće veća; to je otvoreno pitanje.

## 4. Rezultat rev C (osnova v3: iste softverske mere za sve, FP4 × 2 i za GPU)

`results/revc_main.csv` (ćelija = prvi token < 1 s / krug < 10 s):

| Scenario | K1-22 Duo | K1-16 Duo | rev C 480 Duo | **rev C 640 Duo** | RTX PRO 6000 | Mac M5 Ultra 256 |
| --- | --- | --- | --- | --- | --- | --- |
| 8k, +2048 po krugu | 88/40 | 232/192 | 352/280 | **512/320** | 352/240 | 16/16 |
| 64k, deljeni prefiks | 24/16 | 88/72 | 136/112 | **184/160** | 128/104 | 0/8 |
| alati 512 | 448/152 | 1024/608 | 1024/672 | **1024/672** | 1024/576 | 128/72 |

Odnos rev C 640 Duo prema RTX PRO 6000 (krug < 10 s): **1,33× na 8k, 1,54× na 64k sa deljenim
prefiksom, 2,0× na 64k kada svaki agent ima svoj kontekst** (tu ponovo odlučuje kapacitet
memorije). Po dolaru (K1 ~9.900 USD, RTX ~8.500 USD, cena RTX-a nije proverena): ~1,14×, ~1,32× i
~1,7×.

## 5. Osetljivost: šta još nije izmereno i koliko može da promeni rezultat

`results/revc_sensitivity.csv`. Promena odnosa rev C 640 Duo / RTX PRO 6000, jedna stvar po
jedna (mreža broja agenata je u koracima od 8, pa su promene ispod ~5% u granicama šuma):

| Nepoznanica | 8k | 64k | Ko meri i gde |
| --- | --- | --- | --- |
| Brzina LPDDR5X PHY-ja (6400 umesto 8533 MT/s) | **−27%** | −10% | ponuda dobavljača IP-a (Q-001, Q-008) |
| Atencija K1 0,56 (dizajn bez preklapanja i bafera) | −5% | **−25%** | korak 6 (po taktu), pa RTL |
| Atencija K1 0,90 | 0% | +5% | korak 6 |
| Atencija GPU 0,50 / 0,75 | +3% / −6% | +18% / −13% | korak 1 na RTX PRO 6000 ili 5090 |
| Takt RTX-a −15% (toplota, 600 W) | +15% | +18% | korak 1 |
| Takt K1 −15% | −5% | −15% | korak 3 (PDK, sinteza) |
| MoE GEMM 0,5 / 0,9 | +7% / 0% | −3% / +5% | korak 1 i 6 |
| MTP prihvatanje 1,8 / 3,5 | −1% / −8% | +8% / −5% | korak 1 (merenje na modelu) |
| KV u BF16 (FP8 ne prođe) / NVFP4 | −7% / +6% | +6% / +5% | korak 1 (tačnost, Q-007) |
| Bez FP4 aktivacija (ni K1 ni GPU) | +5% | +6% | korak 1 (tačnost, Q-013) |
| DRAM iskorišćenje 0,70 / 0,90 | +1% / +3% | +14% / +5% | korak 6 (Ramulator) |
| Bez deljenja prefiksa | −5% | **+30%** | priroda posla korisnika |
| Brzi alati 0,5–3 s / spori 5–30 s | +2% / +10% | −11% / +13% | priroda posla korisnika |
| Model sa retkom atencijom | +2% | −11% | razvoj modela (Q-011) |

**Kombinovano:**

| | 8k | 64k deljeni | 64k pojedinačni |
| --- | --- | --- | --- |
| Najgore zajedno (PHY 6400, takt K1 −15%, atencija K1 0,56, GPU 0,75) | **0,78×** | **0,73×** | 1,00× |
| Osnova | 1,33× | 1,54× | 2,00× |
| Najbolje zajedno (atencija K1 0,90, GPU 0,50, RTX takt −15%) | 1,60× | 2,33× | 2,00× |

**Tumačenje.** Preostale nepoznanice mogu da pomere glavni odnos za **otprilike −40% do −50% naniže i +20% do +50% naviše**
od osnove. U najgorem slučaju rev C gubi od RTX PRO 6000. Tri stavke nose skoro sav rizik:
(1) brzina PHY-ja, (2) da li dizajn zaista postiže preklapanje faza u atenciji, (3) stvarna
brzina RTX-a u radu. Sve ostale stavke pojedinačno menjaju odnos za manje od ~10–15%.

## 6. Šta ovo znači za plan

- Proizvod koji se takmiči 2029–2030 treba da ima **računanje bar na nivou GPU-a iste cene**.
  Kapacitet memorije pomaže tek kada agenti nemaju zajednički kontekst.
- Prvi sledeći korak je **merenje na RTX PRO 6000 ili RTX 5090** (korak 1, sa vLLM-om, MTP-om i
  FP8 KV-om na Qwen3-Next), jer bez toga ne znamo stvarnu osnovu konkurenta.
- Drugi je **ponuda za LPDDR5X PHY na 12/16 nm** (brzina, cena), jer to je najveći pojedinačni
  rizik na 8k.

## 7. Dopuna (isti dan): koraci 2b, 3, 6a i 8a

- **2b (LLMCompass):** veliki GEMM na rev C 0,64 prema 1,0 iz naše formule. Realan raspon
  efikasnosti je 0,64–0,80 (Q-015), što na 64k odgovara −5% do −25% prednosti.
- **6a/8a (polje po događajima):** ping-pong i banke iz kompajlera 0,965; bez dodele banaka 0,74;
  dovod mora biti ≥ ~22 B/takt po polju, pa je multicast K/V obavezan (`step6/README.md`).
- **3 (ASAP7):** FP4 × 2 košta +31% površine PE-a; kartica Duo ~280–635 W (`step3/README.md`).
