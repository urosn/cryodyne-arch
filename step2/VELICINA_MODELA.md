# Do koje veličine modela važi Quad-256, i koja kartica za koji model

*13. dec 2026. Skripta: `step2/model_size.py`, rezultati: `results/model_size.csv`. Nastavak `FAZE_I_POLUGE.md`
(odeljci 3 i 3a) i odluke P-011.*

## Šta je rađeno

Isti model roja kao do sada (kriterijum: p95 celog kruga agenta < 10 s; težine u MXFP4, KV u FP8, spekulativno
dekodiranje 3 / 2,5, deljeni prefiks), ali sa četiri modela različite veličine. Dimenzije su iz zvaničnih
konfiguracija i kartica modela (`step0/workloads.yaml`):

| Model | Parametri (ukupno / aktivno) | Vrsta | Težine u MXFP4 | KV po tokenu (FP8) | Stanje po agentu |
|---|---|---|---|---|---|
| Qwen3-Next 80B A3B | 80B / 3,3B | hibrid (GDN + atencija) | ~43 GB | 12 kB | 38 MB |
| Qwen3 235B A22B | 235B / 21B | čista atencija (GQA) | ~125 GB | 96 kB | — |
| Qwen3.5 397B A17B | 396B / 15B | hibrid (GDN + atencija) | ~212 GB | 15 kB | 94 MB |
| DeepSeek-V3 671B | 671B / 36B | MLA | ~357 GB | 35 kB | — |

Uređaji:
- K1 D-64 Quad sa 256, 512 i 1024 GB (isti čipovi i propusnost, 64 / 128 / 256 GB po čipu);
- GPU 2029 kao N kartica od 96 GB po 9.000 USD: najmanji N u koji model staje, i 2N;
- Asimov-like sa 288 i 864 GB.

Deljenje konteksta je u dve varijante: ceo početni kontekst i izmereno (prvih 3.072 tokena, `prefix_share.py`).

## Rezultati (agenti po kartici, i na 1.000 USD; 8k / 64k / alati)

Izmereno deljenje (3.072 tokena), najvažnije vrste:

| Model | K1 Quad 256 GB (9.957 USD) | K1 Quad 512 GB (16.869 USD) | Najbolji GPU | Asimov-like 288 GB |
|---|---|---|---|---|
| Qwen3-Next 80B | 480 / 240 / 1152 → **48,2 / 24,1 / 115,7** | 480 / 256 / 1152 → 28,5 / 15,2 / 68,3 | ×1: 32,0 / 5,3 / 46,2 | 26,3 / 12,5 / 55,2 |
| Qwen3 235B | 40 / 8 / 144 → **4,0 / 0,8 / 14,5** | 40 / 8 / 144 → 2,4 / 0,5 / 8,5 | ×4: 4,4 / 0,9 / 11,6 | 1,3 / 0 / 7,9 |
| Qwen3.5 397B | 88 / 16 / 104 → 8,8 / 1,6 / 10,4 | 88 / 40 / 136 → 5,2 / 2,4 / 8,1 | ×8: 9,3 / 6,2 / 30,2 | 3,3 / 1,3 / 3,9 |
| DeepSeek-V3 671B | ne staje | 0 / 0 / 8 → praktično neupotrebljivo | ×8: 0,8 / 0,2 / 3,1 | ne staje (864 GB: 0 / 0 / 8) |

Sa deljenjem celog početnog konteksta slika je ista, osim što Qwen3.5 397B na Quad-256 ne gubi ništa (96 / 64 / 168,
kao Quad-512). Pun spisak, uključujući Quad-1024, GPU ×N i ×2N i Asimov-like 864 GB, je u `results/model_size.csv`.

## Šta iz ovoga sledi

