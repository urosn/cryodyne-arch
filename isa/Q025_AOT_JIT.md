# Q-025 — Granica između AOT i JIT prevođenja za K1 (otvoreno pitanje, 12. dec 2026)

Status: **otvoreno pitanje sa predlogom pravca, nije odluka.** Tiče se kompajlera `xcc` (stavka 31,
faze 31a–31i u `TASKS.md`) i formata u kome se model isporučuje kupcu. Tvrdnje o drugim firmama
su iz javnih izvora i opšteg znanja; gde nisu sasvim sigurne, to je rečeno.

Dokument ide redom kojim je pitanje nastalo: prvo zašto statičko raspoređivanje (VLIW) ima dobit i
zašto ga RISC-V nije usvojio; zatim odnos JIT i AOT prevođenja; zatim kako se VLIW i JIT kombinuju;
na kraju šta to znači za K1.

---

## 1. VLIW i RISC-V

### 1.1 Šta VLIW radi

Savremeno serversko jezgro (Zen, Neoverse, Xeon) izvršava instrukcije van redosleda (out-of-order
execution): u hodu posmatra stotine narednih instrukcija, otkriva koje su nezavisne i pokreće ih
paralelno; kad jedna čeka memoriju, radi druge. Za to mu treba mnogo hardvera koji sam ništa ne
računa: preimenovanje registara (register renaming), bafer za preuređivanje (reorder buffer),
raspoređivači (schedulers).

VLIW (Very Long Instruction Word) taj posao prebacuje na kompajler. Kompajler unapred pakuje
nezavisne operacije u jednu dugačku instrukciju, na primer:

```
{ sabiranje | množenje | učitavanje iz memorije | grananje }
```

a procesor ih samo izvrši zajedno. Gde kompajler nije našao dovoljno posla, ubacuje prazne operacije (NOP).

**Dobit:** jednostavnije, manje i štedljivije jezgro; za istu površinu i struju više računskih jedinica;
predvidljivo trajanje svakog dela koda.

### 1.2 Gde VLIW gubi

Kompajler ne zna ono što se dešava tek u radu. Učitavanje traje 4 takta ako je podatak u kešu, a ~300
ako nije; kompajler mora da pretpostavi jedno. Ako pogreši, ceo VLIW procesor stoji, jer ne ume sam da
preuredi posao. Isto je sa grananjima čiji ishod zavisi od podataka. Obični serverski programi (baze,
veb serveri, interpreteri) puni su takvih neizvesnosti, pa VLIW na njima retko dostiže teorijski vrh.

Dva dodatna problema:
- **Veličina koda:** NOP-ovi naduvavaju program i troše instrukcijski keš.
- **Kompatibilnost između generacija:** širina paketa je deo skupa instrukcija. Nova generacija sa više
  jedinica ne koristi ih u starim programima dok se oni ne prevedu ponovo.

Najpoznatiji neuspeh: Intel Itanium (EPIC, varijanta VLIW-a), koji nije potisnuo x86 i ugašen je.
U Rusiji je VLIW put izabrao MCST (Elbrus, arhitektura e2k): pun suverenitet nad jezikom i jezgrima,
ali slabiji rezultati na opštem kodu i x86 programi preko binarnog prevodioca.

### 1.3 Gde je VLIW pobedio

Svuda gde je kod predvidljiv (petlje nad nizovima, obrada signala, množenje matrica):
- procesori za obradu signala: Texas Instruments C6000, Qualcomm Hexagon;
- AI akceleratori: jezgro Google TPU-a izvršava VLIW instrukcije; Habana Gaudi ima VLIW jezgra za tenzore;
- stari GPU-ovi: AMD TeraScale (VLIW5/VLIW4), napušten oko 2012. u korist GCN-a jer kod nije bio dovoljno pravilan.

Ukratko: VLIW je izgubio u procesorima opšte namene, a pobedio u akceleratorima.

### 1.4 Zašto RISC-V nije VLIW

1. **RISC-V je jezik nezavisan od izvedbe.** Isti binarni program treba da radi na malom jezgru u
   mikrokontroleru i na širokom serverskom jezgru. VLIW bi u jezik ugradio broj jedinica konkretne mašine.
2. **Za opštu namenu dinamičko raspoređivanje se pokazalo boljim.** Tranzistori su postali jeftini, pa se
   isplati hardver koji se prilagođava u hodu. Autori RISC-V-a dolaze iz RISC tradicije (Patterson):
   jednostavan jezik, pametna izvedba.
3. **Za paralelizam podataka RISC-V ima vektore.** RVV je nezavisan od dužine vektora (vector-length
   agnostic): isti program radi na vektorima od 128 i od 1024 bita bez ponovnog prevođenja. Time dobija
   glavnu prednost VLIW-a za pravilne petlje, bez problema kompatibilnosti.
4. **Prostor za proširenja.** Statičko raspoređivanje može da živi u proširenju ili koprocesoru, a
   upravljanje ostaje na standardnom RISC-V jezgru. Srednje rešenje je Snitch (PULP, korišćen u rev B):
   instrukcija `FREP` i stream registri (stream semantic registers) puštaju celobrojno jezgro i FPU da
   rade paralelno, bez menjanja jezika.

