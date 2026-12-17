| Primer | Oblik | Taktova | us na 0,9 GHz | Iskoriscenje niza | Najveca relativna greska | Rezultat |
| --- | --- | --- | --- | --- | --- | --- |
| 9.1 mnozenje matrica (dvostruki bafer) | 256x256 x 256x128, FP8 -> BF16 | 4374 | 4.9 | 47% | 0.0e+00 | prosao |
| 9.2 korak dekodiranja atencije | G=8, d=64, kontekst 256, stranice po 16 | 6151 | 6.8 | 1% | 0.0e+00 | prosao |
| 9.3 Gated DeltaNet (STU) | 16 tokena, stanje 128x128 FP16 | 17059 | 19.0 | - | 2.5e-04 | prosao |
| 9.4 MoE na tri polja (top-1) | 16 tokena, 2 eksperta, polja 0-2 | 1007 | 1.1 | - | 0.0e+00 | prosao |
| 9.1 mnozenje matrica (dvostruki bafer) v0.3 | 256x256 x 256x128, FP8 -> BF16 | 2981 | 3.3 | 69% | 0.0e+00 | prosao |
| 9.2 korak dekodiranja atencije v0.3 | G=8, d=64, kontekst 256, stranice po 16 | 1295 | 1.4 | 5% | 0.0e+00 | prosao |
| 9.3 Gated DeltaNet (STU) v0.3 | 16 tokena, stanje 128x128 FP16 | 6161 | 6.8 | - | 2.5e-04 | prosao |
| 9.4 MoE na tri polja (top-1) | 16 tokena, 2 eksperta, polja 0-2 | 1007 | 1.1 | - | 0.0e+00 | prosao |
| 9.4 MoE na tri polja (top-1), VCMPRS (rev E) | 16 tokena, 2 eksperta, polja 0-2 | 763 | 0.8 | - | 0.0e+00 | prosao |
| greska iz nacrta 0.1 (jedan bafer) | - | - | - | - | - | uhvaceno: trka u taktu 94: [polje 0, DMA, red 9: DMA.2D td2, td1, s=1 # GRESKA: pise u isti bafer dok ga MX0.LDW cita] pise ono sto drugi nalog jos cita: [polje 0, MX0, red 7: MX0.LDW td2 # niz pocinje da cita bafer (64 takta)] |
| zastoj (semafor koji niko ne javlja) | - | - | - | - | - | uhvaceno: zastoj u taktu 1: polje 0: SEM.WAIT sem5 (pc=1) polje 0 MX0: [polje 0, MX0, red 1: MX0.ZERO acc0, w=5] ceka sem5=0 |