**1. Za velike modele kapacitet nije ograničenje, nego brzina.** Za Qwen3 235B i Qwen3.5 397B Quad-256, Quad-512 i
Quad-1024 imaju isti broj agenata, osim 397B uz kratko deljenje u 64k. Kad model staje, broj agenata koji stižu u
10 s određuje propusnost i računanje po tokenu, a oni rastu sa *aktivnim* parametrima i sa KV kešom, ne sa
ukupnom veličinom. Više memorije od toga se ne isplati.

**2. Granica za Quad-256** je između ~125 GB težina (235B: bez gubitka) i ~210 GB (397B: gubitak samo kad svaki agent
nosi dug privatan kontekst, 64k). Pravilo za kupca: modeli do ~150 GB težina u MXFP4 (otprilike do 250–300B parametara)
→ Quad-256; 150–230 GB → Quad-256 za kratke ili deljene kontekste, inače Quad-512; preko toga jedna kartica nije
dovoljna. Quad-1024 nema smisla ni za jedan od četiri modela.

**3. K1 voli hibridne modele.** Qwen3.5 397B (hibrid, mali KV) daje 2,4 puta više agenata od dvostruko manjeg Qwen3 235B
(čista atencija, KV 6,4 puta veći). Kod čiste atencije svaki agent pri svakom koraku čita svoj KV keš, pa propusnost
ode na to. Ovo potvrđuje osnovnu ideju CRYODYNE-a: čip za hibridne SSM + atencija modele.

**4. Najveći modeli (DeepSeek-V3, Kimi K2) traže više kartica.** Jedna K1 kartica ne stiže kriterijum od 10 s (36B
aktivnih parametara, 128 glava MLA). To nije pitanje memorije nego brzine po tokenu; rešenje je podela modela na
više kartica preko K1-link mreže, što ovaj model još ne simulira (Q-026).

**5. Prema konkurenciji po dolaru:**
- 80B: Quad-256 ~1,5× (8k) i 2,5–4,5× (64k, alati) bolji od GPU-a.
- 235B: oko GPU ×4 (0,9–1,3×), a 1,5–1,8× bolji od GPU ×2.
- 397B: oko GPU ×8 u 8k (0,95×); gubi u 64k i u alatima (0,26–0,34×).
- 671B: samo GPU.
- Asimov-like je u ovom modelu iza i K1 i GPU-a za sve modele, jer ima malo računanja po dolaru; njegova prednost
  (kapacitet) ovde se ne vidi, pošto kapacitet nije ograničenje.

## Ograde

- **GPU ×N je modelovan optimistično:** N kartica kao jedan uređaj sa efikasnošću veze 0,9. Kartice klase RTX PRO 6000
  nemaju NVLink, pa bi stvarna podela modela na 4–8 kartica preko PCIe bila sporija. Rezultati za GPU ×4 i ×8 su gornja
  granica za GPU; stvarna prednost K1 kod 235B i 397B je verovatno veća od prikazane. To je procena, nije izmereno.
- Za K1 nije modelovan rad na više kartica, pa je 671B prikazan kao „jedna kartica ne može“, a ne kao „K1 ne može“.
- Kriterijum od 10 s po krugu je strog za velike modele; uz blaži kriterijum (npr. 20 s) svi bi imali više agenata,
  a odnosi bi se pomerili. Ovde nije računato.
- Deljeni ekspert u Qwen3.5 397B (1024) je pretpostavka; podaci o modelu su sa kartice modela, ne iz config.json.

## Šta sledi

1. Proizvodna linija: Quad-256 kao glavna kartica; Quad-512 za modele od ~150–230 GB sa dugim privatnim kontekstom;
   bez Quad-1024.
2. Q-026: model rada na više kartica (podela slojeva ili eksperata preko K1-link), da se vidi koliko kartica treba
   za modele od 600B+ i kako se tada poredi sa GPU ×8.
3. Ponoviti poređenje sa realnijim modelom GPU ×N (PCIe bez NVLink-a, efikasnost 0,6–0,7).
