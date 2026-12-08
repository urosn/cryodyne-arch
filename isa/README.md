# Xcry 0.2 — skup instrukcija čipa K1-22rD-48 i simulator

| Fajl | Šta je |
| --- | --- |
| `xcry.yaml` | **jedini izvor istine**: formati, kodovi, operandi, pseudokod, vremenski model |
| `XCRY_REFERENCA.md` | referenca instrukcija, generisana iz YAML-a (`python3 gen_ref.py`) |
| `xcrysim/` | simulator: asembler, jezgro (podskup RV32IMF), DMA, MX0/MX1, VPU, STU, NoC, semafori |
| `examples/*.s` | četiri primera iz ISA dokumenta + greška iz nacrta 0.1 |
| `examples/run_examples.py` | pokreće primere i poredi ih sa NumPy-jem |
| `results/examples.md` | poslednji rezultati |
| `tests/` | 22 testa (`python3 -m pytest -q tests`) |

ISA dokument (nacrt 0.2): https://claude.ai/artifact/7xg3rnRYYcBRCqCeieJnWo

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
