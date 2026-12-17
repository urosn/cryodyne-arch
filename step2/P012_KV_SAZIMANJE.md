# P-012 — Sažimanje KV keša opštim primitivama

Datum: 13. dec 2026. Status: predlog, nije zamrznuto. Odluka u `DECISIONS.md` (P-012), otvoreno pitanje Q-027.

> **17. dec 2026:** Uroš je odlučio da Xcry_Zkvrot uđe u reviziju E (Xcry 0.4.4, bit 3, `DMA.ROPE`; `isa/CHANGES_v0.4.4.md`).

## Povod

Rad *Fixed Memory, Long Context: Semantic Gravity Fields for Unmodified Language Models* (C. Siemens, SemGrav Inc.,
arXiv 2612.17084, metoda u postupku patentiranja) menja KV keš globalnih slojeva atencije poljem fiksne veličine:
starije stavke se spajaju u težinske centroide umesto da se izbacuju, ključevi se čuvaju bez rotacione pozicije (RoPE),
a pozicije se preslikavaju u fiksni opseg.

**Provereno (izvor: rad, autorove brojke, bez nezavisne provere i bez objavljenog koda):**
- Gemma 4 E2B: stalno stanje ~18,4–18,6 MB od 4K do 4M tokena; pun KV keš 810 MB na 128K i 25,8 GB na 4M;
- RULER: 87,1 (SGF) prema 72,5 (pun KV) na 128K; 86,3 na 1M i 82,4 na 4M, bez treniranja;
- brzina ~51–53 tok/s prema ~131 tok/s za pun KV na 128K; veliki deo posla na procesoru;
- testirano samo na modelima 1–2B; nema ablacija ni poređenja sa CaM, KVMerger, D2O, AsymKV, KVSlimmer na istoj memoriji.

Zaključak za čip: ne vezivati ISA za SGF, nego proveriti da Xcry ima primitive koje traži **cela porodica**
metoda spajanja (SGF, CaM, KVMerger, D2O ...). Konkretni mehanizmi SGF-a (preslikavanje pozicija, „orbitalna“ memorija)
su softver i ne ulaze u silicijum.

## Šta metoda traži i šta Xcry 0.4.0 već ima

| Potreba | Xcry 0.4.0 | Provera |
| --- | --- | --- |
| Izbor i povratak stavki polja koje nisu uzastopne | `DMA.GATHER`, `DMA.SCATTER` (tabela pomeraja) | `test_gather_weighted_merge_scatter` |
| Težinsko spajanje (m_a·k_a + m_b·k_b) / (m_a + m_b) | VPU: `VLD`, `VMUL.F`, `VFMA.F`, `VST`; masa je skalar (`fdiv.s`) | isti test |
| Izbor stavke za spajanje (novi ključ prema svim stavkama) | isti oblik kao Q·Kᵀ za jedan upit: niz ili VPU, pa `VREDARGMAX` | postojeći testovi atencije i `VREDARGMAX` |
| Pristrasnost po stavci, log(masa) | red `bias` (1 × N) u epilogu `MXn.ST`, pre online softmax-a | `test_mass_bias_equals_unmerged_duplicates` |
| RoPE u trenutku čitanja | nema posebne putanje; radi na VPU-u (raspored rotate-half, `VLD` sa pomerajem elementa) | `test_rope_at_read_*` |

Test pristrasnosti proverava jedno korisno svojstvo: stavka koja predstavlja m istovetnih ključeva, sa pristrasnošću
log(m), daje **tačno** iste težine atencije kao m nespojenih ključeva. Zato je red `bias` prava primitiva za celu
porodicu metoda, a ne samo za SGF.

## Cena RoPE-a na VPU-u

**Izračunato (xcrysim, vremenski model 0.4.0 je procena, nije iz RTL-a), d = 128, jedno polje:**

| Slučaj | Taktova po ključu |
| --- | --- |
| ista pozicija za ceo blok (cos/sin u registrima) | 17 |
| posebna pozicija po ključu (cos/sin čitani po ključu) | 22 |

