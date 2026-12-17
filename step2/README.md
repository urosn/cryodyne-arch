# Korak 2a — analitička gruba procena varijanti arhitekture

Verzija 0.1, 29. nov 2026. Ulaz: `step0/workloads.yaml` v0.2 (bez ternarnih formata) i
`step2/variants.yaml`. Pokretanje: `python3 arch_model.py` i `python3 arch_model.py --sens`.

## Šta je ovaj model, a šta nije

`arch_model.py` je model **prvog reda** (roofline). Za svaki scenario i svaku varijantu računa
koliko bajtova mora da prođe kroz memoriju i koliko operacija mora da se izvrši u jednom koraku
dekodiranja. Zatim uzima najsporije od četiri ograničenja (memorija, matrice, atencija,
rekurencija) i dodaje fiksni trošak po sloju. Isto radi za prefill od 8192 tokena i za
pravljenje nove grane stanja.

MoE je uračunat realno za batch: pri batch-u 64 Qwen3-Next ne čita 10 eksperata po sloju, nego
gotovo sve, jer razni tokeni biraju razne eksperte. Zato D1 po koraku čita oko 57 GB težina,
a ne 3.6 GB kao pri batch-u 1.

Model **ne** obuhvata: kašnjenje memorije, nebalans MoE eksperata, neidealno preklapanje
računanja i prenosa, energiju i potrošnju. Sve brojke za CRYODYNE varijante su pretpostavke za
22/28 nm (`variants.yaml`). Služi za odbacivanje loših pravaca, ne za konačne brojke.

**Provera razumnosti:** model za RTX 5090 i Nemotron-H 8B u 4 bita daje oko 270 tokena/s
po korisniku. To je istog reda veličine kao brzine koje se objavljuju za modele od 8B u 4 bita
na toj kartici (procena; tačna provera dolazi iz koraka 1b).

## Rezultat: tokena u sekundi

P = tokena/s za jednog korisnika (P7: po grani, 8 grana istovremeno). D = ukupno tokena/s.
Zvezdica (*) znači da scenario ne staje u memoriju kartice.

| Varijanta | P1 | P2 | P3 | P4 | P5 | P7 | D1 | D2 | D3 | D4 |
|---|---|---|---|---|---|---|---|---|---|---|
| V1 osnova (64 MB, 273 GB/s, 48 GB) | 44 | 6 | 41* | 21 | 5* | 23* | 175* | 102* | 90* | 58* |
| V2 bus 512 bita (546 GB/s, 64 GB) | 88 | 12 | 82 | 38 | 9 | 47 | 350* | 204* | 179* | 116* |
| V3 samo LPDDR5 (205 GB/s) | 33 | 4 | 31* | 16 | 3* | 17* | 131* | 77* | 67* | 43* |
| V5 128 MB + 546 GB/s | 90 | 12 | 83 | 38 | 9 | 47 | 350* | 204* | 179* | 116* |
| V8 = V5 bez rekurentne jedinice | 90 | 12 | 83 | 38 | 9 | 47 | 350* | 204* | 179* | 116* |
| V9 = V5 bez State Fabric-a | 87 | 12 | 81 | 38 | 9 | 46 | 349* | 204* | 179* | 116* |
| V10 dva V5 čipa na kartici | 163 | 21 | 149 | 68 | 16 | 86 | 631 | 369 | 323* | 208* |
| RTX 5090 (referenca) | 270 | 38* | 252* | 134* | 29* | 147* | 1142* | 668* | 587* | 379* |
| H100 SXM (referenca) | 481 | 70 | 452 | 247 | 54 | 269 | 2129* | 1246* | 1095* | 706* |

Pune tabele: `results/decode_prefill.csv`, `results/sensitivity_state.csv`, `results/area.csv`.

## Nalazi

**1. Sve je ograničeno memorijom; odlučuje propusnost DRAM-a.** U gotovo svim slučajevima usko
grlo je memorija. Udvostručavanje busa (V1 → V2) udvostručava brzinu, a dodatno računanje (V7)
ili manje računanja (V6) dekodiranje gotovo ne menja. Zato je pitanje LPDDR5X PHY-ja za
22/28 nm najvažnije otvoreno pitanje: ako ga nema (V3), gubi se oko četvrtina brzine.

**2. Računanje ipak određuje prefill, dakle obradu dugog ulaza.** Za Nemotron-H 56B prompt od
8192 tokena traje oko 20 s na 64 TFLOPS, oko 10 s na 128 TFLOPS, a oko 3 s na RTX 5090. Agenti
stalno čitaju duge izlaze alata, pa ovo nije sporedno. Računanje treba dimenzionisati prema
prefill-u, a memoriju prema dekodiranju.

