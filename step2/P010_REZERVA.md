# P-010 — Rezerva u projektu i stavke za kasnije dorade (predlog, 13. dec 2026)

Status: **predlog, nije zamrznuto.** Dva dela: (1) rezerva površine i snage dok se arhitektura još menja, kao
parametar modela; (2) šta u čip i karticu treba ugraditi da bi kasnije dorade bile jeftine. Nijedno ne znači prazan
silicijum u gotovom čipu.

## 1. Rezerva u projektu (design margin)

Dok se arhitektura menja, u budžet površine i snage ulaze stvari koje se još ne vide (ispravke, dodatni blokovi,
ožičenje, test). Ako ih model ne predviđa, cena i snaga u svim tabelama su optimistične. Rezerva se zato drži u
budžetu, troši se kako se stvari dodaju, i nestaje pri konačnom rasporedu (floorplan); ostatak postaje rezervne ćelije.

Predlog nivoa (procena, nije pravilo iz literature):

| Faza | Površina | Snaga |
| --- | --- | --- |
| arhitektura (sada) | 15 % | 10 % |
| početak RTL-a | 10 % | 5 % |
| raspored na čipu | 3–5 % (rezervne ćelije) | 2 % |

U modelu: `revd_22nm.PHYS["margin_area"]` i `["margin_power"]` (podrazumevano 0, pa se postojeći rezultati ne
menjaju). Površina rezerve se prikazuje odvojeno (ključ `margin` u `die_area`), da se vidi koliko je potrošeno.

**Šta rezerva menja** (`step2/margin.py`, `results/margin.csv`, 14 nm, 1,15 GHz):

| Kartica | Rezerva | Čip (mm²) | Od toga rezerva | Prinos | Snaga kartice | Cena kartice |
| --- | --- | --- | --- | --- | --- | --- |
| D-48 Duo | bez | 265 | 0 | 0,77 | 394 W | 8.914 USD |
| D-48 Duo | 15 % / 10 % | 305 | 40 | 0,74 | 429 W (+8,7 %) | +0,5 % |
| D-64 Duo | bez | 331 | 0 | 0,72 | 484 W | 8.983 USD |
| D-64 Duo | 15 % / 10 % | 381 | 50 | 0,68 | 527 W (+9,0 %) | +0,6 % |

### Rezerva po bloku, izvedena iz registra pretpostavki

Jedan broj je grub, jer nesigurnost nije ista za sve delove čipa. Zato model prima i rezervu po bloku
(`margin_blocks`), neraspoređenu rezervu za blokove koji se još ne vide (`margin_unalloc`) i rezervu snage po delu
(`margin_power_parts`: računanje, memorija, curenje). Vrednost za blok se ne bira napamet, nego iz statusa pretpostavke
od koje blok zavisi (`PRETPOSTAVKE.md`):

| Status | Rezerva |
| --- | --- |
| provereno | 3 % |
| izmereno u modelu | 10 % |
| procena | 20 % |
| nepoznato | 30 % |

| Blok | Status | Zašto | Rezerva na D-48 (mm²) |
| --- | --- | --- | --- |
| sistolički nizovi (mac) | procena | PE iz sinteze na ASAP7, gustina 7 → 14 nm je procena (C4) | 16,3 |
| epilog (epi) | procena | sinteza na ASAP7 × gustina | 6,7 |
| kašnjenje ulaza (skew) | procena | flip-flopovi iz RTL-a × gustina | 0,6 |
| upravljanje polja (tile) | nepoznato | udeo 0,25 je pretpostavka | 6,1 |
| SRAM | izmereno u modelu | javni podaci o bitćeliji, bez memorijskog kompajlera | 6,0 |
| LPDDR5X PHY | nepoznato | nije potvrđen na 14LPP (A2, Q-001) | 9,6 |
| ostalo (PCIe, C2C, CVA6, takt, test) | procena | 35 mm² je procena | 7,0 |
| neraspoređeno | — | blokovi koji se još ne vide | 13,3 (5 %) |

Snaga: računanje i memorija po 20 % (procena, B3 i D1), curenje 8 % ukupne snage (nepoznato, nije modelovano).

