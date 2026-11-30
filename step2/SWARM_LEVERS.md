# Mere za više agenata i prednost za hibride (swarm_sim v2, 30. nov 2026)

> **ISPRAVKA (isti dan, kasnije):** tabele ispod su izračunate sa RTX PRO 6000 od 500 TFLOPS FP8.
> Tačno je 1008 TFLOPS (FP4 2015). Sa ispravkom, uz isti softver za sve, K1-16 Duo **gubi** od
> RTX PRO 6000 (8k: 120/80 prema 176/120; 64k: 40/40 prema 80/64). Ponovo izračunati CSV-ovi su
> u `results/swarm_levers*.csv` (kolone sada uključuju i rev C). Nalazi 3 (upravljanje sesijama
> ne menja rezultat) i 2 (zid je računanje obrade ulaza) i dalje važe i još su jači. Nova
> arhitektura i važeći brojevi: `K1_REVC.md`.

Pitanje: da li možemo da pojačamo prednost K1 za hibridne modele i hardversko upravljanje
sesijama, da bi kartica izvršavala više agenata? Ovaj dokument daje provere izvora, proširenu
simulaciju i zaključak. Sve brojke iz simulacije su **procene modela prvog reda**, a ne merenja.

## 1. Kuda odlazi propusnost (Qwen3-Next 80B-A3B, MXFP4)

Parametri modela su iz njegove konfiguracije (`step0/workloads.yaml`, provereno); računica je naša.

- Rekurentno stanje jednog agenta: 36 slojeva × 32 glave × 128 × 128, u FP16 **~36 MB**,
  nezavisno od konteksta.
- KV keš: samo 12 slojeva sa atencijom, **~24 KB po tokenu** u BF16 (~0,8 GB na 32k konteksta).
- Težine: ~42 GB; pri velikom batch-u MoE dotakne skoro sve eksperte.

Jedan korak dekodiranja za 112 agenata na 32k: KV ~90 GB (~65%), težine ~40 GB (~29%),
stanje ~8 GB (~6%). Posledice:

1. Kod mnogo agenata sa dugim kontekstom najveći trošak hibrida je **KV keš slojeva sa
   atencijom**, a ne rekurentni deo.
2. Stanje aktivnih agenata **ne može da stane u SRAM** (36 MB po agentu, 64 MB po čipu). State
   Fabric kao skladište stanja svih agenata ne važi za ovaj rad (Q-003).

## 2. Provera izvora: šta GPU softver već ima (stanje novembra 2026)

| Mera | Postoji li za GPU? | Izvor |
| --- | --- | --- |
| KV u FP8 | Da; NVIDIA Nemotron 3.5 izdaje model sa FP8 KV kao podrazumevanim | tehnički izveštaj Nemotron 3.5 (arXiv 2610.38095), §4.5 |
| KV u NVFP4 (4,5 bita) | Da, u istraživanju; medijana oporavka tačnosti 99,36% (FP8: 99,52%) na 35 testova | isto, Tabela 18 |
| Stanje u FP16 + stohastičko zaokruživanje | Da, „agresivni" recept za Mamba stanje | isto, §4.5 (Tabela 12) |
| MTP (spekulativno dekodiranje) | Da; Qwen3-Next MTP u vLLM/ATOM; Nemotron 3.5 prihvata ~4,1–4,7 tokena po koraku | ROCm/ATOM PR #239; Nemotron 3.5 Tabela 8 i 25 |
| Odloženi upis stanja (čuvaju se ulazi, ne stanje) | **Da: ReplaySSM** (Tri Dao, jun 2026), za Mamba-2 i Gated DeltaNet; spekulativno 1,87–1,96× nad standardnim dekodiranjem u vLLM-u | tridao.me/blog/2026/replayssm; NVIDIA tehnički blog |
| Deljenje prefiksa za hibride | Da, u vLLM-u; Mamba stranica ≈ 4K tokena KV-a, pa je mreža tačaka za nastavak gruba | Nemotron 3.5 §5.3 |
| Retka atencija (top-k) | Da, DeepSeek V3.2 (DSA, lightning indexer, k ≈ 2048); u hibridima sa linearnim slojevima još nije standard | arXiv 2512.02556; TensorRT-LLM blog 15 |

**Ispravka ranijeg predloga.** U prethodnom odgovoru „odloženi upis stanja" je predstavljen kao
moguća prednost K1. ReplaySSM pokazuje da je ista ideja već izvedena softverski na GPU-u. To je
dobra vest za tačnost ideje, ali loša za tvrdnju o prednosti: **to nije razlika između K1 i
GPU-a**. Na agentskom radu Nemotron 3.5 meri samo +4,7% do +6,4% od ReplaySSM-a.

## 3. Šta je dodato u simulaciju (`step2/swarm_sim.py`)

- **Ispravka:** korak dekodiranja je čitao stanje u FP32 (`state_bits: 32` iz workloads.yaml), a
  snimak se računao u FP16. Sada je svuda FP16 (Q-002). Osnova se zato malo promenila
  (8k: 112/96 → 120/104 na finijoj mreži broja agenata).
