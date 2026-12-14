# docs/strategija — zapis rasprave od 14. dec 2026

| Fajl | Sadržaj |
| --- | --- |
| `STRATEGIJA_2029.md` | ruski pejzaž, Tenstorrent model, plan čip → kartica → serveri sa YADRO-om, softver uporedo sa čipom |
| `RU_CPU_AI_ASIC_serveri.pdf` | listinzi ruskih firmi: CPU, AI ASIC, serveri (stanje dec 2026) |
| `../../isa/Q028_XCRY_2029.md` | usklađenost Xcry 0.4.0 sa 2029, proširenja `Xcry_Z…`, rezervisane vrednosti polja |

Unosi u `DECISIONS.md`: P-013, P-014, P-015 (predlozi) i Q-028, Q-029 (otvorena pitanja).

## Kako ovo aktivirati u novom razgovoru

Ništa se ne primenjuje samo od sebe: svi unosi su **predlozi**. Da Claude pročita i primeni, napisati na primer:

> Pročitaj u repozitorijumu `urosn/cryodyne-arch` fajlove `isa/Q028_XCRY_2029.md`, `docs/strategija/STRATEGIJA_2029.md`
> i unose P-013, P-014, P-015, Q-028, Q-029 u `DECISIONS.md`. Primeni P-013 (izuzetak za rezervisane vrednosti polja u
> specifikaciji, xcrysim-u i testu) kao novu verziju Xcry, napravi PR i spoji ga.

Ili samo jedan deo, npr. „primeni korak 3 iz Q-028 (scenariji 2029)“ ili „napravi listu pitanja za YADRO iz odeljka 3.4“.