**K1 je upravo ovaj četvrti slučaj.** Xcry je RISC-V; statičko raspoređivanje je u proširenjima i u
kompajleru, koji raspoređuje SRAM banke, sinhronizuje jedinice semaforima i deli model po poljima
(`DECISIONS.md`, „Veći deo posla prelazi sa hardvera na kompajler“). Filozofija je VLIW-ovska („kompajler
zna unapred“), i radi jer je izvršavanje modela predvidljivo.

---

## 2. JIT i AOT

Analogija je bliska:

| | Jezgro van redosleda | VLIW |
| --- | --- | --- |
| Odgovara mu | JIT (just-in-time) prevođenje | AOT (ahead-of-time) prevođenje |
| Kada odlučuje | u radu, sa stvarnim podacima | pre pokretanja, na osnovu pretpostavki |
| Šta zna | stvarni promašaji keša, stvarna grananja | samo ono što se vidi u kodu |

Srednji put kod kompajlera je optimizacija vođena profilom (profile-guided optimization, PGO): program se
jednom pusti, izmeri se ponašanje, pa se AOT ponovi sa tim znanjem. Itanium je pokušao nešto slično u
hardveru (nagoveštaji za spekulaciju i predikaciju koje upisuje kompajler); pomoglo je, ali nedovoljno.

**Gde analogija puca:**
- **Cena:** JIT plaća vremenom, i kad se vrući kod prevede, trošak nestaje. Jezgro van redosleda plaća
  tranzistorima i strujom u svakom taktu, zauvek.
- **Vidokrug:** JIT vidi ceo program sekundama i može da radi krupne izmene (ubacivanje funkcija na mesto
  poziva, prestrukturiranje petlji, ponovno prevođenje). Jezgro van redosleda vidi prozor od nekoliko
  stotina instrukcija i može samo da preuredi redosled.

---

## 3. VLIW i JIT zajedno: zašto se kombinuju

### 3.1 Primeri u silicijumu

- **Transmeta Crusoe:** VLIW jezgro, a softver za prevođenje (Code Morphing Software) u hodu je prevodio
  x86 u VLIW i optimizovao vruće delove.
- **NVIDIA Denver** (Tegra): ARM kod se u hodu prevodio i optimizovao u interni format širokog jezgra.
- **Elbrus:** binarni prevodilac za x86 je JIT koji gađa VLIW.

Nijedan nije pobedio klasično jezgro van redosleda na opštem kodu, ali su pokazali da JIT nadoknađuje
deo onoga što statičkom VLIW-u nedostaje.

### 3.2 Glavna pouka: JIT rešava problem kompatibilnosti VLIW-a

Najveća slabost VLIW-a (tačka 1.2) je što je širina mašine ugrađena u kod. Rešenje je da se kupcu ne
isporučuje mašinski kod, nego posredni oblik koji se prevodi za konkretnu mašinu pri učitavanju.

| Primer | Šta se isporučuje | Ishod |
| --- | --- | --- |
| **NVIDIA CUDA** | mašinski kod (SASS) za poznate generacije **i** virtuelni skup instrukcija PTX; drajver iz PTX-a prevodi za nov GPU | isti program radi kroz više generacija; jedan od razloga čvrstine CUDA ekosistema |
| **AMD ROCm** | dugo kod za tačno određen čip (gfx90a, gfx942…) | biblioteke nose verziju za svaki čip, nov GPU često ne radi dok se sve ne prevede; koliko znamo, AMD je zato uveo „generičke“ ciljeve u LLVM-u |
| **Google TPU (XLA)** | grafikon operacija (StableHLO), prevodi se pri pokretanju za konkretnu generaciju | isti model na više generacija TPU-a; najbliži primer nama, jer je TPU takođe statički raspoređen |
| **Android (ART)** | posredni bajtkod; telefon prevodi kombinacijom JIT-a i AOT-a vođenog profilom | iste aplikacije na vrlo različitim procesorima |
| **Apple Bitcode** | LLVM bitcode, da App Store može da ponovo prevodi | napušteno u Xcode 14 (2022): ponovna prevođenja su retko donosila dovoljno da opravdaju složenost |

Pouka iz Itaniuma i Apple-a zajedno: posredni oblik se isplati **samo ako se hardver stvarno menja na
način koji lomi stari kod**. Za K1 taj uslov važi: već u rev D postoje D-48 (24 polja) i D-64 (32 polja), a
serverska generacija (14/16 nm) biće drugačija.

---

## 4. Šta to znači za K1

### 4.1 Problem

Ako `xcc` pravi kod vezan za tačan broj polja, raspored banaka i veze čip–čip, svaki model mora ponovo
da se prevodi za svaku reviziju i svaki proizvod (Duo, Quad, serverski čvor). To je put Itaniuma i ranog ROCm-a.

### 4.2 Predlog pravca: AOT do nivoa polja, JIT do nivoa čipa