- **Opcije (važe za SVE uređaje, jer postoje i u softveru za GPU):** `--kv-bits` (16/8/4.5),
  `--share` (zajednički prefiks se čuva i čita jednom), `--mtp-draft/--mtp-accept`,
  `--prefetch` (vraćanje na karticu pre izlaza alata).
- **Samo K1 (hardverske poluge):** `k1_attn_eff` (efikasnost atencije u obradi ulaza, osnova 0,5)
  i `k1_mm_scale` (više MAC jedinica).
- **Zavisi od modela (svi uređaji):** `topk` (retka atencija, indekser = 1/8 cene pune atencije,
  ključevi indeksera = 1/16 KV-a, pretpostavke).
- **Druga mera:** p95 trajanja celog kruga (izlaz alata → 300 tokena gotovo) ispod 10 s
  (pretpostavka). Mera „prvi token" ne vidi ubrzanje generisanja (MTP), pa je bila nepravedna.
- `--suite` pušta sve mere i piše `results/swarm_levers*.csv`.

## 4. Rezultati

Ćelija = najveći broj agenata **(p95 prvog tokena < 1 s) / (p95 celog kruga < 10 s)**.

### Dug kontekst: početak 64k, +2048 po krugu (`results/swarm_levers_ctx64k.csv`)

| Mera | K1-22 Duo | K1-16 Duo | RTX PRO 6000 | Mac M5 Ultra 256 |
| --- | --- | --- | --- | --- |
| A · osnova (stanje FP16, KV BF16) | 8/8 | **48/16** | 24/8 | 0/0 |
| A · KV u FP8 | 8/8 | 48/24 | 40/16 | 0/8 |
| A · deljeni prefiks | 8/8 | 48/32 | 32/24 | 0/8 |
| A · MTP 3 predloga, 2,5 prihvaćeno | 8/8 | 40/24 | 24/24 | 0/8 |
| A · unapred vraćanje 0,5 s | 8/8 | 48/16 | 24/8 | 0/0 |
| **B · softver za sve** (FP8 + prefiks + MTP + vraćanje) | 8/8 | **40/40** | **32/32** | 0/8 |
| B · isto, KV NVFP4 | 0/8 | 40/40 | 40/40 | 0/8 |
| C · + K1 atencija 0,5 → 0,7 | 16/16 | 56/56 | 32/32 | 0/8 |
| C · + K1 +50% MAC | 16/16 | 72/64 | 32/32 | 0/8 |
| **C · + K1 oba** | 24/24 | **88/72** | 32/32 | 0/8 |
| C · + K1 oba, i GPU/Mac atencija 0,7 (provera poštenja) | 24/24 | **88/72** | **48/48** | 0/8 |
| D · + retka atencija top-2048 (svi) | 40/32 | 128/112 | 104/96 | 16/16 |
| **D · + retka atencija + K1 oba** | 80/40 | **224/176** | 104/96 | 16/16 |

### Osnovni: početak 8k, +2048 po krugu (`results/swarm_levers.csv`)

| Mera | K1-22 Duo | K1-16 Duo | RTX PRO 6000 | Mac M5 Ultra 256 |
| --- | --- | --- | --- | --- |
| A · osnova | 40/16 | 120/40 | 104/32 | 16/8 |
| **B · softver za sve** | 40/24 | **120/80** | **88/72** | 8/16 |
| C · + K1 oba | 64/32 | 192/128 | 88/72 | 8/16 |
| C · + K1 oba, i GPU atencija 0,7 | 64/32 | **192/128** | **104/80** | 16/16 |
| D · + retka atencija + K1 oba | 88/48 | 256/192 | 128/112 | 24/24 |

### Kratki izlazi alata: +512 po krugu (`results/swarm_levers_new512.csv`)

| Mera | K1-22 Duo | K1-16 Duo | RTX PRO 6000 | Mac M5 Ultra 256 |
| --- | --- | --- | --- | --- |
| A · osnova | 128/24 | 288/64 | 176/56 | 120/24 |
| **B · softver za sve** | 128/56 | **288/192** | **256/176** | 104/64 |
| C · + K1 oba (bez promene) | 128/56 | 288/192 | 256/176 | 104/64 |

## 5. Nalazi

1. **Ranija tvrdnja „2× više agenata od RTX PRO 6000 na dugom kontekstu" važi samo ako GPU
   radi sa KV-om u BF16.** Kada obe strane dobiju iste softverske mere (red B), odnos je
   ~1,25× (40 prema 32), a sa KV-om u NVFP4 izjednačen (40 prema 40). GPU-u FP8 KV udvostručuje
   kapacitet (22 → 44 agenta na ~78k), pa prestaje da bude ograničen memorijom.
