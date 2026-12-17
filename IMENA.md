# Rečnik imena — CRYODYNE™

Jedno mesto gde piše šta koje ime znači. Kad se ime promeni, menja se prvo ovde, pa u
dosijeu, BOM-u, ISA dokumentu i kodu. Stanje: 17. decembar 2026.

## Kako se gradi ime čipa

```
K1-22rD-48
│  │  │ └─ broj sistoličkih nizova (systolic arrays) na čipu: 24 polja × 2
│  │  └─── revizija arhitekture (rev D)
│  └────── proces u nanometrima (22 nm)
└───────── porodica arhitekture (K1 = prva generacija)
```

Memorija nije deo imena čipa; ona ide uz proizvod (Duo 128 GB, Quad 256 GB).

### Zašto je u imenu broj nizova, a ne broj polja (obrazloženje zapisano 12. dec 2026)

Razlog izbora od 9. decembra nije bio zapisan; ovo je obrazloženje dodato naknadno.

- **Broj nizova je mera računanja.** Svaki sistolički niz ima 64 × 64 = 4.096 jedinica za množenje i
  sabiranje, pa broj nizova direktno određuje vršnu računsku snagu. D-64 ima tačno trećinu više
  računanja od D-48, i to se vidi iz imena. Računanje određuje prefill, dakle obradu dugog ulaza.
- **Ostaje uporediv i kad se polje promeni.** Sa profilom T1 (2 niza po polju) broj nizova i broj polja
  nose istu informaciju (48 = 24 × 2). Ako bi novi profil imao drugačiji broj nizova po polju, broj
  nizova i dalje meri računanje na isti način, a broj polja ne bi.
- **Šta ime ne kaže.** Broj agenata zavisi pre svega od propusnosti i kapaciteta memorije (LPDDR5X) i od
  SRAM-a, jer je dekodiranje ograničeno memorijom, a ne nizovima. Memorija zato ide uz ime proizvoda,
  a broj agenata u tehnički list (modelovane vrednosti, sa napomenom).
- **Arhitektonska okosnica je polje (tile)**, jedinica koja se ponavlja: jezgro, 2 niza, VPU, STU, DMA,
  2,5 MB SRAM-a. Ime je ipak vezano za nizove, jer kupcu i inženjeru više govori računska snaga
  nego broj ponovljenih jedinica.

## Kada se menja koji deo imena (pravilo od 12. dec 2026)

Ime čipa, profil polja i verzija ISA su tri odvojene stvari i menjaju se iz različitih razloga:

| Šta se promenilo | Šta se menja u imenu | Primer |
| --- | --- | --- |
| samo proces (isti raspored čipa, isto polje) | broj nanometara | K1-22rD-48 → K1-14rD-48 |
| broj polja, odnosno nizova, uz isto polje | broj na kraju | K1-14rD-48 → K1-14rD-64 |
| profil polja (P-009: npr. veći SRAM, drugačiji niz) | slovo revizije, i nov profil (T2) | rD → rE |
| raspored čipa (npr. domaćin na čipu iz P-008, drugačiji memorijski interfejs) | slovo revizije | rD → rE |
| nov hardver u polju za imenovana proširenja (`Xcry_Z*`, P-009 P5, P-014), uz iste parametre profila | slovo revizije; profil polja ostaje (T1) | rD → rE |
| nova arhitektura od osnove | porodica | K1 → K2 |
| verzija ISA (Xcry 0.4, 1.0, 1.1 …) | **ništa**: verzija se čita iz `xcry_isa`, ne iz imena čipa | — |

Ukratko: ime kaže šta je fizički čip, profil polja (`xcry_tprof`) kaže šta vidi kod preveden unapred,
a verzija ISA (`xcry_isa`) kaže koje instrukcije postoje (P-009, `isa/XCRY_VERZIJE.md`).

Primena sada: ako proizvodni čip pređe na 14 nm bez promene polja i rasporeda, ime je **K1-14rD-48**
(dopuna uz Q-008). Ako se uz 14 nm usvoji i P-008 ili nov profil polja, ime je **K1-14rE-xx**.

### K1-14rE-96: ime novog čipa (potvrdio Uroš 17. dec 2026)

Novi čip na 14 nm sa 96 nizova (48 polja × 2 niza) zove se **K1-14rE-96**, kratko **E-96**. Uroš je naziv potvrdio
17. decembra 2026; veličina čipa (stavka 11 u `isa/TASKS.md`) time nije zatvorena.

Zašto revizija E, a ne K1-14rD-96. Sam prelaz na 14 nm i 48 polja sa istim poljem dao bi K1-14rD-96 (prvi i drugi
red tabele gore). Revizija se menja jer se menja silicijum polja: u polje ulaze dva imenovana proširenja koja traže
nov hardver, `Xcry_Zsparse` (histogram i zbijanje traka u VPU) i `Xcry_Zdgate` / `Xcry_Zdelta` (kapije po kanalu u STU)
(`isa/xcry.yaml`, odeljak `revisions`; `isa/CHANGES_v0.4.3.md`). Kartica sa rev D ih nema i na njihove kodove javlja
ILLEGAL (P6), pa je to drugi fizički čip i mora imati drugo slovo. Uz to se menja i raspored čipa: 48 polja umesto 24
(u xcrysim-u mreža 8 × 6).

