# Xcry 0.4.0 — skup instrukcija čipa K1-22rD-48 i simulator

| Fajl | Šta je |
| --- | --- |
| `xcry.yaml` | **jedini izvor istine**: formati, kodovi, operandi, pseudokod, vremenski model |
| `XCRY_REFERENCA.md` | referenca instrukcija, generisana iz YAML-a (`python3 gen_ref.py`) |
| `xcrysim/` | simulator: asembler, jezgro (podskup RV32IMF), DMA, MX0/MX1, VPU, STU, NoC, semafori |
| `examples/*.s` | četiri primera iz nacrta 0.2, njihove verzije za 0.3 (`*_v03.s`) i greška iz nacrta 0.1 |
| `examples/run_examples.py` | pokreće primere i poredi ih sa NumPy-jem |
| `examples/field_decode.py` | Q-027: korak dekodiranja globalnog sloja nad poljem fiksne veličine (P-012), pet varijanti, D 128 / 512, FP8 / BF16 |
| `results/examples.md` | poslednji rezultati |
| `xcc/` | generatori koda: GEMM preko polja (`gemm.py`), chunked prefill Gated DeltaNet (`gdn_prefill.py`) |
| `pdf/` | specifikacija: `CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.1.pdf` (gradi je `build_v031.py`, svaki broj ponovo meri) |
| `tests/` | testovi (`python3 -m pytest -q tests`; RTL celog čipa uz `XCRY_SLOW=1`) |

Važeći nacrt je 0.4.5 (`CHANGES_v0.4.5.md`: `DMA.ROPE2`, RoPE ključeva sa dva odredišta (rotirani i sirovi) u jednom prolazu; `CHANGES_v0.4.4.md`: `Xcry_Zkvrot` (`DMA.ROPE`) kao četvrto proširenje revizije E i MoE ruter sa `VCMPRS`; `CHANGES_v0.4.3.md`: prva proširenja `Xcry_Zsparse`, `Xcry_Zdgate`, `Xcry_Zdelta` za reviziju E, čip K1-14rE-96; `CHANGES_v0.4.2.md`: ceo RV32I; `CHANGES_v0.4.1.md`: RV32M `mulh*`, `VABS`, test usaglašenosti) (`xcry.yaml`, `XCRY_REFERENCA.md`; politika verzija u `XCRY_VERZIJE.md`). PDF: `pdf/CRYODYNE_K1-22rD-48_Xcry_ISA_v0.4.0.pdf`. Nacrt 0.2: https://claude.ai/artifact/7xg3rnRYYcBRCqCeieJnWo

## Šta simulator proverava

- **Ispravnost**: svaki primer se poredi sa referencom u NumPy-ju (float64 gde ima smisla).
- **Trke**: dok je nalog u letu, niko ne sme da piše ono što on čita ni da dira ono što on piše.
  Simulator to prijavljuje kao `HazardError`, sa redom izvornog koda oba učesnika.
- **Zastoji**: ako niko ne može da napreduje, a posao nije gotov — `DeadlockError`.
- **Vreme**: broj taktova po procenjenom vremenskom modelu (`timing` u YAML-u).

## Pokretanje

```
pip install numpy ml_dtypes pyyaml pytest
python3 examples/run_examples.py
python3 -m pytest -q tests
```

## Šta simulator NE radi (granice)

- Osnovne RV32 instrukcije se izvršavaju, ali se ne kodiraju u binarni oblik; kodiraju se samo Xcry.
- Vremenski model je procena (propusni opseg, latencije). Nije izveden iz RTL-a.
- NoC nema zagušenja: latencija zavisi samo od broja skokova.
- Detektor trka je konzervativan: posmatra opseg adresa deskriptora, pa može da prijavi
  trku i tamo gde se upleteni redovi zapravo ne preklapaju.
- Izuzeci, prekidi i čuvanje stanja pri prekidanju agenta nisu modelovani.