2. **Posle toga oba uređaja udaraju u isti zid: računanje obrade ulaza.** Na 64k obrada 2048
   novih tokena traje ~146 ms na K1-16 Duo i ~169 ms na RTX PRO 6000. Oko 70% tog vremena je
   atencija novih tokena nad dugim kontekstom, a ne MoE ni rekurentni slojevi.
3. **Upravljanje sesijama ne menja rezultat.** Unapred vraćanje daje 0 dobitka. Fiksni trošak
   premeštanja (1 ms prema 5 ms) je mali prema pragu od 1 s. Deljenje prefiksa pomaže svima.
4. **Prednost vraćaju dve hardverske poluge u računanju:** efikasniji tok podataka za atenciju
   (0,5 → 0,7) i +50% MAC jedinica. Zajedno: 88/72 prema 32/32 (~2,3–2,75×), a uz proveru
   poštenja (i GPU dobija atenciju 0,7) **88/72 prema 48/48, ~1,5–1,8×**. Na 8k: 192/128 prema
   104/80 (~1,6–1,85×).
5. **Retka atencija (ako je modeli usvoje) najviše pogoduje K1**, jer kada računanje prestane da
   bude zid, ponovo odlučuje kapacitet memorije: 224/176 prema 104/96 (~1,8–2,15×).
6. **Kada je rad ograničen dekodiranjem (kratki izlazi alata), K1 i GPU su skoro izjednačeni**
   (288/192 prema 256/176, ~1,1×). Tu odlučuje propusnost memorije (~1,6 prema ~1,4 TB/s
   efektivno), a nijedna poluga iz reda C ne pomaže.
7. **MTP po meri „prvi token" izgleda štetno** (104 prema 120 na 8k), a po meri celog kruga
   pomaže najviše od svih softverskih mera (40 → 64). Agenti brže završavaju generisanje, pa se
   brže vraćaju sa novim ulazom i opterećuju obradu ulaza. Glavna mera mora da ima obe granice
   (dopuna Q-010).

## 6. Šta to znači za arhitekturu (predlog P-003 u DECISIONS.md)

- **Površinu trošiti na obradu ulaza, a ne na upravljanje sesijama.** Kandidati: +50% MAC
  jedinica u K1-16 (gruba procena: +96 mm² u modelu površine za 22 nm, ~+40 mm² na 16 nm, jer
  K1-16 ima ~2,5× gustinu) i tok podataka za atenciju sa ciljem efikasnosti ~0,7 (Q-012).
- **Upravljač sesija zadržati, ali skromno:** deskriptori sesija, tabele KV stranica sa brojačem
  referenci i kopiranjem pri upisu, DMA sa formatima (MXFP4 težine, FP8/NVFP4 KV, FP16 stanje).
  To su uslovi da softverske mere (deljenje prefiksa, MTP sa odloženim upisom, NVFP4 KV) rade
  bez posebnih jezgara, ali ne i izvor prednosti.
- **Jeftina stavka koju vredi dodati:** DMA koji sakuplja izabrane KV stranice (retka atencija,
  Q-011).
- **Stohastičko zaokruživanje stanja: ne unapred.** Proveri u `step1/state_precision.py`
  (formati `fp16_sr`, `bf16_sr`): u sintetičkom testu povećava grešku ~1,3–1,4× na svim modelima
  (`step1/STATE_PRECISION.md`). Odluka posle merenja na pravom modelu.
- **Šta ne raditi:** držanje stanja svih agenata u SRAM-u (ne staje) i šifrovanje po sesiji
  pre nego što kupci to zatraže (površina i energija bez dokazane vrednosti).

## 7. Ograničenja

- Efikasnosti (0,5; 0,7; 0,3 za atenciju u dekodiranju) i MTP prihvatanje (2,5 od 3) su
  pretpostavke. Nemotron 3.5 meri ~4 prihvaćena tokena na 5–7 predloga, ali za drugi model.
- Simulacija ne modeluje ubacivanje obrade ulaza u prolaz dekodiranja (chunked prefill), podelu
  na kartice za obradu ulaza i dekodiranje (disaggregated serving) ni tabelu stranica u hardveru
  po taktu.
- Brojevi su po kartici, ne po dolaru; TCO poređenje (`step5b`) treba ponoviti sa ovim osnovama.

## Izvori

- NVIDIA, *Nemotron 3.5 Super and Lightning* (arXiv 2610.38095): §4.5 KV i SSM keš, §5.3 deljenje prefiksa i spekulativno dekodiranje, Tabele 8, 18, 24, 25.
- ReplaySSM: https://tridao.me/blog/2026/replayssm/ i https://developer.nvidia.com/blog/replayssm-rethinking-state-storage-for-faster-hybrid-model-decoding/
- vLLM `mamba_utils` (spekulativno dekodiranje za hibride): https://docs.vllm.ai/en/stable/api/vllm/v1/worker/mamba_utils/
- Qwen3-Next MTP u ATOM-u: https://github.com/ROCm/ATOM/pull/239
- DeepSeek-V3.2, DSA: https://arxiv.org/abs/2512.02556 ; TensorRT-LLM tech blog 15.