**3. State Fabric kao SRAM na 22 nm skoro ništa ne menja.** Ovo je najvažniji, i nepovoljan,
nalaz. Pri batch-u 1 stanje čini mali deo saobraćaja u poređenju sa težinama (V9 ≈ V5). Pri
velikom batch-u stanje dominira (D3: oko 235 GB po koraku, naspram 55 GB težina), ali je tada
toliko veliko (oko 118 GB) da ga nijedan SRAM ne može primiti. Čak i neograničeni State Fabric
podiže D3 sa 179 na oko 405 tokena/s, a 512 MB SRAM-a samo na 180.
**Stanje u 2 bajta (BF16 ili FP16) umesto FP32 donosi više (D3: 179 → 288) nego 512 MB SRAM-a.**
Preliminarno merenje (`step1/STATE_PRECISION.md`) pokazuje da je FP16 za to bolji izbor od BF16. Zato je merenje
tačnosti stanja u BF16 (i FP8) u koraku 1 sada prioritet, a uloga State Fabric-a mora da se
preispita (vidi otvoreno pitanje Q-003 u `DECISIONS.md`).

**4. Namenska rekurentna jedinica ne menja brzinu (V8 ≈ V5).** Rekurencija nije usko grlo ni u
dekodiranju ni u prefill-u, pri ovim pretpostavkama. Njena moguća vrednost je u energiji i
površini, što ovaj model ne meri. To se proverava u koracima 3 i 4, pre nego što se zadrži.

**5. Grananje stanja: dobitak je pre svega u tome što se KV ne kopira.** Nova grana za
Qwen3-Next (P3) traje oko 0.04 ms kad je stanje na čipu, 0.35 ms kroz DRAM, a oko 15 ms ako se
kopira i KV prefiksa. Glavni dobitak (KV se deli, ne kopira) softver na GPU-u već postiže
deljenjem prefiksa (npr. u vLLM-u), pa hardversko grananje samo po sebi nije jaka razlika.

**6. Prema RTX 5090 ne pobeđujemo brzinom, nego kapacitetom.** RTX 5090 je u P1 oko 3 puta brža
(1792 GB/s naspram 546). Ali P2, P3, P4, P5 i P7 ne staju u njenih 32 GB, a u 64 GB naše kartice
staju. Za P3 (Qwen3-Next 80B) V5 daje oko 83 tokena/s na jednoj kartici. Priča za radne
stanice je zato: **veliki hibridni modeli na jednoj kartici, po nižoj ceni**, a ne „brže od GPU-a".

**7. Data centar sa jednim LPDDR čipom nije konkurentan.** Nijedan D scenario ne staje u 64 GB, a
propusnost je 6 puta manja od H100. Serverska kartica treba više čipova (V10) i više memorije, ili
drugu memoriju. To je dodatni razlog što je kartica za radne stanice prva.

**8. Površina.** V5 je procenjen na oko 410 mm² (raspon 310–570), blizu praktične granice od
450 mm². V6 (192 MB) je preko granice. Brojke su vrlo nesigurne dok ne stigne PDK (korak 3).

## Šta sledi

- **Korak 1 (merenja na GPU-u)** kalibriše efikasnosti iz `variants.yaml` i meri tačnost stanja
  u BF16/FP8. To je sada najvredniji sledeći podatak.
- **Korak 2b:** unakrsna provera najboljih varijanti (V2, V5, V10) u LLMCompass-u i Stream-u.
- **Nove varijante za sledeći krug:** stanje u BF16/FP8; kompresija stanja; kartica sa dva čipa
  kao osnova za radnu stanicu; prefill na 128 TFLOPS uz bus od 512 bita.

## 2a-LEXI · Kodiranje eksponenata (`lexi_check.py`, 5. dec 2026)

Po uzoru na LEXI (UW-Madison, arXiv 2603.15589). Pretpostavke, nije mereno. Odnos rev C Duo / RTX PRO 6000
(krug < 10 s): brže premeštanje sesija preko PCIe (x1,25–1,39) ne menja ništa (PCIe nije usko grlo);
KV u memoriji 7 umesto 8 bita (samo K1): 8k 1,33 → 1,47, alati 512 1,17 → 1,28, 64k bez promene (tamo
odlučuje računanje). Korak broja agenata iznad 320 je 32, pa je stvarni dobitak 0–10%. Da li se FP8
eksponenti uopšte sabijaju meri `step1/exponent_entropy.py` (Q-016).

## 2a-2029 · Konkurent u vreme izlaska (`future_gpu.py`, 5. dec 2026)

Odnos rev C Duo / GPU (krug < 10 s): danas 1,17–1,54×; prema GPU-u sa 1,5× računanja i 1,3× propusnosti
0,81–0,95×; sa 2× računanja i 1,5× propusnosti 0,68–0,74×. Projekcije su pretpostavke (Q-019).

## Provera K1 putanje (`tests/test_k1_putanja.py`, 17. dec 2026)

`swarm_sim.py` primenjuje K1 opcije (FP4 2x, atencija izmerena na sistoličkom nizu) samo na varijante čije ime počinje sa „K1“.
Test proverava da svaka skripta ovde upisuje naš čip pod takvim imenom i da `tco_3y.py` i `node14_levers.py` daju isti broj
agenata za iste kartice. Na kodu pre PR 44 pada na `tco_3y.py`. Pokretanje iz korena repoa: `python3 -m pytest -q step2/tests`.
