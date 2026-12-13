# Na čemu čip troši vreme u roju agenata, i šta se od toga može iskoristiti

*13. dec 2026. Skripte: `step2/phase_util.py`, `step2/use_compute.py`, `step2/capacity.py`, `step2/prefix_share.py`.
Rezultati: `results/phase_util.csv`, `results/use_compute.csv`, `results/capacity.csv`.*

Pitanje od kog se krenulo: da li čip u roju agenata uglavnom čeka podatke iz memorije, pa nizovi
stoje, ili stvarno računa, pa mu treba još čipova? I može li se neiskorišćeno računanje pretvoriti
u prednost nad GPU-om i Positronom?

Sve brojke su iz istog modela roja kao `perf_per_cost.py`: Qwen3-Next 80B A3B u MXFP4, kriterijum
„p95 celog kruga < 10 s“, uređaji K1 D-64 Quad (14 nm, 1,15 GHz, 512 GB), Asimov-like 288 GB i
GPU 2029 (9.000 USD). Ovo je model, ne merenje na silicijumu.

## 1. Koraci su skoro uvek mešani

Kad na kartici radi nekoliko stotina agenata, skoro u svakom koraku bar jedan agent obrađuje upravo
pristigli izlaz alata (prefill). Taj posao se spaja sa generisanjem (decode) svih ostalih agenata u
jedan prolaz kroz težine. Zato je oko 90 % vremena u **mešanim koracima**, a samo ~10 % u koracima
čistog generisanja. Slika „čip pri generisanju čeka memoriju“ tačna je za tih 10 %, ali ne opisuje
radnu tačku.

Iskorišćenje u mešanim koracima, K1 D-64 Quad (procenat trajanja koraka, u odnosu na ostvarive brzine):

| Scenario | Memorija | Računanje | Šta određuje brzinu | Najveći deo računanja |
|---|---|---|---|---|
| 8k | 84 % | 77 % | memorija (89 % koraka) | ravnomerno: GEMM, atencija, rekurencija |
| 64k | 26 % | 97 % | računanje | atencija u obradi ulaza (62 %) |
| alati 512 | 62 % | 94 % | računanje | rekurencija u generisanju na VPU (39 %) |

Zaključak: nizovi ne stoje. U 8k je K1 Quad uravnotežen, sa nešto više memorije nego računanja
u ograničenju. U 64k i u scenariju alata ograničava računanje. GPU izgleda slično (8k vezan za
memoriju, 64k za atenciju). Asimov-like je vezan za računanje u sva tri scenarija, jer ima mnogo
propusnosti, a nizova kao jedan K1 čip na 2 GHz.

**Iznenađenje u scenariju alata.** Najveći deo računanja nije rekurencija u obradi ulaza na
nizovima (8 %), nego ažuriranje stanja svakog agenta za svaki generisani token na vektorskoj
jedinici (VPU, 39 %). Spekulativno dekodiranje (MTP) to umnožava: proverava 4 tokena po agentu i
ponavlja prihvaćena ažuriranja (×2 u modelu).

## 2. Poluge koje menjaju odnos računanja i memorije (`use_compute.py`)

Agenti na 1.000 USD za 8k / 64k / alati. Osnova: K1 Quad 32,2 / 20,9 / 79,7; Asimov-like
26,3 / 13,1 / 55,2; GPU 35,6 / 21,3 / 88,9.

| Poluga | K1 Quad | Asimov-like | GPU |
|---|---|---|---|
| Više spekulativnih predloga: 5 (svi) | 34,1 / 19,0 / 64,5 | 25,0 / 13,1 / 44,7 | 35,6 / 18,7 / 78,2 |
| Više spekulativnih predloga: 7 (svi) | 32,2 / 18,5 / 56,9 | 21,7 / 11,8 / 36,8 | 33,8 / 16,0 / 60,4 |
| KV keš u NVFP4 (svi) | 37,9 / 20,9 / 79,7 | 26,3 / 13,1 / 55,2 | 42,7 / 22,2 / 99,6 |
| 2:4 retke težine (svi) | 37,9 / 20,9 / 83,5 | 28,9 / 13,8 / 57,8 | 39,1 / 22,2 / 99,6 |
| Retka atencija top-2048 (svi, traži takav model) | 47,4 / 45,5 / 94,8 | 42,1 / 34,2 / 65,7 | 49,8 / 49,8 / 120,9 |
| Rekurencija u obradi ulaza 2× (samo K1) | bez promene | — | — |
| Atencija u obradi ulaza 0,76 → 0,90 (samo K1) | 32,2 / 22,8 / 79,7 | — | — |
| VPU 2× jača (samo K1) | 32,2 / 20,9 / 83,5 | — | — |
| VPU paralelno sa nizovima (samo K1) | 32,2 / 24,7 / 83,5 | — | — |
| VPU paralelno sa nizovima (svi) | 32,2 / 24,7 / 83,5 | 36,8 / 15,1 / 89,4 | 35,6 / 24,9 / 88,9 |
| KV4 + 2:4 + VPU paralelno (svi) + VPU 2× (K1) | 45,5 / 24,7 / 113,8 | 42,1 / 16,4 / 94,7 | 49,8 / 25,8 / 120,9 |

