# P-009 — Politika verzija Xcry ISA i profila polja (predlog, 12. dec 2026)

Status: **predlog, nije zamrznuto.** Prati Q-025 (`isa/Q025_AOT_JIT.md`): pravilo „AOT do nivoa polja,
JIT do nivoa čipa“ važi samo ako se zna šta se u polju ne sme menjati. Ovaj dokument to određuje.
Uzor su RISC-V profili (RVA20, RVA22, RVA23) i način na koji NVIDIA razdvaja virtuelni skup instrukcija
(PTX) od mašinskog koda.

## 1. Problem

Danas je Xcry u nacrtu 0.3.9 i menja se iz nedelje u nedelju (`CHANGES_v0.3.*.md`). Tako i treba dok
nema silicijuma. Ali kad prvi čip izađe, svaka buduća promena polja lomi tela jezgara (kernels) koja su
kupci već dobili u paketima modela. Potrebna su dva odgovora:

1. Šta se posle zamrzavanja nikad ne menja u okviru jedne glavne verzije?
2. Kako se dodaje nešto novo, a da stari kod i dalje radi?

## 2. Dva sloja: ISA i profil polja

Telo jezgra prevedeno unapred ne zavisi samo od instrukcija, nego i od parametara polja: koliko SRAM-a
ima, koliko banaka, kolika je matrica niza. Zato se verzioniše dvoje.

**ISA (Xcry):** kodovi instrukcija, njihovo značenje, formati podataka, CSR adrese, format deskriptora,
pravila redosleda i vidljivosti (DMA, NOC, DMA.NET, K1-link).

**Profil polja (tile profile):** parametri od kojih zavisi raspored unutar polja. Za rev D to je profil **T1**:

| Parametar | T1 (rev D, D-48 i D-64) |
| --- | --- |
| sistolički nizovi (MX0, MX1) | 2 × 64 × 64 |
| akumulatori po nizu | acc0, acc1, 256 × 64 × FP32 |
| SRAM polja | 2,5 MB, 32 banke po 80 KB, preplitanje 64 B |
| vektorski registri | v0–v31, po 64 × FP32 (broj traka VPU je vreme, ne profil) |
| deskriptori tenzora | td0–td7 |
| semafori | 32 po polju (sem0 nulti) |
| osnovno jezgro | RV32IMF, 32 x i 32 f registra |
| težine u nizu | do 128 redova (FP4 × 2, D-011 / D-014) |

Broj polja, broj čipova, mreža čipa i memorija (LPDDR5X) **nisu** deo profila. Njih rešava JIT deo pri
učitavanju (Q-025). Zato D-48 i D-64 imaju isti profil T1, iako se razlikuju po broju polja.

## 3. Pravila

**P1. Brojevi verzija.** `GLAVNA.SPOREDNA` (MAJOR.MINOR). Sve verzije 0.x su nacrti i mogu se menjati bez
ograničenja, uz zapis u `CHANGES_v*.md`, kao i do sada.

**P2. Zamrzavanje.** Xcry **1.0** i profil **T1** se zamrzavaju pri zamrzavanju RTL-a za prvi čip D-48
(pre prve proizvodnje). Za FPGA i MPW test čip koristi se kandidat 0.9: od tada se samo ispravljaju greške.

**P3. Šta je zamrznuto u okviru glavne verzije 1.x:**
- kodovi i značenje svih instrukcija iz 1.0;
- numerički rezultati, **bit po bit**, uključujući zaokruživanje u FP8/FP4/MXFP4, epilog i konverzije
  (xcrysim je referentni model);
- CSR adrese i polja u njima, format deskriptora, pravila redosleda i vidljivosti;
- ponašanje nepoznatih instrukcija (P6).

**P4. Šta nije deo ISA i sme se menjati bilo kad:** trajanja instrukcija i ostali brojevi iz `timing` u
`xcry.yaml`, broj polja i čipova, frekvencija, brojači performansi (osim njihovih adresa). Iz toga sledi
pravilo za kompajler i ručno pisan kod: **kod koji je ispravan samo zbog vremena nije ispravan.**
Ispravnost sme da zavisi samo od semafora, barijera i FENCE-a. Detektor trka u xcrysim-u (`HazardError`)
već proverava baš to.