Šta ostaje isto: profil polja **T1** (2 niza 64 × 64, 2,5 MB SRAM-a po polju, isti registri). Telo jezgra prevedeno za
T1 radi i na E-96; drajver proširenja otkriva preko bitova u `xcry_isa` (P7), a ne iz imena.

Šta još nije provereno (procena, ne odluka): LPDDR5X PHY za 14 nm (Q-001, Q-008) i cena maski na 14 nm. Ako P-008 (domaćin
na čipu) ili nov profil polja (T2) uđu u isti čip, slovo ostaje E; menja se samo profil, odnosno opis rasporeda.

## Čipovi, revizije i proizvodi

| Ime | Šta označava | Napomena |
| --- | --- | --- |
| CRYODYNE™ | firma i robna marka | ™ uvek u eksponentu |
| K1 | porodica arhitekture, prva generacija | hibridni SSM + atencija, FP8 i FP4 |
| K1-16 | K1 u procesu 16/12 nm | ranija varijanta (P-002) |
| K1-22 | K1 u procesu 22 nm | tekuća varijanta (P-006) |
| K1-14 | K1 u procesu 14 nm | verovatan proizvodni čvor (dopuna uz Q-008), nije odluka |
| rev B, rev C, rev D, rev E | revizije arhitekture K1 | rev D: 24 polja, 6 × 4, bez proširenja; rev E: 14 nm, polje T1 sa proširenjima Zsparse, Zdelta i Zkvrot |
| **K1-22rD-48** | puno ime tekućeg čipa | 22 nm, rev D, 48 nizova 64 × 64 |
| **K1-14rE-96** | ime novog čipa (potvrđeno 17. dec 2026) | 14 nm, rev E, 96 nizova 64 × 64 (48 polja), profil T1, proširenja Zsparse, Zdgate, Zdelta, Zkvrot (0.4.4); rotacija ključeva sa 16 traka i portom od 64 B (D-019) |
| E-96 | kratko ime čipa K1-14rE-96 | |
| D-48 | kratko ime istog čipa | koristi se u dosijeu i u tekstu gde je kraće |
| Duo | PCIe kartica sa 2 čipa K1-22rD-48 | 128 GB LPDDR5X, oko 465 W |
| Quad | uređaj sa 4 čipa i ARM domaćinom | 256 GB, oko 0,9 kW |
| S-varijanta | čip za Orbit, otporan na zračenje po dizajnu | ceo D-48 ili manji isečak niza polja |

## Skup instrukcija i delovi čipa

| Ime | Šta označava |
| --- | --- |
| Xcry | prošireni skup instrukcija RISC-V za K1 (nestandardna proširenja počinju slovom X) |
| polje (tile) | jedna od 24 istovetne celine čipa: jezgro, 2 niza, VPU, STU, DMA, 2,5 MB SRAM-a |
| MX0, MX1 | dva sistolička niza (matrix unit, MXU) u polju; instrukcije `MX0.*` i `MX1.*` |
| VPU | vektorska jedinica (vector processing unit), 16 × FP32 |
| STU | jedinica stanja (state unit) za SSM i Gated DeltaNet |
| DMA | jedinica za prenos podataka (direct memory access) |
| NoC | mreža na čipu (network-on-chip), FlooNoC |
| td0–td7 | deskriptori tenzora (tensor descriptors) |
| acc0, acc1 | akumulatori jednog niza (256 × 64 × FP32) |
| sem0–sem31 | semafori polja (32 od Xcry 0.3.2); polje w= doseže sem0–sem15; sem0 je nulti („ne čekaj, ne javljaj“) |
| xcrysim | simulator za Xcry (`isa/xcrysim`) |
| Xcry 0.4, 1.0 … | verzija skupa instrukcija; 1.0 se zamrzava pri zamrzavanju RTL-a prvog čipa (P-009); CSR `xcry_isa` |
| T1, T2 … | profil polja (tile profile): parametri od kojih zavisi telo jezgra prevedeno unapred; T1 = polje rev D; CSR `xcry_tprof` |
| `Xcry_Z*` | imenovana opciona proširenja ISA posle 1.0 (P-009, pravilo P5) |

## Planovi i dokumenti

| Ime | Šta označava |
| --- | --- |
| K0 … K4 | kapije (gates) u planu razvoja — **sudara se sa K1 kao imenom čipa**, vidi ispod |
| P-xxx | predlozi u `DECISIONS.md` (npr. P-006 = rev D na 22 nm) |
| Q-xxx | otvorena pitanja u `DECISIONS.md` |
| Zemlja / Orbit | dve linije posla u dosijeu: zemaljski proizvodi i svemirska verzija |
| v12 | tekuća verzija investitorskog dosijea |

## Otvoreno

1. **K1 kao kapija i K1 kao čip.** U dosijeu „K1“ označava i prvu kapiju (mesec 15) i porodicu
   čipova. Rečenica „K1 je prošao“ zato je dvosmislena. Predlog: kapije preimenovati u **G0–G4**
   (gate) ili „Kapija 1“, a K ostaviti čipovima.
2. **Xcry ili Xk1.** Ako proširenje treba da nosi ime porodice, a ne firme, može se zvati Xk1.
3. Dosije v12 i BOM još koriste „K1-22 rev D“ i „D-48“; preći na K1-22rD-48 pri sledećoj verziji.