Polje (tile) je isto u varijantama D-48 i D-64 ciljne arhitekture rev D (`K1_REVD_22.md`); menja se broj
polja, mreža čipa i broj čipova (Duo, Quad, serverski čvor). Da polje ostane isto i u serverskoj generaciji,
obezbeđuje politika verzija Xcry ISA (P-009, `isa/XCRY_VERZIJE.md`). Prirodna granica je zato:

| Faza `xcc` | Zavisi od broja polja / čipa? | Gde se radi |
| --- | --- | --- |
| 31a front end (PyTorch → MLIR) | ne | AOT |
| 31e biblioteka jezgara (gemm, attn_gqa, gdn_prefill, hilo, MoE) — telo jezgra za jedno polje | ne, ako se ISA polja ne menja | AOT |
| 31f preciznost (FP8/FP4, hi/lo, skale) | ne | AOT |
| 31i automatsko podešavanje po jezgru | ne (po polju) | AOT, rezultat ide u paket |
| 31b podela grafika po poljima | **da** | JIT pri učitavanju |
| 31c plan memorije (SRAM po polju, raspored u LPDDR5X) | delimično (banke po polju su iste, raspored u DRAM-u zavisi od čipa) | JIT pri učitavanju |
| 31d zajednički raspoređivač (DMA, dvostruki baferi, semafori među poljima) | **da** | JIT pri učitavanju |
| 31g emisija koda za ceo čip | **da** | JIT pri učitavanju |
| podela među čipovima (PP/EP, K1-link) | **da** | JIT pri učitavanju |

Ukratko: AOT deo zna kako radi jedno polje; JIT deo zna koliko polja i čipova ima konkretan uređaj.

### 4.3 Paket modela („debeo paket“, po uzoru na CUDA)

1. **Potpuno preveden kod za sve poznate revizije** (D-48, D-64…): na poznatom čipu nema nikakvog gubitka.
2. **Posredni oblik:** grafikon jezgara za polje, veličine tenzora, rezultati podešavanja (31i). Iz njega
   drajver prevodi za reviziju koja još ne postoji.
3. **Korpe opterećenja:** unapred prevedene varijante za, recimo, 32 / 64 / 128 / 256 aktivnih agenata.
   Drajver bira između njih umesto da prevodi u hodu (tako radi i vLLM sa CUDA grafovima za fiksne veličine batch-a).

JIT deo služi za prenos na novu reviziju, ne za stalno preraspoređivanje.

### 4.4 Rizici

1. **Vreme prevođenja pri učitavanju.** Raspoređivanje polja i banaka je težak problem. Na slabom domaćinu
   (RISC-V iz P-008) učitavanje može trajati sekunde ili minute. Prihvatljivo za model koji radi danima;
   rešenje je keš prevedenih verzija na disku (kao keš kod CUDA-e).
2. **Gubitak performansi:** brz raspoređivač u drajveru biće nešto lošiji od temeljnog AOT-a. Procena:
   nekoliko procenata; treba izmeriti na xcrysim-u (prevesti isti sloj AOT i JIT putem i uporediti).
3. **Promena ISA polja.** Ako nova revizija promeni samo polje (nova instrukcija, nov oblik niza), tela
   jezgara iz AOT dela ne važe. Ovo uređuje politika verzija (P-009): u okviru jedne glavne verzije
   i jednog profila polja tela jezgara važe; za nov profil polja prevode se iz posrednog oblika. Tada posredni oblik mora da sadrži i jezgra na nivou MLIR-a (linalg),
   a ne samo prevedena tela. To pitanje vezuje Q-025 za politiku verzija Xcry ISA.
4. **Otklanjanje grešaka i reproduktivnost:** kod generisan na uređaju teže je reprodukovati. Drajver mora
   da zapisuje tačnu verziju i ulaze prevođenja, da bi podrška mogla da ponovi isti rezultat
   (važno i za kasniju sertifikaciju orbitalne linije).
5. **Previše dinamike je klopka:** ponovno prevođenje pri svakoj promeni broja agenata dodaje kašnjenje
   upravo kad je sistemu najteže. Zato korpe, a ne prevođenje u hodu.

### 4.5 Zašto je ovo i poslovno pitanje

Kupac data centra se plaši da će startap praviti čip za čipom i da će njegovi modeli zastareti sa svakom
revizijom. Obećanje „model preveden za K1 radi i na svakoj sledećoj K1 reviziji“ jak je argument, a
verodostojno je samo ako je ugrađeno u arhitekturu od početka. Zato se o tome odlučuje sada, dok se `xcc`
tek gradi (31a–31i), a ne posle prvog čipa.

---

## 5. Sledeći koraci

1. U 31g definisati format paketa sa tri dela (4.3) i mestom za verziju Xcry ISA.
2. Razdvojiti 31b–31d tako da primaju broj polja i čipova kao ulaz, a ne kao konstantu.
3. Na xcrysim-u izmeriti gubitak JIT puta prema AOT putu na jednom sloju Qwen3-Next (31h).
4. Izmeriti vreme JIT dela na RISC-V jezgru klase domaćina (P-008); cilj je ispod minute za ceo model.
5. Politika verzija ISA i profila polja: predlog P-009 (`isa/XCRY_VERZIJE.md`).