Šta ovo znači:

1. **Spekulativno dekodiranje je već u osnovi** (3 predloga, 2,5 prihvaćena, za sve uređaje). Više
   predloga za ovaj model *šteti*, najviše u scenariju alata (−19 do −33 %), jer svaki predloženi
   token košta ažuriranje rekurentnog stanja. Kod hibridnih SSM modela višak računanja se ne
   pretvara lako u uštedu memorije. Prihvatanje 2,94 i 3,14 je pretpostavka (geometrijski model,
   0,7 po tokenu).
2. **Softverske poluge za sve** (KV4, 2:4, retka atencija) pomažu i nama i konkurenciji, pa poredak
   ostaje isti. GPU od njih dobija jednako ili više.
3. **Poluge samo za K1** daju malo: najviše paralelan rad VPU-a i nizova (+18 % u 64k, +5 % u alatima).
   Čim se jedno usko grlo ukloni, K1 postaje vezan za memoriju. To je znak uravnoteženog čipa, ne mana.
   Paralelan rad je ipak vredan kao **zahtev za raspoređivanje u polju**: rekurencija u generisanju
   agenata A (VPU) i obrada ulaza agenata B (nizovi) nemaju zavisnost i mogu da teku istovremeno,
   ako SRAM banke i redovi komandi to dozvole. Model je do sada sabirao njihova vremena za sve uređaje.
4. Odnos K1 Quad prema GPU-u od 9.000 USD posle svih poluga ostaje oko 0,91 / 0,96 / 0,94, kao u
   osnovi (0,90 / 0,98 / 0,90). **Bolje korišćenje računanja ne menja konkurentnost.**

## 3. Kapacitet memorije: poluga koja menja poredak (`capacity.py`)

U radnoj tački roj na K1 Quad zauzima samo 57–94 GB od 512 GB. Razlog je deljeni prefiks: početni
kontekst (8k ili 64k tokena) čuva se jednom za sve agente. Memorija je ~87 % troška delova kartice,
pa se plaća kapacitet koji ostaje prazan.

Isti čip i ista propusnost (1024 bita LPDDR5X po čipu), ali 64 GB umesto 128 GB po čipu:

| Uređaj | Cena (model) | Agenti | Na 1.000 USD | Prema GPU-u 9.000 |
|---|---|---|---|---|
| **Deljeni prefiks** | | | | |
| K1 Quad 512 GB | 16.869 | 544 / 352 / 1344 | 32,2 / 20,9 / 79,7 | 0,90 / 0,98 / 0,90 |
| K1 Quad 256 GB | 9.957 | 544 / 352 / 1344 | 54,6 / 35,4 / 135,0 | 1,53 / 1,66 / 1,52 |
| Asimov-like 288 GB | 12.170 | 320 / 160 / 672 | 26,3 / 13,1 / 55,2 | 0,74 / 0,62 / 0,62 |
| GPU 2029, 96 GB | 9.000 | 320 / 192 / 800 | 35,6 / 21,3 / 88,9 | 1 |
| **Bez deljenog prefiksa** | | | | |
| K1 Quad 512 GB | 16.869 | 480 / 248 / 1024 | 28,5 / 14,7 / 60,7 | 0,94 / 2,8 / 1,7 |
| K1 Quad 256 GB | 9.957 | 480 / 216 / 1024 | 48,2 / 21,7 / 102,8 | 1,6 / 4,1 / 3,0 |
| Asimov-like 288 GB | 12.170 | 320 / 152 / 672 | 26,3 / 12,5 / 55,2 | 0,87 / 2,4 / 1,6 |
| GPU 2029, 96 GB | 9.000 | 272 / 48 / 312 | 30,2 / 5,3 / 34,7 | 1 |

Quad sa 256 GB ima isti broj agenata kao sa 512 GB, a košta ~41 % manje. Sa deljenim prefiksom to je
oko 1,5–1,7 puta više agenata po dolaru od GPU-a od 9.000 USD. Bez deljenog prefiksa 256 GB gubi
nešto u 64k (216 prema 248), ali je i dalje najbolji po dolaru, a GPU sa 96 GB tada jako pada.

**Ograde (važne):**
- Važi za ovaj model (~42 GB težina). Za veće modele (npr. MoE sa 200+ GB težina u FP4) treba 512 GB
  ili više. Zato je kapacitet **parametar proizvoda**, a ne jedna kartica: Quad-256 za srednje
  modele i Quad-512 za velike.
- Cena po GB je ista u modelu (15 USD). U stvarnosti su manji LPDDR5X paketi često skuplji po GB.
  Treba proveriti i da li paketi koji daju 64 GB po čipu na 1024 bita postoje na 8533 MT/s.
- Cena GPU-a je fiksna (tržišna). I Positron bi mogao da ponudi manju konfiguraciju; njegova poruka
  je, međutim, veliki kapacitet (864 GB i više).