**P5. Nove instrukcije samo kao imenovana opciona proširenja.** U okviru 1.x ništa se ne menja i ništa
se ne uklanja; dodaje se samo kroz proširenja sa imenom, po uzoru na RISC-V (npr. `Xcry_Zsparse` za
sakupljanje retke atencije, `Xcry_Zlexi` za kodiranje eksponenata). Svako proširenje ima svoj bit za
otkrivanje (P7). Novi kodovi idu u neiskorišćene kombinacije `funct3`/`op` u custom-0..2, a kad se
popune, u custom-3, koji ostaje rezervisan za to.

**P6. Nepoznata instrukcija uvek izaziva izuzetak (ILLEGAL).** Svaka neiskorišćena kombinacija u
custom-0..3 na svakoj reviziji mora da izazove izuzetak, a ne da tiho uradi nešto. Tako stari čip koji
dobije kod sa novim proširenjem prijavljuje grešku, umesto da da pogrešan rezultat.

**P7. Otkrivanje mogućnosti preko CSR-a** (novo, za uvođenje u 0.4):
- `xcry_isa` (0x7CC, samo za čitanje): `[7:0]` sporedna verzija, `[15:8]` glavna verzija,
  `[31:16]` bitovi opcionih proširenja.
- `xcry_tprof` (0x7CD, samo za čitanje): oznaka profila polja (T1 = 1).

Proveru radi **drajver pri učitavanju paketa**, ne jezgro pri svakom pozivu. Paket modela navodi koju
glavnu verziju, profil i proširenja traži. Ako čip to nema, drajver bira drugo prevedeno telo ili
prevodi iz posrednog oblika (Q-025). U radu nema nikakve provere ni troška.

**P8. Zastarevanje (deprecation).** Instrukcija označena kao zastarela i dalje radi do kraja glavne
verzije. Uklanja se samo u novoj glavnoj verziji (2.0), uz najavu u verziji pre nje.

**P9. Novi profil polja.** Ako serverska generacija promeni polje (npr. veći SRAM ili drugačiji niz), to je
nov profil (T2), ne nova verzija ISA. Ista ISA 1.x, ali tela jezgara za T1 ne važe na T2: drajver ih
prevodi iz posrednog oblika, a za poznate profile paket nosi unapred prevedena tela (Q-025, „debeo
paket“). Novi profil se uvodi samo kad dobitak opravdava taj trošak, a promene se, kad god je moguće,
skupljaju u jedan novi profil po generaciji.

**P10. Test usklađenosti.** Skup testova (danas `isa/tests`, 107 testova u 0.3.9) postaje test
usklađenosti (conformance suite) za 1.0. Svaka revizija čipa mora da ga prođe bit po bit u odnosu na
xcrysim, pre nego što dobije oznaku „Xcry 1.x, T1“.

## 4. Šta se dobija

- Telo jezgra prevedeno jednom za Xcry 1.x / T1 radi na svakom čipu sa tim oznakama: D-48, D-64, kartica
  Duo, Quad, budući čipovi sa istim poljem. To je temelj obećanja kupcu iz Q-025.
- Nove mogućnosti se dodaju bez lomljenja starog koda, a stari čip na nov kod odgovara greškom, ne
  pogrešnim rezultatom.
- Bitna tačnost rezultata omogućava da se AOT i JIT put uporede direktno (Q-025, korak 3), da podrška
  ponovi rezultat kupca i, kasnije, sertifikaciju orbitalne linije.

## 5. Šta košta

- Posle 1.0 ISA se teže menja: greške u dizajnu se popravljaju proširenjima, ne izmenama.
  Zato zamrzavanje treba da dođe tek posle FPGA i MPW provere (P2), a ne ranije.
- Bitna tačnost ograničava buduće izvedbe: drugačije stablo sabiranja u akumulatoru, koje bi dalo
  drugačije zaokruživanje, nije dozvoljeno u okviru 1.x.