> **Ispravka (13. dec 2026, Q-027):** procena ispod poredi cenu RoPE-a sa granicom DRAM-a izračunatom za ~18,5 MB
> stanja iz rada (BF16, svi slojevi), pa zaključak „nije usko grlo“ ne važi. Merenje celog koraka u
> `Q027_POLJE_DEKODIRANJE.md` pokazuje da je odnos po stavci ~4 : 1 (RoPE na VPU-u ~22 takta, čitanje FP8 stavke
> ~5 taktova), bez obzira na broj slojeva i KV glava: kad se pozicije menjaju pojedinačno, globalni sloj je ~4 puta
> sporiji bez Xcry_Zkvrot-a. Tekst ispod ostaje radi istorije.

**Procena za polje od ~1.071 stavke** (veličina okvira iz rada za Gemma 4 E2B; dimenzije glave i broj KV glava
globalnih slojeva treba proveriti na pravom modelu):
- d = 128: ~23.600 taktova ≈ 26 µs na 0,9 GHz po (sloj, KV glava) po tokenu; d = 256: ~2 puta više;
- čip D-48 (24 polja) ima ~915 hiljada takvih rotacija u sekundi (d = 128) ako VPU ne radi ništa drugo;
- model sa 3 globalna sloja i 1 KV glavom (d = 128): ~305 hiljada tokena/s za ceo čip — daleko iznad granice
  koju postavlja čitanje polja iz DRAM-a (ispod), pa RoPE na VPU-u **nije** usko grlo;
- model sa 3 sloja, 4 KV glave i d = 256: ~38 hiljada tokena/s, isti red kao granica DRAM-a. Tada RoPE na VPU-u
  postaje usko grlo i takmiči se sa rekurencijom u generisanju (P-011, VPU paralelno sa nizovima).

Ako se pozicije stavaka ne menjaju svaka posebno u svakom koraku (ceo okvir se pomera ravnomerno), može se rotirati
upit umesto svih ključeva, pa cena skoro nestaje. Iz rada se ne vidi koji je slučaj (Q-027).

## Granica propusnosti za fiksno stanje

**Izračunato iz brojki rada (samo čitanje stanja; težine se dele grupisanjem i nisu uračunate):**
D-48 ima 1024 bita × 8533 MT/s ≈ 1,09 TB/s.
- polje od 18,5 MB po tokenu: ~59 hiljada tokena/s, ~1.180 agenata pri 50 tok/s;
- pun KV keš na 128K (810 MB po tokenu): ~1.350 tokena/s, ~27 agenata pri 50 tok/s.

Stanje polja (18,5 MB) je istog reda kao stanje hibridnog agenta iz P-003 (~36 MB, Qwen3-Next, FP16). **Procena:**
ako se metode spajanja potvrde, ekonomija „fiksno stanje po agentu“, za koju je K1 projektovan, važi i za nepromenjene
transformer modele, ne samo za hibride.

## Predlog

1. Jezgro ISA-e se ne menja: gather/scatter, `bias` u epilogu i VPU pokrivaju porodicu metoda spajanja.
2. Opciono proširenje **Xcry_Zkvrot** (rezervisano ime, bit u `extensions` iz P-009 se ne dodeljuje dok se ne odluči):
   rotacija ključeva u DMA prenosu, pored postojeće konverzije formata — red pozicija po bloku, sin/cos tabela ili mala
   CORDIC jedinica. Ugrađuje se samo ako merenje na pravom modelu pokaže slučaj „više KV glava, d = 256, pozicija po
   ključu“ i ako VPU tada usporava rekurenciju.
3. Izbor stavki za spajanje, „orbitalna“ memorija i vraćanje zapisa ostaju softver (jezgro polja, domaćin iz P-008).
4. Pre bilo kakve hardverske putanje vezane za ovu porodicu metoda: pregled patentne prijave SemGrav-a i ranijih radova
   (CaM, KVMerger, D2O). Opšte primitive iz tačke 1 su uobičajene u akceleratorima i ne zavise od SGF-a.

## Sledeći koraci (Q-027)

- Dimenzije globalnih slojeva Gemma 4 E2B (broj KV glava, dimenzija glave) i da li se pozicije stavaka menjaju
  pojedinačno u svakom koraku — iz koda, kad bude objavljen, ili iz srodne metode bez patenta (KVMerger).
- U xcrysim-u: ceo korak dekodiranja jednog globalnog sloja nad poljem (gather, skorovi, OSM sa `bias`, spajanje,
  RoPE) za 1, 48 i 256 agenata; udeo VPU-a prema rekurenciji (P-011).
- U `step2/swarm_sim.py`: scenario „transformer sa poljem fiksne veličine“ pored hibrida.
