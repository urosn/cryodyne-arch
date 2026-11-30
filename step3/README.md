# Korak 3 — površina, takt i snaga (pre PDK-a livnice)

Status (30. nov 2026): **prva gruba procena na otvorenom prediktivnom PDK-u.** Prave brojke za
16/12 nm traže PDK livnice (pod NDA), memorijske kompajlere i podatke dobavljača PHY-ja.

## 3a · Sinteza procesnog elementa (`rtl/`)

`rtl/pe_fp8.v`: PE sistoličkog niza (weight-stationary) sa FP8 E4M3 × E4M3 množenjem, poravnanjem u
fiksni zarez i parcijalnom sumom od 40 bita, uz senku registra težine (dvostruki bafer). Parametar
`FP4X2=1` dodaje režim sa dva FP4 (E2M1) proizvoda po taktu.

Alat: Yosys (YoWASP, sa PyPI) i ASAP7 7 nm prediktivni PDK (BSD-3, The-OpenROAD-Project), ćelije
RVT, ugao TT. Biblioteke se ne čuvaju u repozitorijumu (`.gitignore`); preuzimaju se iz
OpenROAD-flow-scripts (`flow/platforms/asap7/lib/NLDM`), a skripte `syn0.ys` i `syn1.ys` očekuju
`.lib` fajlove u istom direktorijumu.

| PE | Površina (ASAP7, µm²) | Ćelija |
| --- | --- | --- |
| FP8 | **74,0** | 695 |
| FP8 + FP4 × 2 | **96,6 (+31%)** | 1000 |

ASAP7 se **ne može proizvesti**. Služi za odnos varijanti (FP4 × 2 košta ~31% površine PE-a) i za red
veličine. Takt nije proveren (nema statičke vremenske analize u ovom toku).

## 3b · Površina MAC nizova i snaga rev C (`power_area_estimate.py`, Q-014)

64 niza × 4096 PE (FP4 × 2), 1,22 GHz, 80% iskorišćenja pri obradi ulaza, LPDDR5X 1024 bita.
Sve osim površine PE-a su pretpostavke u rasponu:

| | Povoljno | Srednje | Nepovoljno |
| --- | --- | --- | --- |
| Gustina 7 → 16 nm (puta) | 2,5 | 3,0 | 3,5 |
| Energija po MAC-u (pJ, 16 nm) | 0,25 | 0,40 | 0,60 |
| LPDDR5X (pJ/bit, nije provereno) | 4 | 6 | 8 |
| **MAC nizovi na 16 nm** | ~84 mm² | ~109 mm² | ~148 mm² |
| **Čip** | ~121 W | ~191 W | ~297 W |
| **Kartica Duo (+40 W ploča i memorija)** | ~282 W | ~423 W | **~635 W** |

**Nalaz:** u srednjem slučaju kartica staje u granicu od 600 W kao RTX PRO 6000, a u nepovoljnom je
prelazi. Ako se to potvrdi, rešenja su niži takt (−15% takta prema `step2/K1_REVC.md` daje −5% do
−15% prednosti) ili niži napon.

## Šta treba za prave brojke (odgovor na pitanje o PDK-u)

- **Otvoreni PDK za 16/12 nm ne postoji.** Otvoreni i proizvodljivi su SKY130 (130 nm), GF180MCU
  (180 nm) i IHP SG13G2 (130 nm SiGe); oni su dobri za test čip na 130 nm (D-001), ali ne za rev C.
  ASAP7 je otvoren, ali prediktivni i neproizvodljiv. Njega sam već preuzeo i upotrebio, pa nema
  potrebe da ga šaljete.
- **PDK za 16/12 nm** (TSMC N16/N12, GlobalFoundries 12LP+) dobija se od livnice ili preko
  posrednika kao Europractice (imec, Fraunhofer IIS), uz ugovor o poverljivosti (NDA). Takav PDK
  **ne treba slati meni ni bilo kom servisu u oblaku** dok se ugovorom izričito ne dozvoli. Pravi
  put je dizajn kuća sa pristupom tom čvoru, koja u svom okruženju uradi sintezu PE-a i niza
  64 × 64 i da izveštaj (površina, takt, snaga). Taj izveštaj možete da mi pošaljete.
- Uz to su potrebni podaci o SRAM-u (memorijski kompajler livnice ili Arm/Synopsys) i o LPDDR5X
  PHY-ju (dobavljač IP-a): površina, snaga, brzina. To su takođe dokumenti pod NDA. Brojke iz njih
  smeju u izveštaj samo ako ugovor to dozvoljava.
