# P-019: plan taktova i prelazi između domena

Predlog, nije zamrznuto. 19. dec 2026. Kratak zapis je u `DECISIONS.md` (P-019, Q-033).

## Polazište

RTL K1 do sada ima jedan takt (`clk`) i `lint_cdc.py` proverava da svi blokovi rade na njemu. Prelazi na druge
taktove postojali su samo na FPGA, u AMD okruženju (SmartConnect, NoC), dakle van našeg koda. P-018 je dodao drugi takt
(`tck`, JTAG) i prvo pravilo za prelaze. Pravi čip ima kupljeni IP sa sopstvenim taktovima, pa prelaze moramo
projektovati sami. Ovaj dokument kaže koji su domeni, gde su granice i kojim blokovima se prelazi.

## Domeni u proizvodu

| Domen | Šta radi na njemu | Učestanost (procena) | Granica i blok za prelaz | Stanje u RTL-u |
| --- | --- | --- | --- | --- |
| `clk` | polja (jezgro, MX, VPU, STU, DMA, SRAM), tri mreže, jedinica barijera, upravljač CVA6 | ~1,0–1,15 GHz | — | postoji |
| `mc_clk` | kontroleri LPDDR5X (kupljeni IP), strana prema PHY-ju | delić brzine prenosa memorije, zavisi od IP-a | 8 portova na ivici mreže, `xcry_afifo` | **urađeno** (`MC_ASYNC = 1`) |
| `pcie_clk` | PCIe kontroler (kupljeni IP), korisnički takt | 250–500 MHz, zavisi od generacije i širine | magistrala domaćina `h_*`, `xcry_afifo` u omotaču kontrolera | sledeći korak |
| `k1l_clk` | MAC za K1-link (512-bitni AXI-Stream) | ~400 MHz za 200G (procena) | strana MAC-a u `xcry_k1link.v`, `xcry_afifo` | sledeći korak |
| `tck` | JTAG TAP | do ~50 MHz | `xcry_sync2`, kvazi-statični prelazi (P-018, R4) | urađeno |

Referentni takt i PLL (kupljeni IP) daju `clk` i ostale. Učestanosti su procene dok se ne izabere IP.

## Pravila

- **C1. Jedan unutrašnji domen.** Sve što projektujemo sami radi na `clk`. Novi domen uvodi samo kupljeni IP ili JTAG.
- **C2. Dva bloka za prelaz, nijedan treći.** Tok podataka sa više bita (flitovi, magistrale) prelazi samo kroz
  `xcry_afifo`. Pojedinačni bitovi i kvazi-statične reči prelaze kroz `xcry_sync2`. Oba bloka su napisana jednom i
  provereni su; `xcry_afifo` i formalno (dole).
- **C3. Reset u svakom domenu.** Reset je sinhron sa svojim taktom. U drugi domen se unosi kroz `xcry_sync2`
  (u RTL-u: `mc_rst`) i mora trajati najmanje 3 takta najsporijeg domena.
- **C4. Provera alatom.** `lint_cdc.py` dozvoljava ivicu drugog takta samo u fajlovima tih blokova
  (`xcry_dft.v`: `tck`; `xcry_afifo.v`: `wclk`, `rclk`) i proverava iskaz po iskaz da signali TAP-a idu samo kroz
  sinhronizator (R4). Svaki novi domen dodaje svoje pravilo isto tako.
- **C5. Kod DSP-a** se CDC proverava komercijalnim alatom (SpyGlass ili Jasper CDC) kao potvrda, uz spisak namernih
  prelaza iz ovog dokumenta kao ulaz (kriterijum predaje, ICD-3).

## `xcry_afifo`

Klasičan asinhroni FIFO (Cummings, SNUG 2002): binarni i Grejev pokazivač u svakom domenu, Grejev pokazivač druge strane
preko `xcry_sync2`. Između dva uzorka menja se samo jedan bit Grejevog koda, pa uzorak uzet tokom promene daje staru ili
novu vrednost. Obe su bezbedne: `full` i `empty` mogu ostati postavljeni koji takt duže, ali nikad ne puste upis u pun ili
čitanje iz praznog FIFO-a. Interfejs je valid / ready na obe strane, dubina 2^AW.

### Formalna provera (`formal/run_afifo.py`, `results/formal_afifo.md`)

