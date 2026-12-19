# P-018: testabilnost (DFT) u RTL-u

Predlog, nije zamrznuto. 19. dec 2026. Kratak zapis je u `DECISIONS.md` (P-018, Q-032).

## Zašto u RTL-u, ako DFT ubacuje alat

Testabilnost ima svaki proizvodni čip. Veći deo ubacuje DFT alat kod DSP-a: scan lance (scan insertion), test vektore
(ATPG), kontrolere takta za test na punoj brzini (on-chip clock controllers, OCC) i granični registar oko izvoda
(boundary scan). Tri stvari alat ne može da doda sam, jer zavise od arhitekture:

1. **Put od svakog SRAM-a do kontrolera testa memorije (MBIST)** i put rezultata napolje.
2. **Isključivanje polja** tako da ostatak čipa radi: ruteri mreže moraju da rade dalje, a isključeno polje ne sme da
   blokira mrežu (inače jedan loš niz baca ceo čip).
3. **Pristupni port (JTAG TAP)** i registri preko kojih test program na testeru (ATE) i laboratorija upravljaju svim
   ovim.

Uz to, RTL mora biti pisan tako da alat može da radi: bez lečeva, bez kombinacionih petlji, bez gejtovanja takta mimo
ćelije za to, sa resetima kojima se upravlja iz test režima.

## Šta je urađeno

| Fajl | Sadržaj |
| --- | --- |
| `isa/rtl/xcry_dft.v` | `xcry_dft_tap`: TAP po IEEE 1149.1 (16 stanja, IR 4 bita, TDO na silaznoj ivici TCK, asinhroni `trst_n`); `xcry_sync2`: sinhronizator sa dva flip-flopa |
| `isa/rtl/xcry_mbist.v` | kontroler MBIST-a polja: March C- (E0 ↑w0, E1 ↑r0w1, E2 ↑r1w0, E3 ↓r0w1, E4 ↓r1w0, E5 ↑r0), dve pozadine (0/1 i šahovnica 55/AA), 20 operacija po liniji |
| `isa/rtl/xcry_tile.v` | SRAM polja dobija 25. port (24) za MBIST; start se prihvata samo dok je `run = 0` |
| `isa/rtl/xcry_chip.v` | TAP, sinhronizatori, maska isključenih polja = `fuse_dis` ILI JTAG; isključeno polje je u resetu, prima i odbacuje flitove, ništa ne šalje, prijavljuje `halted`; `test_mode` drži sva polja u resetu; `scan_en` je rezervisan za alat |
| `isa/rtl/xcry_sram.v` | samo za testove: makro `XCRY_SRAM_FAULT` ubacuje ćeliju zaglavljenu na 1 |
| `isa/rtl/tb_dft.v` | 11 provera na čipu sa 4 polja (0, 1, 6, 7) |
| `isa/rtl/lint_cdc.py` | drugi taktni domen dozvoljen samo u `xcry_dft.v`; pravilo R4 proverava se iskaz po iskaz u `xcry_chip.v` |

### Registri TAP-a

| IR | Ime | Dužina | Sadržaj |
| --- | --- | ---: | --- |
| 0001 | IDCODE | 32 | `0x0014E001`: verzija 0, deo 0x014E, proizvođač 0x000 (privremen, R5) |
| 1000 | DFT_CTRL | 6 | [0] `mbist_go` (rastuća ivica pokreće MBIST na svakom zaustavljenom polju), [5:1] `tile_sel` |
| 1001 | TILE_DIS | NT | polja isključena preko JTAG-a |
| 1010 | MBIST_STAT | 2·NT | [NT-1:0] gotovo, [2NT-1:NT] greška |
| 1011 | MBIST_ADDR | 36 | za polje `tile_sel`: [31:0] prva loša linija, [35:32] element (bit 3 = pozadina) |
| 1111 | BYPASS | 1 | i svaki nedodeljen kod; 0000 i 0010 ostaju za EXTEST i SAMPLE/PRELOAD graničnog registra |

## Rezultati

`tb_dft.v`, Icarus Verilog 12, čip 6 × 4 sa 4 polja, DEPTH = 4 (128 linija po polju):

| Provera | Čist SRAM | Ubačena greška (banka 5, red 2, bit 300) |
| --- | --- | --- |
| IDCODE posle reseta, BYPASS | prolazi | prolazi |
| isključena polja (JTAG: 1, osigurači: 6) u resetu, `halted`, primaju i ne šalju | prolazi | prolazi |
| TILE_DIS se čita nazad | prolazi | prolazi |
| MBIST samo na zaustavljenim poljima (polje 0 radi → odbija) | prolazi | prolazi |
| rezultat | nema greške | greška na sva tri polja |
| prva loša linija, element | 0, 0 | **69** (= 2 · 32 + 5), **E1** (r0 posle w0) |
| drugo pokretanje, sva polja zaustavljena | prolazi | prolazi |