- Varijanta sa 32 GB po čipu (128 GB) nije završena: simulacija sa izbacivanjem u RAM bila je
  predugačka i prekinuta je.

## 3a. Merenje deljenja na stvarnim tragovima (`prefix_share.py`)

Pretpostavka o deljenom prefiksu izmerena je na javnim produkcionim tragovima Mooncake (Kimi, Moonshot AI;
FAST'25, `github.com/kvcache-ai/Mooncake`, `FAST25-release/traces`). To je jedan sat stvarnog saobraćaja: za svaki
zahtev dužina ulaza i hešovi blokova od 512 tokena, a isti heš znači isti prefiks. Tekst nije objavljen, pa se ne zna
*šta* je zajedničko. Tragovi nisu u repozitorijumu (`python3 prefix_share.py PUTANJA/traces`).

| Trag | Zahteva | Prosečan ulaz | Udeo tokena u blokovima viđenim ranije | Od toga „javni“ (≥ 20 zahteva) | Javni početak po zahtevu |
|---|---|---|---|---|---|
| alati i agenti | 23.608 | ~8.900 tokena | 55 % | 35 % | ~3.000 tokena (medijana 71 % ulaza) |
| razgovor | 12.031 | ~12.300 | 37 % | 5 % | ~600 tokena |
| sintetički (javni skupovi) | 3.993 | ~15.600 | 64 % | 5 % | mali |

„Javni“ početak je stabilan: između praga od 20 i 1000 zahteva ostaje oko 3.000 tokena. To su verovatno sistemska
uputstva i opisi alata. Ostatak ponovne upotrebe (21 % u tragu alata) su raniji krugovi istog agenta, koji su i u
modelu roja ionako jedna kopija po agentu. U prozoru aktivnosti od 30–600 s istovremeno aktivni zahtevi alata drže
51–66 % blokova koje bi držali bez deljenja.

Poređenje sa modelom: model je pretpostavljao da je ceo početni kontekst zajednički (8.192 ili 65.536 tokena).
U tragu alata zajednički je samo oko 3.000 tokena. Za 64k u tragu nema primera, pa ostaje pretpostavka.

Ponovljena analiza kapaciteta sa izmerenim deljenjem (`share_tok=3072`: zajedničkih je prvih 3.072 tokena, ostatak
je privatan):

| Uređaj | Agenti | Na 1.000 USD | Prema GPU-u 9.000 |
|---|---|---|---|
| K1 Quad 512 GB | 480 / 256 / 1152 | 28,5 / 15,2 / 68,3 | 0,89 / 2,9 / 1,5 |
| **K1 Quad 256 GB** | **480 / 240 / 1152** | **48,2 / 24,1 / 115,7** | **1,51 / 4,5 / 2,5** |
| Asimov-like 288 GB | 320 / 152 / 672 | 26,3 / 12,5 / 55,2 | 0,82 / 2,4 / 1,2 |
| GPU 2029, 96 GB | 288 / 48 / 416 | 32,0 / 5,3 / 46,2 | 1 |

Zaključak merenja: deljenje je manje nego što je model pretpostavljao, ali to Quad-256 ne ruši. Sa ~3.000
zajedničkih tokena Quad-256 gubi u odnosu na Quad-512 samo u 64k (240 prema 256 agenata), a ostaje najbolji po dolaru.
GPU sa 96 GB gubi mnogo više, jer mu kapacitet postaje usko grlo. Odlučujuće za Quad-256 nije deljenje, nego
**veličina modela**: model od ~42 GB sa kontekstom roja staje u 256 GB.

Ograde: trag je mešani javni saobraćaj jednog servisa, ne roj jednog kupca. Roj jednog kupca (isti agent, isti alati)
verovatno deli više, pa je ovo bliže donjoj granici. Dužine konteksta u tragu (~9k) odgovaraju scenariju 8k, a ne 64k.

## 4. Šta sledi

1. Kapacitet po kartici uvesti kao parametar proizvoda (P-011) i u modelu cene raditi sa stvarnim
   cenama paketa LPDDR5X po kapacitetu (pitanje za Samsung / dobavljača).
2. Zahtev za raspoređivanje u polju: VPU i nizovi rade paralelno nad različitim agentima. Proveriti u
   xcrysim (konflikti SRAM banaka) pre nego što se računa kao dobitak.
3. Za hibridne SSM modele ne računati na više od 3 spekulativna predloga. Jeftinije ažuriranje
   stanja pri proveri predloga (bez ponavljanja, ×2 → ×1) je softversko pitanje vredno merenja.
4. Ponoviti analizu kapaciteta sa većim modelom, da se vidi gde Quad-256 prestaje da važi. Posle merenja deljenja
   (3a) ovo je glavno otvoreno pitanje za Quad-256. Urađeno: `VELICINA_MODELA.md` (do ~150 GB težina Quad-256 bez gubitka;
   za veće modele ograničava brzina, ne kapacitet).
5. Izmeriti deljenje na zapisima roja konkretnog kupca (isti oblik mere kao `prefix_share.py`: hešovi blokova).
