# Rečnik imena — CRYODYNE™

Jedno mesto gde piše šta koje ime znači. Kad se ime promeni, menja se prvo ovde, pa u
dosijeu, BOM-u, ISA dokumentu i kodu. Stanje: 9. decembar 2026.

## Kako se gradi ime čipa

```
K1-22rD-48
│  │  │ └─ broj sistoličkih nizova (systolic arrays) na čipu: 24 polja × 2
│  │  └─── revizija arhitekture (rev D)
│  └────── proces u nanometrima (22 nm)
└───────── porodica arhitekture (K1 = prva generacija)
```

Memorija nije deo imena čipa; ona ide uz proizvod (Duo 128 GB, Quad 256 GB).

## Čipovi, revizije i proizvodi

| Ime | Šta označava | Napomena |
| --- | --- | --- |
| CRYODYNE™ | firma i robna marka | ™ uvek u eksponentu |
| K1 | porodica arhitekture, prva generacija | hibridni SSM + atencija, FP8 i FP4 |
| K1-16 | K1 u procesu 16/12 nm | ranija varijanta (P-002) |
| K1-22 | K1 u procesu 22 nm | tekuća varijanta (P-006) |
| rev B, rev C, rev D | revizije arhitekture K1 | rev D je ciljna (24 polja, 6 × 4) |
| **K1-22rD-48** | puno ime tekućeg čipa | 22 nm, rev D, 48 nizova 64 × 64 |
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
| sem0–sem15 | semafori polja; sem0 je nulti („ne čekaj, ne javljaj“) |
| xcrysim | simulator za Xcry (`isa/xcrysim`) |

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