| Kartica | Čip (mm²) | Od toga rezerva | Prinos | Snaga kartice | Cena kartice |
| --- | --- | --- | --- | --- | --- |
| D-48 Duo | 331 | 66 | 0,72 | 496 W (+25,8 %) | +0,8 % |
| D-64 Duo | 412 | 81 | 0,66 | **612 W (+26,5 %)** | +1,0 % |

Rezerva po statusu je veća od jedinstvenih 15 % / 10 %, jer je danas mnogo toga „procena“ ili „nepoznato“.
Kad se pretpostavka proveri (npr. podaci dobavljača za PHY), njen status i rezerva bloka padaju sami.

Zaključci:
- **Rezerva površine je jeftina** (cena kartice +0,5 %, jer čip je mali deo cene; memorija je najveći deo).
  **Rezerva snage nije zanemarljiva**: D-64 Duo sa 10 % ide na ~527 W, blizu granice od 600 W za karticu.
- **Domaćin na čipu (P-008, 45–75 mm²) sam pojede 90–190 % cele rezerve** od 15 %. P-008 se zato ne može
  „sakriti u rezervu“; o njemu treba odlučiti izričito i dodati ga u budžet kao blok.
- **Sa rezervom snage po statusu D-64 Duo prelazi 600 W** (612 W pri 1,15 GHz). Dok se energija po MAC-u i po bitu
  ne potvrdi (B3, D1), D-64 Duo na 1,15 GHz nije sigurna kartica za radne stanice; D-48 Duo ima prostora (496 W).

## 2. Stavke za kasnije dorade

| # | Stavka | Kada se odlučuje | Cena | Preporuka |
| --- | --- | --- | --- | --- |
| 1 | Rezervne ćelije za ispravke samo metalom (spare cells, metal-only ECO) | ugovor sa DSP-om, fizički dizajn | ~1–2 % površine (procena) | **da**, zapisati kao zahtev u ugovor |
| 2 | Rezervisan prostor u instrukcijama i CSR-ovima | urađeno (Xcry 0.4, P-009) | — | — |
| 3 | Rezervni priključak na mreži na čipu (NoC) i rezervisan deo adresnog prostora | **sada**, u arhitekturi | jedan priključak rutera | **da**: za domaćina (P-008) ili jedinicu za praćenje i otklanjanje grešaka (trace/debug) |
| 4 | Raspored izvoda kućišta (ball-out) kompatibilan sa PCIe karticom i OAM modulom | projektovanje kućišta | malo, ako se predvidi rano | **da**, zahtev za kućište (serverska generacija) |
| 5 | Rezerva napajanja i hlađenja kartice do ~600 W | projekat kartice | VRM i hladnjak za veću snagu | **da**: najveći dobitak 14 nm je viši takt (1,15 GHz), a sa rezervom snage od 10 % D-64 Duo je već na ~527 W |
| 6 | Osigurači za isključivanje neispravnog polja (fuses) i registar ispravnih polja | **sada**, u arhitekturi i ISA | mali (osigurači, logika za preusmeravanje u NoC-u) | **da**: čip sa jednim lošim poljem prodaje se kao niža varijanta (npr. D-62) umesto da se baci; JIT deo iz Q-025 raspoređuje model na onoliko polja koliko čip ima |

Prinos D-64 na 14 nm je u modelu ~0,72; bez stavke 6 svaki čip sa jednom greškom u nekom od 32 polja ide u otpad.

## 3. Sledeći koraci

1. U naredne analize (cena, TCO, materijali) uključiti rezervu po statusu (`step2/margin.py`) dok traje faza arhitekture.
2. Stavke 3 i 6 uneti u specifikaciju čipa: rezervni priključak NoC-a; registar ispravnih polja kao CSR samo za
   čitanje (adresa 0x7CE, Xcry 0.5) i pravilo da kompajler i drajver rade sa bilo kojim podskupom polja.
3. Stavke 1, 4 i 5 zapisati kao zahteve za DSP, kućište i karticu.
4. Za stavku 6 izmeriti u modelu prinos i cenu sa prodajom nižih varijanti (D-62, D-60).
