# Q-027 — Korak dekodiranja globalnog sloja nad poljem fiksne veličine

Datum: 13. dec 2026. Odgovara na tačku (2) pitanja Q-027 i ispravlja procenu cene RoPE-a iz `P012_KV_SAZIMANJE.md`.
Program: `isa/examples/field_decode.py`; testovi: `isa/tests/test_field_decode.py`; brojke: `results/q027_polje.json`.

## Šta je mereno

Jedan korak dekodiranja jednog globalnog sloja atencije, za jednog agenta i jednu KV glavu, u xcrysim-u (vremenski
model Xcry 0.4.0, procena iz `xcry.yaml`, nije iz RTL-a). Parametri:

- polje od N = 1024 stavke (16 komada po 64; okvir iz rada ima ~1.071 poziciju), d = 128, G = 8 upitnih glava (GQA);
- ključevi i vrednosti polja u FP8 u LPDDR5X, 256 B po stavci (K + V); masa i pozicija stavke u SRAM-u polja;
- sin/cos tabela za svih 1.072 pozicije u SRAM-u svakog polja (2 x 137 KB, BF16), da ne opterećuje LPDDR5X;
- tok po komadu: DMA K i V (dvostruki bafer) → [RoPE ključeva] → MX0: S = Q·Kᵀ, epilog skala + bias = log(masa) +
  online softmax → MX1: O = O·α + P·V; na kraju O / l u BF16, pa spajanje novog tokena u najsličniju stavku
  (argmax sličnosti, `DMA.GATHER` reda, težinska sredina na VPU-u, `DMA.SCATTER` nazad, masa + 1);
- izlaz i spajanje se u svakom pokretanju porede sa NumPy referencom (sve varijante prolaze, greška ≤ 1,4·10⁻³).

Agenti istog polja idu jedan za drugim, bez preklapanja kraja jednog i početka drugog. To je pesimistično za fiksni deo
(~300–600 taktova po koraku), a ne menja odnos među varijantama.

| Varijanta | Šta radi |
| --- | --- |
| V0 | samo atencija nad poljem sa bias = log(masa); bez spajanja i bez RoPE-a ključeva (donja granica) |
| V1 | + spajanje; ključevi već rotirani (pozicije se ne menjaju pojedinačno); sličnost novog ključa računa MX0 nad istim težinama (dodatni red, bez LDW) |
| V2 | + RoPE ključeva na VPU-u, pozicija po ključu (cos/sin kroz `DMA.GATHER` iz SRAM tabele); sličnost na MX0 nad sirovim ključevima (dodatni par LDW) |
| V2Z | V2 sa RoPE-om u DMA (Xcry_Zkvrot): sirovi ključ stiže jednom, DMA ga upisuje i u bafer rotiranih (ovde kopija SRAM → SRAM); sama rotacija se ne modeluje, pa je ovo **gornja granica** cene Zkvrot-a |
| V3 | RoPE i sličnost, oboje na VPU-u (naivno) |

## Rezultati

**Izmereno u xcrysim-u, model zagušenja mreže i LPDDR5X (`noc_model: mesh`), taktova po koraku jednog agenta po polju:**

| var. | 1 agent | 48 (24 x 2) | 264 (24 x 11) | taktova po stavci, 264 | koraka/s za čip, 264 |
| --- | --- | --- | --- | --- | --- |
| V0 | 4.371 | 5.744 | 5.443 | 5,3 | 3,97 M |
| V1 | 4.728 | 6.190 | 5.861 | 5,7 | 3,69 M |
| V2Z | 6.745 | 7.023 | 6.979 | 6,8 | 3,10 M |
| V2 | 23.337 | 23.638 | 23.490 | 22,9 | 0,92 M |
| V3 | 29.233 | 29.601 | — | — | — |

(264 = 24 polja x 11; za 256 agenata 8 polja ima po 10, pa je vreme isto kao za 264. Jedan agent na jednom polju dobija
celu propusnost LPDDR5X-a, zato je brži. V3 za 264 nije pokretan: odnos je isti kao za 48.)