Trajanje testa memorije: ~30 taktova po liniji po pozadini kroz arbitar SRAM-a. Za pravo polje (32 banke × 1.280 linija
= 40.960 linija) to je ~2,5 miliona taktova, ~2,5 ms na 1 GHz, za sva polja istovremeno. Kontroler u proizvodu, na
makroima, radi ovo brže, ali i ovako je prihvatljivo za test na testeru.

Regresija čipa (`python3 cosim_units.py chip`, 8 programa na 24 polja protiv xcrysim-a): rezultati su identični onima
pre P-018, bajt po bajt i takt po takt (razlike u SRAM-u kod `matmul_v03`, `gdn_v03`, `attn_decode_v03` i `gdn.s`
postojale su i pre, nisu od ove izmene). Vrhovi bez JTAG-a (`tb_chip.v`, V80) drže `trst_n = 0`; tada se kontrole
TAP-a prisilno postavljaju na 0 pre sinhronizatora, pa domen `clk` nikad ne vidi neresetovane flip-flopove TAP-a.

Verilator `--lint-only -Wall` na V80 vrhu: 0 grešaka (novi su samo upozorenja za `scan_en`, `tdo_en` i nepovezan `tdo` na
FPGA vrhu). Yosys `synth -flatten`: kontroler (DEPTH = 16) 1.785 ćelija, TAP 989, bez lečeva. Poređenja radi, jedno polje
ima stotine hiljada ćelija, pa je trošak površine zanemarljiv.

Kako pokrenuti (iz `isa/rtl`):

```
SRC="xcry_chip.v xcry_tile.v xcry_core.v xcry_mxu.v xcry_mx.v xcry_pe.v fp32.v xcry_drain.v xcry_sram.v xcry_dma.v \
     xcry_rope.v xcry_nif.v xcry_noc.v xcry_mc_stub.v xcry_vpu.v xcry_stu.v xcry_mbist.v xcry_dft.v"
iverilog -g2012 -o tb_dft.vvp tb_dft.v $SRC && vvp -n tb_dft.vvp
iverilog -g2012 -DXCRY_SRAM_FAULT -DXCRY_SRAM_FAULT_BANK=5 -DXCRY_SRAM_FAULT_LINE=2 -DXCRY_SRAM_FAULT_BIT=300 \
  -o tb_dft_f.vvp tb_dft.v $SRC && vvp -n tb_dft_f.vvp
```

(Poruke `$readmemh: Unable to open mcN.hex` dolaze od modela memorijskog kontrolera i ne utiču na test.)

## Šta model pojednostavljuje i šta nije urađeno

- **MBIST ide kroz arbitar SRAM-a**, kao još jedan klijent, a ne direktno na makro. U proizvodu makroi iz Samsung-ovog
  generatora memorija dolaze sa BIST interfejsom, ili DFT alat stavlja omotač oko svakog makroa. Pravilo R1 je isto u oba
  slučaja; menja se samo mesto priključka.
- **Nema popravke redova.** Rezervni redovi i kolone, kao i logika koja ih uključuje, zavise od makroa. Rezultat MBIST-a
  (adresa prve loše linije) je ulaz za nju.
- **Osigurači su samo ulaz** `fuse_dis`; makro osigurača (eFuse/OTP) je kupljen IP. Firmver CVA6 treba da pročita istu
  masku i da je prijavi drajveru kao registar ispravnih polja (P-010).
- **Isključeno polje se odbacuje tiho.** Ako se paket ipak pošalje na isključeno polje, gubi se. Brojač takvih flitova (za
  dijagnostiku) bio bi koristan sledeći korak.
- **Barijere i semafori:** isključeno polje ne učestvuje, ali maske barijera pravi softver, pa ih kompajler i drajver
  moraju praviti iz registra ispravnih polja.
- **PHY i SerDes** (PCIe, LPDDR5X, K1-link) imaju sopstvene testove petlje i BIST; dolaze sa kupljenim IP-om.
- **IDCODE:** kod proizvođača 0x000 je privremen. Pravi kod se dobija prijavom za JEDEC JEP106.
- **Na FPGA (V80)** je TAP u resetu: JTAG uređaja pripada AMD okruženju. Kasnija verzija može doći do TAP-a preko BSCAN
  primitive.

## Zrnatost isključivanja (Q-032)

Isključuje se celo polje. Loš niz tada odnosi i susedni ispravni niz i ceo SRAM polja. Isključivanje po nizu bi dalo
više čipova sa većim brojem aktivnih nizova, ali raspoređivač i kompajler moraju da znaju za polje sa jednim nizom. Odluka
dolazi posle modela prinosa za 14 nm, sa gustinom defekata od livnice.