- Dva nova CSR-a i drajver koji proverava paket: mali posao, ali mora da uđe u 0.4.

## 6. Sledeći koraci

1. **Urađeno u 0.4.0:** `xcry_isa` (0x7CC) i `xcry_tprof` (0x7CD) u `xcry.yaml` i xcrysim-u, samo za čitanje
   (`isa/tests/test_v040.py`).
2. **Urađeno u 0.4.0:** profil T1 kao odeljak `tile_profile` u `xcry.yaml`; test proverava da se slaže sa
   simulatorom, a referenca (`XCRY_REFERENCA.md`) ga prikazuje.
3. **Urađeno u 0.4.0:** svaka nedodeljena reč u custom-0..3 (390 slobodnih kodova u korišćenim klasama i
   22 prazne klase, ceo custom-3) izaziva ILLEGAL u dekoderu i, pokrenuta kroz `.insn`, u simulatoru.
   Otvoreno: da li nenulti bitovi u poljima koja instrukcija ne koristi (npr. rs1 kod SEM.SIGNAL) treba da
   budu ILLEGAL ili se zanemaruju; dekoder ih danas zanemaruje. Odlučiti pre 1.0, zajedno sa RTL dekoderom.
4. U format paketa (31g, Q-025) upisati glavnu verziju, profil i tražena proširenja.
5. Odluku o P-009 doneti zajedno sa Q-025.
6. **Urađeno u 0.4.3:** prva tri imenovana proširenja dobila su bitove i ušla u reviziju E
   (K1-14rE-96): `Xcry_Zsparse` (bit 0), `Xcry_Zdgate` (bit 1), `Xcry_Zdelta` (bit 2, traži `Xcry_Zdgate`).
   Odeljak `extensions` u `xcry.yaml` je od sada registar imena i bitova, a novi odeljak `revisions` kaže
   koja proširenja ima koji čip; `xcry_isa` čipa nosi samo bitove svoje revizije (rev D: 0x00000004,
   rev E: 0x00070004). Instrukcija proširenja koje revizija nema izaziva ILLEGAL (P6), što xcrysim
   proverava (`Chip(rev="D")` je podrazumevan; `isa/tests/test_v043.py`). Detalji: `CHANGES_v0.4.3.md`.

## 7. Proširenja koja nisu u reviziji E (i Zkvrot, koji je ušao u 0.4.4)

- **`Xcry_Zsnap` nije hardversko proširenje i ne dobija bit.** Snimak i vraćanje stanja agenta (stanje
  STU i KV keš) već rade postojeće instrukcije: `STU.ST` i `DMA.2D` upisuju stanje u DRAM, a `STU.LD`
  ili `DMA.2D` ga vraćaju. Zsnap je zato konvencija izvršnog okruženja (runtime): format zapisa snimka,
  redosled (`FENCE.ACC` pre snimka) i provera verzije (`xcry_isa`, `xcry_tprof`) pri vraćanju. Bit bi
  dobio tek kad bi hardver dodao nešto što softver ne može, na primer kopiju stanja bez zaustavljanja.
- **`Xcry_Zlook`** (DMA.GATHER direktno iz memorije domaćina) i **`Xcry_Zmask`** (`mask = 3` u MXn.CFG,
  maska po blokovima) ostaju rezervisana imena za drugu generaciju; isto važi za **nivo 2 `Xcry_Zdelta`**
  (STU.ROT, STU.GDN.R). Ni jedno od njih nema dodeljen kod ni bit, pa je svaka takva reč i dalje ILLEGAL.
- **`Xcry_Zkvrot`** (P-012) je u 0.4.3 bio samo predlog. **Urađeno u 0.4.4:** na Uroševu odluku od 17. dec 2026
  ušao je u reviziju E kao četvrto proširenje (bit 3, instrukcija `DMA.ROPE`); `xcry_isa` revizije E je sada
  0x000F0004. Detalji: `CHANGES_v0.4.4.md`. U 0.4.5 proširenje je dobilo i `DMA.ROPE2` (rotirani i
  sirovi ključevi u istom prolazu iz LPDDR5X), bez novog bita: `CHANGES_v0.4.5.md`.