Sa idealnom podelom propusnosti (`noc_model: ideal`, 50 B/takt po polju) rezultati su: V0 6.066, V1 6.365, V2Z 8.647,
V2 26.622, V3 32.575 taktova, isti za 1, 2 i 11 agenata po polju.

## Šta to znači

**1. Odnos se meri po stavci, ne po broju glava.** Čitanje jedne stavke (256 B) iz LPDDR5X traje oko 5 taktova po
polju. RoPE jedne stavke na VPU-u traje oko 17–20 taktova, a sa sakupljanjem cos/sin oko 22. Isti ključevi koje treba
rotirati moraju i da se pročitaju, pa je odnos ~4 : 1 **bez obzira** na broj slojeva i KV glava. Sa RoPE-om na VPU-u
(V2) globalni sloj je **4,0 puta sporiji** nego bez njega (V1) i uvek ograničen VPU-om, ne memorijom.

**Ispravka P-012:** tamo je pisalo da za 3 globalna sloja sa 1 KV glavom RoPE na VPU-u nije usko grlo. To je bilo
pogrešno postavljeno poređenje (cena RoPE-a za ~18,5 MB stanja iz rada naspram propusnosti za to isto stanje, u BF16 i
za sve slojeve). Merenje pokazuje da je RoPE na VPU-u usko grlo kad god se pozicije stavaka menjaju pojedinačno.
Sa BF16 poljem (512 B po stavci, ~10 taktova čitanja) odnos bi bio oko 2 : 1, i dalje VPU-om ograničen (procena).

**2. Sličnost za spajanje ne sme na VPU.** Na VPU-u dodaje ~6 taktova po stavci (V3 prema V2, +26 %). Na nizu je
skoro besplatna: dodatni red u istom MX0.MM (V1) ili dodatni par LDW nad sirovim ključevima (V2), što staje u vreme
čitanja iz LPDDR5X.

**3. Spajanje košta malo.** V1 je 5–8 % sporiji od V0: argmax po 16 komada, dva `DMA.GATHER`, dve težinske sredine na
VPU-u i dva `DMA.SCATTER` po koraku. Bias = log(masa) u epilogu ne košta ništa merljivo.

**4. Xcry_Zkvrot vraća korak u granice memorije.** Gornja granica (V2Z, dodatni prolaz SRAM → SRAM kroz isti DMA) je
1,19 puta V1, odnosno 3,4 puta brže od V2. Pravi Zkvrot (DMA piše sirovi i rotirani ključ u istom prolazu) bio bi
između V1 i V2Z. **Procena:** za rotaciju pri 50 B/takt po polju DMA treba ~25 parova (cos, sin) po taktu iz SRAM tabele
po poziciji, ili jedinicu koja ih računa; površinu treba proceniti u RTL-u pre odluke.

**5. Šta ovo ne meri.** Lokalne slojeve, projekcije i FFN (težine), prefill, i preklapanje uzastopnih agenata. Apsolutni
broj koraka u sekundi (3,7 M za V1) zato nije broj tokena modela: za model sa 3 globalna sloja i 4 KV glave to je ~300
hiljada tokena/s **samo za globalnu atenciju**. Bitan je odnos varijanti.

## Šta ostaje otvoreno (Q-027)

- (1) Dimenzije globalnih slojeva Gemma 4 E2B i da li se pozicije stavaka menjaju pojedinačno u svakom koraku. Ako se
  ne menjaju, važi V1 i Zkvrot nije potreban. Ako se menjaju, bez Zkvrot-a globalni slojevi su ~4 puta sporiji.
- (3) Scenario „transformer sa poljem fiksne veličine“ u `swarm_sim.py`, sa lokalnim slojevima i težinama, da se vidi
  koliki je udeo globalnih slojeva u celom tokenu.
- Procena površine Xcry_Zkvrot u RTL-u (sin/cos iz tabele naspram računanja).