Harnes `formal/afifo_fv.v`: W = 4, dubina 4, oba takta i svi ulazi slobodni. Jedina pretpostavka je da svaki takt ima
ivicu najmanje svakih 6 globalnih koraka, što znači bilo koji odnos taktova do 3 : 1 u oba smera. Tvrdnje:

| | Tvrdnja |
| --- | --- |
| A1, A2 | Grejevi pokazivači su uvek kod binarnih |
| A3 | nikad više od 4 reči |
| A4 | prihvaćen upis nikad ne prepuni FIFO |
| A5 | prihvaćeno čitanje nikad ne čita iz praznog |
| A6–A8 | sinhronizovani pokazivači kasne, nikad ne prednjače (pomoćne tvrdnje za indukciju) |
| podaci | reč upisana na simboličkom mestu `f_ptr` je baš reč koja se tu pročita |

| Provera | Rezultat |
| --- | --- |
| BMC od reseta, 40 koraka | prolazi |
| k-indukcija, dubina 16 | **uspešna**: zajedno sa BMC-om to je dokaz za svako dostižno stanje |
| cover | FIFO se napuni, i pun ima reč za čitanje (dokaz nije prazan) |
| negativna provera (`XCRY_AFIFO_BUG_NOFULL`: upis ne gleda `full`) | BMC nalazi prepunjavanje, A3 i A4 padaju, kako treba |

Alat: `yosys-smtbmc` sa z3, iz Yosys paketa. SymbiYosys nije korišćen (nije u paketima sistema).

Šta dokaz ne pokriva: metastabilnost se ne modeluje, nego se pretpostavlja ono što Grejev kod garantuje (uzorak je stara
ili nova vrednost). To je standardni pristup. Fizički deo, odnosno dva flip-flopa sinhronizatora sa vremenom da se
smire, rešava DSP biranjem ćelija sinhronizatora i ograničenjima (`set_max_delay` / `set_false_path` na prelazima).
Odnos taktova veći od 3 : 1 nije dokazan; dizajn ne zavisi od odnosa, ali dokaz sa većim odnosom traži veću dubinu.

### Simulacija (`tb_afifo.v`)

Tri para taktova (pisanje 3× brže, čitanje 3,3× brže, skoro jednaki sa klizanjem faze), nasumični valid i ready: po
3.000 reči, sve stižu tačno jednom i po redu.

## Prelaz na portovima memorijskih kontrolera (`xcry_chip.v`, `MC_ASYNC`)

Sa `MC_ASYNC = 1` svaki od 8 portova na ivici mreže ima četiri `xcry_afifo` (podaci ka kontroleru, podaci iz kontrolera,
zahtevi za čitanje, potvrde), a model kontrolera (`xcry_mc_stub`) ili izloženi portovi `mc_*` rade na `mc_clk`. Sa
`MC_ASYNC = 0` (podrazumevano, FPGA, dosadašnji testovi) ponašanje je kao pre.

Regresija čipa (`cosim_units.py chip`, 8 programa protiv xcrysim-a): sa `MC_ASYNC = 0` rezultati su identični stanju
pre P-019; sa `MC_ASYNC = 1` i `mc_clk` od 1,37 ns naspram 1 ns rezultati u SRAM-u i LPDDR5X su bajt po bajt isti kao bez
prelaza, a menja se samo broj taktova (tabela u `results/mc_async.md`).

### Napomena za proizvod: prelaz na užoj magistrali

U modelu se prelazi ceo flit mreže podataka (1.621 bit). To je 8 portova × 4 mesta × ~3.400 bita, oko 110 hiljada
flip-flopova, što na 14 nm iznosi reda pola mm² (procena). U proizvodu je jeftinije preći tamo gde je magistrala uža:
posle mosta flit → AXI (kao `xcry_mc_axi.v` na FPGA), na AXI portu kontrolera od 256 ili 512 bita, ili koristiti
asinhroni AXI most koji dolazi uz kontroler. Pravilo C2 važi i tada; menja se samo mesto. Odluka ide uz izbor IP-a.

## Otvoreno

- `pcie_clk` i `k1l_clk` u RTL-u (isti blok, granice su opisane gore).
- Dubina FIFO-a za punu propusnost: 4 je dovoljno za ispravnost, a za pun protok mora da pokrije kašnjenje povratne
  informacije (oko 2 takta sinhronizatora u svakom smeru plus po takt registra). Meriti propusnost po portu kad se izabere
  kontroler.
- Q-033: jedan `clk` za ceo čip ili takt po polju.
