# CRYODYNE™ — istorija odluka

Jedan unos po odluci: datum, odluka, obrazloženje, posledice. Odluka se ne menja tiho: ako se
promeni, dodaje se novi unos koji se poziva na stari. Otvorena pitanja su na kraju.

## Odluke

**D-001 · 12. nov 2026 · Tehnološki čvor i put do silicijuma**
Čvor 22/28 nm. MVP u tri stepenika: simulator → FPGA → MPW test čip.
*Zašto:* pristupačna cena maski i MPW krugova za startap; zreli PDK-ovi.
*Otvoreno uz to:* test čip na 130 nm kao jeftina prva provera i kasniji prelaz na napredniji čvor.

**D-002 · 22. nov 2026 · Ciljni skup algoritama**
Hibridi linearne rekurencije (Mamba-2, Gated DeltaNet, KDA) sa retkom softmax atencijom (GQA/MLA)
i MoE-om. Opšta jedinica za rekurenciju, ne „Mamba-2 čip". Rezerva u programabilnom delu za
operacije nad kodnim knjigama (NCM).
*Zašto:* hibridi su glavni tok otvorenih modela; primitivi se brzo menjaju.
*Izmenjeno:* deo o formatima brojeva zamenjen odlukom D-004.

**D-003 · 23. nov 2026 · Prvi proizvod**
Prva izlazi kartica za radne stanice; serverska kartica kasnije, od istog silicijuma
(po uzoru na Tenstorrent Blackhole). Veze čip–čip postoje na čipu i kad ih jeftinija kartica ne izvodi.
*Zašto:* preko kartice za radne stanice se razvija softver čipa; prodaja počinje ranije.
*Zamenjuje:* ranije (12. nov) izabranu serversku karticu kao prvi proizvod.

**D-004 · 29. nov 2026 · Bez BitNet/ternarnih i sub-1-bit formata**
Primarni formati: FP8 i 4-bitni blok-formati (MXFP4, NVFP4); INT8 kao rezerva.
Ternarni i sub-1-bit putevi se ne projektuju u prvoj generaciji.
*Zašto:* ternarni modeli još nisu dokazani na velikoj skali; jedini stvarni nativni model je BitNet 2B.
*Posledice:* oko 2.5 puta više bajtova težina po tokenu nego sa ternarnim formatom; kartica za
radne stanice treba 48–64 GB umesto 32 GB; korak 4 modeluje MX dekompresiju i FP8/FP4 množače.
*Zamenjuje:* ternarni format kao primarni iz D-002 (22–24. nov).

**D-005 · 29. nov 2026 · Skup opterećenja v0.2**
P6 (BitNet) izbačen; dodat P7 (grananje stanja: 8 grana iz zajedničkog prefiksa, za agente,
world modele i spekulativno dekodiranje); formati P1, P2, P5 → MXFP4, D3 → FP8; osnovna kartica 48 GB.

**P-001 · 30. nov 2026 · Kandidat arhitekture K1 rev B (predlog, nije zamrznuto)**
16 polja (sistolički niz 64 × 64, vektorska jedinica, 2–3 MB SRAM, Snitch), 128 TFLOPS FP8,
32–48 MB SRAM, LPDDR5X 512 bita na dve ivice čipa, mreža na čipu 4 × 4 sa vezama od 512 bita,
memorijski blokovi na obe ivice sa po 4 ulaza, CVA6 za upravljanje. Detalji: `step2/K1_REVB.md`.
*Zašto:* korak 2a (memorija odlučuje, veliki SRAM ne pomaže) i proračun mreže (raspored sa
jednom ivicom pravi usko grlo od ~200 GB/s na jednoj vezi).

**P-002 · 30. nov 2026 · Plan dve generacije (predlog, nije zamrznuto)**
- *Prva generacija — K1-22 Duo:* dva K1 rev B (22 nm) na kartici, 128 GB, ~1.1 TB/s. Kartica za
  radne stanice; cilj je softver, zajednica i dokaz pamćenja stanja za agente, a ne pobeda nad Apple-om.
- *Druga generacija — K1-16 Duo:* dva čipa na 12/16 nm sa LPDDR5X od 1024 bita po čipu, 256 GB,
  ~2.2 TB/s, ~320 TFLOPS po čipu; verzija za radne stanice i serverska verzija (ECC, pasivno
  hlađenje, spoljne veze). Proizvod koji se takmiči 2029–2030.
*Zašto:* korak 2a (memorija i propusnost odlučuju), proračun mreže, TCO model (`step5b/`):
cenu kartice određuje memorija, ne čip; K1 je ~1.6–1.9× bolji od Mac Studio-a po tokenima/s
po 1000 USD, uz grube pretpostavke.
*Posledica:* D-001 (22/28 nm) važi samo za prvu generaciju; vidi Q-008.

**P-003 · 30. nov 2026 · Gde trošiti površinu za mnogo agenata (predlog, nije zamrznuto)**
- *Prioritet:* računanje za obradu ulaza u K1-16: +50% MAC jedinica (gruba procena ~+40 mm² na
  16 nm) i tok podataka za atenciju sa ciljem efikasnosti ~0,7 (Q-012).
- *Upravljač sesija (session engine), skroman:* deskriptori sesija, tabele KV stranica sa brojačem
  referenci i kopiranjem pri upisu, DMA sa formatima (MXFP4 težine, FP8/NVFP4 KV, FP16 stanje),
  podrška za odloženi upis stanja (MTP), DMA koji sakuplja izabrane KV stranice (Q-011).
- *Stohastičko zaokruživanje pri upisu stanja:* ne ugrađivati unapred. U našem sintetičkom testu
  povećava grešku ~1,3–1,4× (`step1/STATE_PRECISION.md`); odluka posle merenja na pravom modelu.
- *Ne raditi:* stanje svih agenata u SRAM-u (36 MB po agentu ne staje); šifrovanje po sesiji pre
  zahteva kupaca.
*Zašto:* `step2/SWARM_LEVERS.md`. Kada GPU dobije iste softverske mere (FP8 KV, deljenje prefiksa,
MTP, ReplaySSM), prednost K1-16 Duo nad RTX PRO 6000 na 64k pada sa ~2× na ~1,25×; upravljanje
sesijama ne menja rezultat; obe strane ograničava računanje atencije pri obradi ulaza. Dve poluge
iz prvog reda vraćaju ~1,5–1,8× i uz bolju atenciju na GPU-u (procena simulacije).
*Ispravka:* odloženi upis stanja nije razlika K1 prema GPU-u, jer postoji softverski (ReplaySSM).

**P-004 · 30. nov 2026 · K1-16 rev C kao kandidat druge generacije (predlog, nije zamrznuto)**
Po čipu: 32 polja (mreža 8 × 4), dva sistolička niza 64 × 64 po polju, ~640 TFLOPS FP8 i
~1280 TFLOPS FP4 × FP4, vektorska jedinica ≥ 128 op/takt po nizu sa jedinicom za exp2,
obavezno preklapanje faza i senka registara, ~80 MB SRAM, LPDDR5X 1024 bita i 128 GB, skroman
upravljač sesija (P-003), bez State Fabric-a kao skladišta stanja. Kartica Duo: 256 GB, ~1,3 PFLOPS FP8.
Detalji: `step2/K1_REVC.md`.
*Zašto:* ispravka (RTX PRO 6000 ima 1008, a ne 500 TFLOPS FP8) pokazuje da K1-16 Duo iz P-002
gubi (~0,7–0,8×). Rev C daje ~1,33× (8k), ~1,54× (64k, deljeni kontekst), ~2,0× (64k, pojedinačni
kontekst) nad RTX PRO 6000 kad oba imaju isti softver i FP4; po dolaru ~1,1–1,7×.
*Rizik:* preostale nepoznanice pomeraju odnos za ~−40% do −50% naniže i +20% do +50% naviše; najgora kombinacija daje ~0,75×.
*Menja:* deo P-002 o drugoj generaciji (320 TFLOPS po čipu nije dovoljno).

**ISPRAVKA · 30. nov 2026 · Računanje RTX PRO 6000**
U `step2/variants.yaml` je bilo 500 TFLOPS FP8; tačno je 1007,6 (FP4 2015). Pogođeni su
zaključci u Q-009, Q-010, P-002, `SWARM_LEVERS.md` i `BENCHMARK_AGENT.md` gde se K1 poredi sa RTX
PRO 6000 u obradi ulaza. Dekodiranje (ograničeno memorijom) i TCO po tokenima/s skoro se ne
menjaju (`step5b`: RTX 252 tok/s, isto kao ranije). Rezultati su ponovo izračunati.

**P-005 · 5. dec 2026 · Kartica Duo radi u zajedničkom režimu (predlog, nije zamrznuto)**
Oba čipa rade i obradu ulaza i dekodiranje; model se deli po slojevima (PP) kao podrazumevani način,
po ekspertima (EP) kao rezervni. Veza C2C ≥ 64 GB/s u svakom smeru.
*Zašto:* `step7/disagg_sim.py` — statička podela uloga (čip A obrada ulaza, čip B dekodiranje) sa dva
ista čipa daje 0,32–0,70× agenata u odnosu na zajednički rad, jer čip za dekodiranje ima pola propusnosti
i pola mesta za sesije. `step7/c2c_model.py` — EP traži ~18 GB/s prosečno (vrh ~53) na 8k, PP < 0,2 GB/s.
*Srodni rad:* DUET (UW-Madison, arXiv 2603.15530) razdvaja faze na **različite** pakete; za nas bi to
imalo smisla tek sa posebnim čipom za dekodiranje (Q-017).

**P-006 · 8. dec 2026 · K1-22 rev D: ciljna arhitektura na 22 nm (predlog, nije zamrznuto)**
Čip D-48 (24 polja, 48 nizova 64 × 64, ~354 TF FP8, LPDDR5X 1024 bita, ~384 mm²), dva proizvoda od istog
silicijuma: Duo kartica (128 GB) i Quad uređaj (256 GB, sa domaćinom). 64 GB po čipu.
*Zašto:* `step2/revd_22nm.py` — na 22 nm cilj od 1,5× nad GPU-om iz 2029 nije dostižan ni sa 4 čipa i ~1,1 kW;
po dolaru rev D drži 1,0–1,7× nad tim GPU-om i 1,5–2,4× nad današnjim RTX PRO 6000 (16.000 USD, dec 2026).
Zamenjuje K1-22 Duo na rev B iz P-002 kao prvu generaciju. Detalji: `step2/K1_REVD_22.md`.

**D-009 · 11. dec 2026 · NoC čipa D-48: veze i portovi kontrolera od 192 B/takt**
Veze mreže na čipu i port svakog od 8 LPDDR5X kontrolera prema mreži imaju po 192 bajta po taktu u svakom smeru
(ISA 0.3.2; ranije 64 B/takt).
*Zašto:* model zagušenja u `isa/xcrysim/noc.py`: sa 64 B/takt mreža propušta 509 B/takt kada svih 24 polja čita
iz LPDDR5X, što je 42 % od 1.213 B/takt. Sa 192 B/takt propušta 1.199 B/takt (99 %). Bez toga GEMM pada sa 97 %
na 66 % iskorišćenja, a MoE i dekodiranje bi bili oko 2,3 puta sporiji (`isa/CHANGES_v0.3.2.md`).
*Posledice:* širi ruteri i žice; površinu treba proceniti sintezom i dodati u model površine.
Odlučio Uroš na predlog.

**D-010 · 11. dec 2026 · Bez BF16 u ćeliji sistoličkog niza; BF16/FP16 kao FP8 hi/lo u 3 prolaza**
Ćelija oba niza računa samo FP8 (i FP4). Operandi BF16/FP16 dele se na FP8 hi i lo deo sa skalom po tenzoru, a
proizvod se računa u 3 prolaza (hi·hi + hi·lo + lo·hi) sa FP32 akumulacijom (`mx_16bit_passes: 3`, ranije 2).
*Zašto:* model preciznosti `isa/xcc/precision.py` (GDN prefill, 256 tokena): hi/lo daje 0,30 % greške izlaza
prema 0,55 % za BF16 u svim nizovima i 9,9 % za BF16 samo u MX1; BF16 u ćeliji košta +36 % površine PE,
oko 46 mm² po čipu na 22 nm (sinteza, ASAP7).
*Posledice:* rekurentni prefill ~+35 % taktova po glavi, attention prefill ~+30 %, ceo prefill modela oko +2 %.
ISA treba režim MX.ST „residual“ (upis fp8(Y·s − fp8(Y·s))) i podelu BF16 ulaza na VPU-u: stavka za 0.3.3.
Odlučio Uroš na predlog (opcija C).

**D-011 · 11. dec 2026 · PE sa FP4 2× ostaje u modelu površine (96,6 µm²)**
Model površine (`step2/revd_22nm.py`, `pe_um2_asap7 = 96.6`) i dalje računa ćeliju FP8 sa dvostrukom brzinom za
FP4 (sinteza iz step3), a ne samo FP8 ćeliju iz D-010 (75,2 µm², oko 36 mm² manje po čipu).
*Zašto:* težine sve češće dolaze u FP4 (NVFP4, MXFP4), a FP4 prepolovljava saobraćaj prema memoriji; ćelija koja FP4
množi dvostruko brže čuva tu mogućnost.
*Posledice:* procena čipa D-48 ostaje 384,5 mm² bez akumulatora (centralno ~415 mm² sa akumulatorima i portovima).
ISA 0.3.x i model agenata još pretpostavljaju FP4 brzinom FP8 (`k1_fp4x2 = False`): to je stavka 28 u `isa/TASKS.md`.
Odlučio Uroš (stavka 24).

**D-012 · 11. dec 2026 · Ograničenje spojenog prefill-a zavisi od posla**
Rasporedivač ograničava spojeni prolaz obrade ulaza na 2.048 tokena samo kada agenti donose duge krugove
(≥ 2.048 novih tokena) ili kada korak dekodiranja pređe 50 ms; inače nema ograničenja. Hladan početak se ne broji.
`step2/swarm_sim.py`: `pf_policy = "adaptive"` (podrazumevano u `revc_sensitivity.BASE`).
*Zašto:* fiksno ograničenje pomaže dugim krugovima (D-48 Duo 8k: 136 → 152 agenta), a šteti kratkim sa alatima
(320 → 264); prilagodljivo daje oba: D-48 Duo 152 / 72 / 320, D-64 Duo 216 / 104 / 448 (8k / 64k / alati).
*Posledice:* samo softver rasporedivača. Odlučio Uroš na predlog (stavka 25).

**D-013 · 11. dec 2026 · Blokovi FP4 skala za težine idu duž K (raspored N × K)**
FP4 težine za `MX.LDW` čuvaju se u rasporedu T, kao N × K (kao `weight` u PyTorch-u `Linear`), pa blok od 32
(MXFP4) ili 16 (NVFP4) elemenata sa zajedničkom skalom ide duž dimenzije sabiranja K, po OCP MX konvenciji.
`MX.LDW` sa FP4 deskriptorom bez rasporeda T je greška (`mx_fp4_kblocks: true` u `isa/xcry.yaml`). Aktivacije
ostaju M × K, blokovi su i tamo duž K.
*Zašto:* u RTL-u (stavka 20c) ćelija drži dve težine iz redova 2r i 2r+1. Sa blokovima duž N te dve težine imaju dve
skale, pa ćelija treba dva pomerača: 140,0 µm² (ASAP7), +45 % prema modelu, oko +73 mm² po čipu D-48 na 22 nm.
Sa blokovima duž K obe težine dele skalu, jedan pomerač je zajednički sa FP8 putanjom: 96,8 µm², koliko model
površine (D-011) i pretpostavlja. Taj raspored je i standard za MX formate, pa se težine iz PyTorch-a ne preuređuju.
*Posledice:* xcrysim čita i piše FP4 u rasporedu T; RTL ćelija `FP4X2 = 2` je bit po bit ista kao xcrysim
(`isa/rtl/cosim.py check_fp4`). Kompajler (stavka 31) pakuje FP4 težine kao N × K. Odlučio Claude na Uroševo
ovlašćenje („odluči kako misliš da je najbolje“, stavka 38).

**D-014 · 11. dec 2026 · Dvostruka brzina FP4 samo za MXFP4; NVFP4 se prevodi u MXFP4**
`MX.LDW` sa 128 × 64 FP4 težina i `MX.MM` sa K ≤ 128 rade samo kada su oba operanda MXFP4 (skale E8M0, blok 32).
NVFP4 ostaje na brzini FP8 (K ≤ 64) i nije u RTL ćeliji; kompajler unapred prevodi NVFP4 težine u MXFP4, a
aktivacije piše nova instrukcija `VQUANT.MX4`.
*Zašto:* NVFP4 skale su E4M3, pa bi ćelija množila i mantise skala: 145–155 µm² (ASAP7) umesto 96,8 µm² (+50–60 %,
oko +82 do +99 mm² po čipu D-48 na 22 nm). Kod MXFP4 skala je samo pomeranje.
*Posledice:* stavka 32 meri tačnost MXFP4 (a ne NVFP4) aktivacija; ako MXFP4 izgubi previše, ponovo otvoriti.
Odlučio Uroš na predlog (stavka 39).

**D-015 · 11. dec 2026 · Epilog pražnjenja: osnovna traka po koloni + deljene exp / 1/x jedinice**
Svaka od 64 kolone niza ima osnovnu traku epiloga `MX.ST`: skala, colscale i skala reda sa množačima preciznosti
BF16, bias i resid sa FP32 sabiračem, i konverziju u FP8 / BF16. exp i 1/x (online softmax, NORM, SiLU, GELU) deli
16 traka po nizu, sa 4 takta po redu samo za te redove.
*Zašto:* sve jedinice u svakoj traci su ~141 mm² po čipu D-48 na 22 nm. Ovako je ~40 mm²: osnovne trake 1,17 mm²
(ASAP7, množač BF16 18 µm² prema 273 µm² za FP32), deljene trake 3,13 mm², stabla reda 0,37 mm².
*Posledice:* model površine (`step2/revd_22nm.py`) dobija `epi` = 97.300 µm² ASAP7 po nizu (~40 mm² za D-48).
Redovi sa softmax-om ili aktivacijom u epilogu traju 4 takta umesto 1 (xcrysim: stavka 48). RTL (20a/20b) prati.
Odlučio Uroš na predlog (stavka 45).

**D-016 · 11. dec 2026 · Epilog: 32 deljene exp / 1/x trake po nizu (2 takta po redu)**
Dopuna D-015: exp i 1/x deli 32 od 64 traka, pa red sa online softmax-om, NORM-om, SiLU ili GELU traje 2 takta u
pražnjenju (`epi_shared_cycles: 2`).
*Zašto:* sa 16 traka (4 takta) attention prefill je sporiji 17 %, GQA 16 %, a D-48 Duo pada sa 200 / 88 / 384 na
192 / 80 / 384 agenata (D-64 Duo 272 / 128 → 256 / 112). Sa 32 trake: +5 %, D-48 Duo ostaje 200 / 88 / 384.
*Posledice:* epilog ~67 mm² po čipu D-48 (162.500 µm² ASAP7 po nizu); u modelu agenata efikasnost atencije
K1 0,80 → 0,76 (merenje +5 %). Odlučio Uroš na predlog (stavka 66).

**D-017 · 11. dec 2026 · Port pražnjenja MX niza 128 B (2 SRAM linije po taktu)**
`MX.ST` piše red akumulatora kroz port od 128 B po nizu, pa red od 64 FP32 vrednosti traje 2 takta (BF16 i FP8: 1).
*Zašto:* sa portom od 64 B (RTL faze 1) FP32 red traje 4 takta i GDN chunked prefill je sporiji 11 % (108,8 → 121,0
takta po tokenu); sa 128 B samo 0,9 % (109,8), uz jedan SRAM port više po nizu umesto tri za 256 B.
*Posledice:* xcrysim `mx_drain_port_bytes: 128`; RTL drain (xcry_mxu.v) piše dve linije po taktu. Odlučio Uroš na
predlog (stavka 50).

**D-018 · 12. dec 2026 · Veza čip–čip: K1-link nad dva okvira (sirov 32G i Ethernet 100GBASE-R), bez RoCEv2**
Jedan višeprotokolni SerDes od 32G po liniji i jedan sloj veze K1-link (zaglavlje 16 B, redni brojevi, Go-Back-N,
krediti, 2 virtuelna kanala; specifikacija `isa/K1LINK.md`). Okvir ima dva načina: **sirov** (32G, 128b/130b) unutar
kartice i **Ethernet** 100GBASE-R (4 × 25,78G, RS-FEC) na kablovima i kroz svič; kroz svič se uključuje i ponavljanje od
kraja do kraja. Čipovi kartice se adresiraju kao do sada (broj čipa u adresi, NOC.* / DMA.2D); čvorovi van kartice samo
preko `DMA.NET` (16-bitni broj čvora u CSR `xcry_netdst`). RoCEv2 / UEC ne u prvoj generaciji.
*Zašto:* `step7/eth_c2c.py`, `docs/eth_c2c/` — unutar Duo / Quad sve opcije imaju rezervu; Ethernet +2,1 mm² na 14 nm,
agenti po vatu −0,1 %; sa tri porta iznad Quad-a mora svič, kroz koji prolazi samo Ethernet okvir; test čip se
priključuje na običan 100G NIC. RoCEv2 ~+12 mm² više, 1–3 M USD ili ~40 nedelja RTL-a i ~30 nedelja softvera.
*Posledice:* task 37a dobija K1-link (78) i V80 prototip preko Ethernet MAC-a (80); upit za IP (79). Zamenjuje P-007.
Odlučio Uroš 12. dec 2026 na predlog (stavka 77).

**D-019 · 17. dec 2026 · Rev E: jedinica za rotaciju sa 16 traka i port za upis DMA od 64 B**
Jedinica za rotaciju ključeva (`xcry_rope.v`, instrukcije DMA.ROPE / DMA.ROPE2 iz `Xcry_Zkvrot`) u polju čipa
K1-14rE-96 ima **16 traka** (parova po taktu, `LANES` = 16), a izlaz ide kroz postojeći port za upis DMA u SRAM polja
od **64 B** po taktu (`WB` = 64). `LANES` i `WB` ostaju parametri RTL-a; xcrysim: `kvrot_pairs_per_cycle: 16`,
`kvrot_write_bytes_per_cycle: 64`.
*Zašto:* `isa/CHANGES_v0.4.5.md` §7 — sinteza (Yosys + ASAP7, izmereno) daje 55,5 k µm² po polju za 16 traka i
81,0 k µm² za 32; uz skaliranje iz repozitorijuma (procena) ~11,4 i ~16,6 mm² po čipu na 14 nm (48 polja). 32 trake
pomažu samo punom RoPE-u na glavi D = 128 (1,33× → 1,24× u koraku polja) i to tek uz put za upis od 128 B u SRAM,
koji nije napravljen; na D = 512 oba izbora daju 1,01×.
*Posledice:* stavka 85 zatvorena za trake i port. Otvoreno ostaje: manja jedinica (BF16 trake, baferi po koraku,
§7.3; ne radi se bez nove odluke), poređenje taktova sa jednačinom (2) i podrška u `xcc`. Vratiti se na 32 trake ako
modeli za koje se čip prodaje većinom koriste pun RoPE na glavama D = 128.
Odlučio Uroš 17. dec 2026 na predlog (stavka 85, §7.4).
*Dopuna (17. dec 2026, stavka 85, Uroš: „Dopuni model“):* brojevi 1,33× → 1,24× u „Zašto“ dolaze iz jednačine (2), koja
ne računa čitanje redova iz SRAM-a. RTL (21 merenje, `isa/rtl/results/rope_model.md`) troši oko 4 takta po redu na čitanje x,
cos i sin, sa 16 i sa 32 trake podjednako. Sa jednačinom (3), sada podrazumevanom u xcrysim-u, 32 trake ne donose ništa ni na
D = 128 (V2D 1,47× u oba slučaja, jedno polje), pa odluka ostaje i jača; razlog da se na 32 trake vrati pada.

**P-008 · 12. dec 2026 · Domaćin na čipu za serversku generaciju (predlog, nije zamrznuto)**
Serverska varijanta K1 (14/16 nm) dobija grupu od 8 aplikacionih RISC-V jezgara (RVA23, IOMMU, L3 4–8 MB) koja
pokreće Linux i preuzima ulogu domaćina; memorija domaćina je 8–16 GB iz LPDDR5X čipa, mreža kroz Ethernet okvir
K1-link. CVA6 ostaje upravljač čipa i koren poverenja. Kandidat za jezgro XiangShan Kunminghu (otvoren), uz
arhitekturu nezavisnu od jezgra (AXI/CHI + RVA23). Ne važi za D-48 (prva generacija).
*Zašto:* Quad gubi ARM modul, 32 GB memorije domaćina i NIC (~690 USD, ~10% BOM-a; neto ~570–630 USD uz dodatnu
površinu, procena); uređaj postaje samostalan čvor bez zavisnosti od nabavke x86/ARM procesora; rek bez
klasičnih servera; mesto za sloj pravila za pozive alata. Cena (procena): ~45–75 mm² i ~15–30 W na 14/16 nm,
~6–12 meseci integracije. Alati agenata ostaju na posebnim procesorskim serverima. Upravljanje sesijama ne
menja broj agenata (`SWARM_LEVERS.md`), pa dobitak nije u protoku. Detalji: `step2/P008_DOMACIN_NA_CIPU.md`.

**P-009 · 12. dec 2026 · Politika verzija Xcry ISA i profila polja (predlog, nije zamrznuto)**
Verzioniše se dvoje: ISA (instrukcije, numerika, CSR, deskriptori, pravila redosleda) i profil polja (T1 za rev D:
2 niza 64 × 64, 2,5 MB SRAM u 32 banke, v0–v31 po 64 × FP32, td0–td7, 32 semafora, RV32IMF). Xcry 1.0 i T1 se zamrzavaju
pri zamrzavanju RTL-a prvog čipa (kandidat 0.9 za FPGA/MPW). U okviru 1.x: ništa se ne menja ni uklanja, rezultati su
bit po bit isti (xcrysim je referenca), nove instrukcije samo kao imenovana proširenja (`Xcry_Z*`), svaka nepoznata
instrukcija izaziva ILLEGAL, mogućnosti se otkrivaju preko `xcry_isa` (0x7CC) i `xcry_tprof` (0x7CD) i proverava ih
drajver pri učitavanju. Vreme nije deo ISA: kod ispravan samo zbog vremena nije ispravan. Nov profil polja (T2) nije
nova ISA, nego ponovno prevođenje tela jezgara iz posrednog oblika (Q-025). `isa/tests` postaje test usklađenosti.
*Zašto:* bez toga pravilo iz Q-025 („AOT do nivoa polja“) ne važi i kupčevi modeli zastarevaju sa svakom revizijom.
Uzor: RISC-V profili, NVIDIA PTX. Detalji: `isa/XCRY_VERZIJE.md`.
*Urađeno (Xcry 0.4.0):* koraci 1–3 (CSR, `tile_profile`, ILLEGAL za nedodeljene reči), `isa/CHANGES_v0.4.0.md`.

**P-010 · 13. dec 2026 · Rezerva u projektu i stavke za kasnije dorade (predlog, nije zamrznuto)**
Rezerva površine i snage dok se arhitektura menja, kao parametri modela (`revd_22nm.PHYS`: jedinstvena `margin_area` /
`margin_power` ili po bloku `margin_blocks`, `margin_unalloc`, `margin_power_parts`; podrazumevano 0). Rezerva po bloku
se izvodi iz statusa u `PRETPOSTAVKE.md` (provereno 3 %, izmereno u modelu 10 %, procena 20 %, nepoznato 30 %, plus 5 %
neraspoređeno). Stavke: rezervne ćelije za ispravke samo metalom (zahtev za DSP), rezervni priključak NoC-a i adresni
prostor (sada), izvodi kućišta PCIe/OAM, rezerva napajanja kartice do ~600 W, osigurači i registar ispravnih polja (sada).
*Zašto:* `step2/margin.py` — rezerva površine je jeftina (+0,5–1 % cene kartice), rezerva snage nije: po statusu D-64 Duo
na 1,15 GHz ide na ~612 W, iznad 600 W; domaćin iz P-008 (45–75 mm²) sam pojede 56–114 % cele rezerve po statusu, pa se
o njemu odlučuje izričito. Detalji: `step2/P010_REZERVA.md`.

**P-011 · 13. dec 2026 · Kapacitet memorije kao parametar proizvoda; VPU paralelno sa nizovima (predlog, nije zamrznuto)**
(1) Kapacitet LPDDR5X po kartici je parametar proizvoda, uz istu propusnost: Quad-256 (64 GB po čipu) za srednje modele,
Quad-512 za velike. U modelu (Qwen3-Next 80B A3B, deljeni prefiks) roj zauzima 57–94 GB od 512 GB; Quad-256 ima iste agente
uz ~41 % nižu cenu: 54,6 / 35,4 / 135 agenata na 1.000 USD (8k / 64k / alati), 1,5–1,7× GPU od 9.000 USD; bez deljenog
prefiksa 1,6 / 4,1 / 3,0×. (2) Raspoređivanje u polju dozvoljava da VPU (rekurencija u generisanju) i nizovi (obrada ulaza)
rade istovremeno nad različitim agentima; +18 % u 64k. Proveriti u xcrysim.
*Zašto:* `step2/FAZE_I_POLUGE.md` — bolje korišćenje računanja (MTP, VPU, atencija, rekurencija) ne menja odnos prema GPU-u
(ostaje ~0,9–0,96), a prazan kapacitet je najveći trošak kartice. *Provera:* cene i dostupnost paketa LPDDR5X za 64 GB po čipu
na 8533 MT/s; analiza sa većim modelom.
*Dopuna (13. dec 2026), merenje deljenja (`step2/prefix_share.py`, tragovi Mooncake/Kimi):* u produkcionom tragu alata i agenata
zajedničko je ~3.000 tokena po zahtevu (35 % tokena), a ne ceo početni kontekst kao u modelu. Sa tim deljenjem Quad-256 i dalje
ima iste agente kao Quad-512 u 8k i alatima (480 / 1152; u 64k 240 prema 256): 48,2 / 24,1 / 115,7 na 1.000 USD, 1,5 / 4,5 / 2,5× GPU
od 9.000 USD. Za Quad-256 nije presudno deljenje, nego veličina modela.
*Dopuna (13. dec 2026), veličina modela (`step2/VELICINA_MODELA.md`, `step2/model_size.py`):* za Qwen3 235B (~125 GB) i Qwen3.5 397B
(~212 GB) Quad-256, -512 i -1024 imaju isti broj agenata (osim 397B uz kratko deljenje u 64k) — za velike modele ograničava brzina po
tokenu, ne kapacitet. Pravilo: do ~150 GB težina u MXFP4 Quad-256; 150–230 GB Quad-256 za kratke ili deljene kontekste, inače Quad-512;
Quad-1024 bez smisla. DeepSeek-V3 671B ne stiže kriterijum na jednoj kartici (Q-026). Hibridni modeli daju K1 najviše (397B hibrid:
2,4× više agenata od 235B sa čistom atencijom).

**P-012 · 13. dec 2026 · Sažimanje KV keša opštim primitivama; RoPE u DMA kao opciono proširenje (predlog, nije zamrznuto)**
Jezgro Xcry ISA se ne menja: porodica metoda koje spajaju stavke KV keša (SGF iz arXiv 2612.17084, CaM, KVMerger, D2O)
koristi postojeće `DMA.GATHER` / `DMA.SCATTER`, red `bias` u epilogu `MXn.ST` kao log(masa) po stavci (pre online
softmax-a) i VPU za težinsko spajanje. Rezervisano je ime opcionog proširenja **Xcry_Zkvrot** (rotacija ključeva u DMA
prenosu); bit u `extensions` se ne dodeljuje dok merenje ne pokaže potrebu (Q-027). Nijedna instrukcija se ne vezuje za
SGF; pre hardverske putanje za ovu porodicu metoda pregled patentne prijave SemGrav-a.
*Zašto:* `isa/tests/test_kvcomp.py` — spajanje m istovetnih ključeva uz `bias` = log(m) daje iste težine kao m nespojenih;
gather → spajanje → scatter radi bez nove instrukcije; RoPE na VPU-u 17 taktova po ključu (ista pozicija) i 22 (pozicija po
ključu), d = 128. Procena: za 3 globalna sloja sa 1 KV glavom RoPE nije usko grlo (~305 hilj. tok/s po čipu); sa 4 KV glave i
d = 256 (~38 hilj. tok/s) dolazi do granice DRAM-a (~59 hilj. tok/s za polje od 18,5 MB) i takmiči se sa rekurencijom (P-011).
Detalji: `step2/P012_KV_SAZIMANJE.md`.
*Ispravka (13. dec 2026, merenje za Q-027):* poređenje „~305 hilj. tok/s naspram granice DRAM-a“ je bilo pogrešno postavljeno.
Ceo korak dekodiranja globalnog sloja u xcrysim-u (`step2/Q027_POLJE_DEKODIRANJE.md`) daje odnos po stavci ~4 : 1 (RoPE na
VPU-u ~22 takta, čitanje FP8 stavke iz LPDDR5X ~5), nezavisno od broja slojeva i KV glava: sa RoPE-om na VPU-u globalni sloj je
4,0 puta sporiji (264 agenta, model zagušenja), a sa RoPE-om u DMA najviše 1,19 puta. Xcry_Zkvrot je zato potreban ako se
pozicije stavaka menjaju pojedinačno (Q-027, tačka 1); bit i dalje nije dodeljen.
*Dopuna (13. dec 2026, posle Q-027):* pozicije se menjaju pojedinačno, ali dobitak zavisi od dela glave koji se rotira:
Gemma 4 E2B (p-RoPE 0,25) 2–5 % tokena, model sa punim RoPE-om ~1,5 puta. Predlog: Xcry_Zkvrot specifikovati kao proširenje
(oblik `DMA.2D` / `DMA.GATHER` sa zastavicom rotacije i tabelom pozicija) i ugraditi u čip na 14 nm u izvedbi A' (16 parova
po taktu, BF16, tabela cos / sin u postojećem SRAM-u polja; ~1 mm², 0,2 % čipa); novi SRAM za tabelu ne dodavati.
Konačna odluka pri zamrzavanju RTL-a. Detalji: `step2/Q027_POLJE_DEKODIRANJE.md`.
*Odluka (17. dec 2026, Uroš):* Xcry_Zkvrot ulazi u reviziju E (K1-14rE-96) kao četvrto proširenje, bit 3, instrukcija
`DMA.ROPE` (Xcry 0.4.4, `isa/CHANGES_v0.4.4.md`). U xcrysim-u (varijanta V2R): RoPE u DMA je 1,8 puta brži od RoPE-a na
VPU-u za pun RoPE i 5 % za Gemma 4 E2B; sa 16 traka korak je i dalje sporiji od gornje granice V2Z (1,71× i 1,20× prema V1),
a sa 32 trake joj se približava (1,41× i 1,12×). Otvoreno: broj traka (16 ili 32), površina na 14 nm, RTL u `xcry_dma.v`.

*Dopuna (17. dec 2026, Uroš: „uradi ideju“):* Xcry 0.4.5 dodaje `DMA.ROPE2` u isto proširenje: jedno čitanje iz LPDDR5X, rotirani
ključevi u jedan bafer, sirovi u drugi (`isa/CHANGES_v0.4.5.md`). Izmereno (varijanta V2D, jedan agent, 16 traka, port za upis
64 B po taktu): 1,33× i 1,01× prema V1, umesto 1,71× i 1,20× sa `DMA.ROPE`; ceo čip (24 polja): 1,29× i 1,03× umesto 1,36× i
1,07×. Za pun RoPE oba upisa dele DMA port za upis, pa tek 32 trake i port od 128 B daju 1,24× (procena parametara, bez RTL-a).

*Dopuna (17. dec 2026, stavka 85):* posle RTL-a (PR 51) i jednačine (3) vremenskog modela (`isa/rtl/results/rope_model.md`,
procena u xcrysim-u): V2D 1,47× i 1,07× prema V1 na jednom polju, 1,31× i 1,06× na celom čipu; V2R 1,75× i 1,21×, odnosno
1,38× i 1,06×. RoPE ključeva za Gemma 4 E2B više nije skoro besplatan (1,01× → 1,07×), a 32 trake i port od 128 B ne daju
1,24× nego isto što i 16 traka. `DMA.ROPE2` i dalje je brži od `DMA.ROPE`, na čipu pri D = 512 samo neznatno.

**P-013 · 14. dec 2026 · Rezervisane vrednosti polja izazivaju izuzetak (predlog, nije zamrznuto)**
Dopuna pravila P6 (P-009): ne samo nepoznata instrukcija nego i svaka rezervisana **vrednost polja** izaziva izuzetak —
`dt` 0x9–0xF, `mask = 3` u `MXn.CFG`, bitovi 1–3 polja `layout`, bitovi 19–31 konfiguracione reči `MXn.CFG` i svako
buduće slično polje. ILLEGAL za kodove i bitove, SHAPE gde je reč o obliku; u specifikaciji, xcrysim-u i RTL-u, sa testom.
*Zašto:* to su najbolja mesta za buduća proširenja (Q-028), a provera u xcrysim-u (14. dec, commit d8e8ade) pokazuje da danas
`dt = 9` ruši simulator (`KeyError`), a `layout = 2`, `mask = 3` (ponaša se kao 2) i bitovi 19 / 31 prolaze tiho. Stari čip bi
tada na novi kod dao pogrešan rezultat bez greške. Pre 1.0 skoro besplatno, posle nemoguće. Detalji: `isa/Q028_XCRY_2029.md`, odeljak 5.

**P-014 · 14. dec 2026 · „Kuke“ u hardveru za verovatna proširenja (predlog, nije zamrznuto)**
Za verovatne trendove hardver prvog čipa napraviti nešto opštijim nego što ISA 1.0 traži, a mogućnost kasnije otključati
imenovanim proširenjem na istom čipu (dekoder pripremljen mikrokodom ili konfigurabilnom tabelom, uključivanje firmverom).
Kandidati: `Xcry_Zdgate` (dijagonalno skaliranje stanja u STU), `Xcry_Zmask` (maska iz bitne mape, `mask = 3`),
`Xcry_Zmx6` (dekvantizacija MXFP6 / MXFP8 u putanji LDW). Imena se rezervišu bez dodele bitova, kao `Xcry_Zkvrot`.
*Zašto:* proširenje inače ne stiže do već prodatih čipova (Q-028, odeljak 2). *Provera:* površina svake kuke u RTL-u, po uzoru
na `isa/rtl/synth_kvrot.py`.

**P-015 · 14. dec 2026 · Softver uporedo sa arhitekturom; put do tržišta preko proizvođača servera (predlog, nije zamrznuto)**
Redosled proizvoda: čip → PCIe kartica → serverska kartica → sistemi u saradnji sa YADRO-om (oni rešavaju mehaniku i hlađenje,
CRYODYNE određuje energetski okvir u arhitekturi). Softver (drajver, runtime, nisko-nivovski model, MLIR kompajler, PyTorch
PrivateUse1 / `torch.compile`, vLLM) kreće odmah na simulatoru, pa na FPGA-u; mera: na dan tape-outa ciljni modeli rade na
simulatoru. Partnerstvo sa YADRO-om početi FPGA karticom u njihovom serveru. Licenciranje IP-a tek kad postoji silicijum u upotrebi.
*Zašto:* softver je najteži i najsporiji deo (i Tenstorrent zaostaje); bez toga kartice čekaju 12–24 meseca. Detalji i pitanja
za YADRO: `docs/strategija/STRATEGIJA_2029.md`.

**P-016 · 16. dec 2026 · Širi VPU: 128 operacija po taktu po nizu (predlog, nije zamrznuto)**
Danas 64 trake po polju (dva niza). Dva nezavisna opterećenja traže više: atencija (step4: 0,79 pri 64 op/takt prema 0,97
pri 128) i sloj prediktora V-JEPA 2-AC (Q-030: rezidualno + LayerNorm 14 % vremena sloja, 186 taktova po redu od 1024).
*Zašto sada:* broj traka je hardver (vrsta 3), ne može naknadno. *Provera:* površina i snaga VPU-a sa 128 traka u RTL-u
(`rtl/xcry_vpu.v`, parametar L), pa ponovo `isa/xcc/jepa_layer.py` i `step4/attn_tile_model.py`.

**P-017 · 16. dec 2026 · Statistika za LayerNorm u epilogu niza (predlog za proučavanje, nije zamrznuto)**
Epilog `MX.ST` već računa zbir po redu (online softmax). Uz zbir kvadrata, srednja vrednost i varijansa izlaza sloja dobile bi
se pri pražnjenju akumulatora, bez posebnog prolaza VPU-a; zbirovi se sabiraju preko blokova kolona u deskriptoru statistike.
Polje `rowop` je puno (0–3), slobodni su bitovi 19–31 reči `MXn.CFG`. Kandidat za kuku (P-014) i ime `Xcry_Zlnstat`.
*Procena:* do ~10 % na sloju prediktora i slično kod transformera; nije simulirano. *Provera:* površina u `xcry_drain.v`,
dobitak na celom sloju u xcrysim-u.

**P-018 · 19. dec 2026 · Testabilnost (DFT) u RTL-u: JTAG, MBIST, isključivanje polja (predlog, nije zamrznuto)**
RTL dobija ono što DFT alat kod DSP-a ne može sam da doda, a pravila pisanja RTL-a čuvaju mesto za ono što dodaje.
(R1) Svaki SRAM polja dostupan je kontroleru MBIST-a (March C-, dve pozadine, 20 operacija po liniji) dok je polje
zaustavljeno; rezultat (gotovo, greška, prva loša linija, element) izlazi iz polja. (R2) Svako polje može da se isključi,
osiguračima (`fuse_dis`, kupljeni makro) ili preko JTAG-a: drži se u resetu, njegovi portovi na mrežama primaju i odbacuju
svaki flit i ništa ne šalju, a ruteri (van polja) rade dalje. To je osnova za prodaju čipova sa lošim poljem kao slabije
verzije i deo stavke „osigurači i registar ispravnih polja“ iz P-010. (R3) `test_mode` drži sva polja u resetu; `scan_en`,
scan lance, kontrolere takta za test na punoj brzini (OCC) i granični registar (boundary scan) ubacuje DFT alat; RTL ne sme
imati lečeve, kombinacione petlje ni gejtovanje takta mimo ćelije za to. (R4) Dva taktna domena: `clk` i `tck` (samo TAP);
svaki prelaz kroz `xcry_sync2`, višebitni prelazi su kvazi-statični (menjaju se samo dok su polja zaustavljena ili posle
MBIST-a); proverava `lint_cdc.py`, iskaz po iskaz. (R5) IDCODE nosi privremen kod proizvođača 0x000 do dobijanja JEDEC
JEP106 koda. (R6) Kod DSP-a ostaju: ubacivanje scan lanaca, ATPG, OCC, granični registar, omotači i popravka memorija
redundantnim redovima, provera ekvivalencije; njihovi izveštaji su kriterijum predaje (ICD-3).
*Urađeno (19. dec 2026):* `isa/rtl/xcry_dft.v` (TAP po IEEE 1149.1: IDCODE, BYPASS, DFT_CTRL, TILE_DIS, MBIST_STAT,
MBIST_ADDR; `xcry_sync2`), `isa/rtl/xcry_mbist.v` (port 24 SRAM-a polja), `xcry_tile.v`, `xcry_chip.v`, `tb_dft.v`
(11 provera, prolaze i sa ubačenom greškom ćelije, koju MBIST nalazi i tačno locira). Yosys: kontroler ~1,8 k ćelija, TAP
~1,0 k, bez lečeva. Detalji, šta nije urađeno i kako pokrenuti: `step2/P018_DFT.md`.
*Otvoreno:* popravka redova (zavisi od makroa iz generatora memorije), model osiguračkog makroa, petlja i BIST PHY-ja
(PCIe, LPDDR5X; dolaze sa kupljenim IP-om), isključivanje po nizu umesto po polju (Q-032).

**P-019 · 19. dec 2026 · Plan taktova i prelazi između domena (predlog, nije zamrznuto)**
(C1) Sve što projektujemo sami radi na jednom taktu `clk`; nove domene uvode samo kupljeni IP (`mc_clk` kontrolera
LPDDR5X, `pcie_clk`, `k1l_clk` MAC-a za K1-link) i JTAG (`tck`, P-018). (C2) Tok podataka sa više bita prelazi samo kroz
`xcry_afifo`, pojedinačni bitovi i kvazi-statične reči samo kroz `xcry_sync2`. (C3) Reset je sinhron u svakom domenu,
u drugi domen se unosi kroz `xcry_sync2` i traje najmanje 3 takta najsporijeg domena. (C4) `lint_cdc.py` dozvoljava
ivicu drugog takta samo u fajlovima ta dva bloka i proverava prelaze TAP-a iskaz po iskaz. (C5) CDC alat kod DSP-a je
potvrda, sa spiskom namernih prelaza kao ulazom (ICD-3).
*Urađeno (19. dec 2026):* `isa/rtl/xcry_afifo.v` (Grejevi pokazivači; formalno: BMC 40 koraka, k-indukcija dubine 16
uspešna, cover, negativna provera nalazi grešku; `formal/run_afifo.py`, `results/formal_afifo.md`), `tb_afifo.v` (tri
odnosa taktova), `xcry_chip.v` parametar `MC_ASYNC` (četiri FIFO-a po portu kontrolera, kontroler na `mc_clk`).
Regresija čipa: sa `MC_ASYNC = 0` identična ranijoj, sa `MC_ASYNC = 1` isti podaci bajt po bajt, drugačiji samo broj
taktova (`results/mc_async.md`). Detalji: `step2/P019_TAKTOVI.md`.
*Otvoreno:* `pcie_clk` i `k1l_clk` u RTL-u; u proizvodu prelaz na užoj AXI magistrali kontrolera umesto na celom flitu
(model: ~110 k flip-flopova, reda pola mm² na 14 nm, procena); dubina FIFO-a za pun protok; Q-033.

## Otvorena pitanja

Napomena (12. dec 2026): Q-022 (površina SerDes-a pored LPDDR5X) i Q-023 (neravnoteža eksperata među čipovima)
vode se u specifikaciji Xcry ISA (`isa/pdf`, od 0.3), pa pitanja upisana ovde 12. decembra nose brojeve Q-024 i Q-025.

**Q-001 · LPDDR5X PHY za 22/28 nm.** Da li postoji licencirljiv PHY na punoj brzini (8533 MT/s)?
Korak 2a pokazuje da od propusnosti zavisi gotovo sve; bez njega se gubi oko 25% brzine.
Pitati dobavljače IP-a.
*Provera javnih izvora (30. nov 2026):* The Six Semi nudi LPDDR5X PHY na TSMC N7/N6, N12, N16 i
Samsung 5LPE, ne na 22 nm. OPENEDGES nudi LPDDR5X na 5, 7/6, 12 i 16 nm; na 28/22 nm samo starije
standarde. Innosilicon u vesti od 18. jula 2025. navodi LPDDR5/5X/4/4X „Combo IP" na 28 i 22 nm,
ali bez brzine za te čvorove. Na 22 nm postoje i LPDDR5 PHY-jevi na znatno nižim brzinama
(npr. 3200 Mbps). Zaključak: LPDDR5X na 22 nm verovatno postoji kod jednog dobavljača, brzina
nije potvrđena. Sledeći korak: upit Innosilicon-u (brzina na 22 nm, silicijumska potvrda, cena).
Ako odgovor bude nepovoljan, ponovo otvoriti D-001 (12/16 nm ima više dobavljača LPDDR5X PHY-ja).

**Q-002 · Preciznost rekurentnog stanja.** Da li BF16 (ili FP8) čuva tačnost? Stanje u BF16
diže D3 sa 179 na 288 tokena/s, više od bilo kog povećanja SRAM-a. Meri se u koraku 1
(`step1/state_precision.py`).
*Preliminarno (29. nov, sintetički, procesor):* FP16 stanje je oko 8 puta tačnije od BF16 uz iste
2 bajta; jednostavno FP8 ne dolazi u obzir; Mamba-2 nagomilava grešku, delta-pravilo (GDN, KDA) ne.
Konačno posle merenja PPL-a na Nemotron-H 8B. Detalji: `step1/STATE_PRECISION.md`.
*Dopuna (30. nov):* NVIDIA Nemotron 3.5 čuva Mamba stanje u FP16 sa stohastičkim zaokruživanjem
(„agresivni" recept), što se slaže sa našim izborom. U `state_precision.py` dodati formati
`fp16_sr` i `bf16_sr`. Sintetički test (T = 4096): SR povećava grešku ~1,3–1,4× na svim modelima;
FP16 sa običnim zaokruživanjem ostaje izbor. Detalji u `step1/STATE_PRECISION.md`.

**Q-003 · Uloga State Fabric-a.** Korak 2a pokazuje da SRAM State Fabric na 22 nm skoro ne menja
brzinu: pri batch-u 1 stanje je mali deo saobraćaja, a pri velikom batch-u ne staje u SRAM.
Moguće nove uloge: čuvanje stanja aktivnih sesija agenata, brzo grananje i nastavak sesije,
kompresija stanja. Odluka posle koraka 1 i 3.
*Dopuna (30. nov):* za mnogo agenata uloga skladišta stanja otpada: stanje Qwen3-Next agenta je
~36 MB u FP16, a čip ima 64 MB. SRAM ostaje za tabele sesija, bafer za atenciju i težine u letu.
*Dopuna (12. dec 2026):* ni kao bafer više SRAM-a ne pomaže (`step2/SRAM_BUFFERS.md`): sa 2,5 MB po polju guste
projekcije i atencija u prefill-u su već ograničene računanjem i na 14 nm (D-64, 1,15 GHz); MoE pri jednom agentu je
ograničen brojem tokena po ekspertu (160 pri 8k), što rešava grupisanje prefill-a, ne SRAM. 3,5 / 5 MB po polju koštaju
oko +13–15 % / +33–38 % cene čipa i nov profil polja (T2, rE). Preporuka: na 14 nm zadržati 2,5 MB po polju (T1).

**Q-004 · Namenska rekurentna jedinica.** Ne menja brzinu u koraku 2a; zadržava se samo ako
korak 3/4 pokaže dobitak u energiji ili površini.

**Q-005 · Javnost repozitorijuma.** Repozitorijum je privremeno javan radi `git clone` na
iznajmljenim mašinama u koraku 1; vratiti ga u privatan posle merenja.

**Q-006 · Jedan ili dva čipa kao osnovni proizvod.** Kartica sa jednim K1 (64 GB, ~546 GB/s) gubi
od Mac Studio M5 Max (128 GB, 614 GB/s) na obe ose; kartica sa dva čipa (128 GB, ~1.1 TB/s) ulazi u
klasu M5 Ultra po propusnosti. Odluka posle TCO modela.

**Q-007 · KV keš u FP8.** Korak 2a: KV u FP8 umesto BF16 ubrzava P3 za ~43% i P4 za ~67% (dug kontekst).
Treba izmeriti tačnost, kao kod stanja (Q-002).
*Dopuna (30. nov):* Nemotron 3.5 izdaje model sa FP8 KV kao podrazumevanim; NVFP4 KV daje medijanu
oporavka 99,36% (FP8: 99,52%) na 35 testova. FP8 KV treba smatrati osnovom i za GPU u poređenjima.

**Q-008 · Čvor druge generacije (ponovo otvara D-001).** 12/16 nm donosi pouzdan LPDDR5X PHY kod više
dobavljača, ~2.5× računanja i bus od 1024 bita. Cena maski i IP licenci raste (pretpostavka: ~4.5 M
USD → ~10 M USD), ali cena kartice skoro ne raste, jer je određuje memorija. Odluka posle ponuda
livnica i dobavljača IP-a.
*Dopuna (12. dec 2026):* Uroš navodi da se proizvodni čip verovatno neće raditi na 22 nm, nego na 14 nm (smer, nije
odluka). Posledice za proveru: Q-001 se seli na 14 nm (LPDDR5X PHY javno nađen za Samsung SF5A / SF4X, za 14LPP nije
potvrđen; SerDes na 14LPP javno potvrđen do 28G, 56G tek na 10LPP); ime K1-22rD-48 bi postalo K1-14rD-48 (IMENA.md);
P-008 već računa sa 14/16 nm. PDF Xcry 0.4.0 zadržava ime K1-22rD-48 do odluke.

**Q-009 · Cilj „2× bolji od najboljeg konkurenta".** TCO model (v0.1) daje ~1.6–1.9×. Poluge:
KV u FP8 (Q-007), stanje u FP16 (Q-002), niža marža na memoriju, LPDDR6 u drugoj generaciji.

**Q-010 · Glavna mera za materijale i odluke.** Predlog (30. nov): „najveći broj agenata po kartici
pri p95 odziva ispod 1 s", uz tokene/s po 1000 USD kao sporednu meru. Simulacija (`step2/swarm_sim.py`)
pokazuje da prednost K1-16 Duo nad RTX PRO 6000 zavisi od konteksta: ~1.2× na kontekstu do ~30k,
~2× na kontekstu od 64k+. Za agente je obrada ulaza (izlazi alata) usko grlo kod kraćeg konteksta,
pa računanje za prefill ne treba smanjivati.
*Dopuna (30. nov, SWARM_LEVERS.md):* odnos ~2× važi samo kad GPU radi sa BF16 KV-om; uz iste
softverske mere na obe strane ~1,25×. Mera mora da ima dve granice: p95 prvog tokena < 1 s i p95
celog kruga < 10 s (MTP po prvoj izgleda štetno, a po drugoj najviše pomaže). Rečenicu „2× more
concurrent long-context agents than an RTX PRO 6000" ne koristiti u materijalima.

**Q-011 · Retka atencija u hibridima.** Ako modeli usvoje top-k atenciju (kao DeepSeek DSA) uz
linearne slojeve, računanje prestaje da bude zid i ponovo odlučuje kapacitet memorije: K1-16 Duo sa
polugama iz P-003 ~1,8–2,15× nad RTX PRO 6000 (simulacija). Pratiti modele; u DMA ugraditi
sakupljanje izabranih stranica kao jeftinu mogućnost, ne kao osnovu čipa.

**Q-012 · Efikasnost atencije na sistoličkom nizu.** Pretpostavka 0,5 u obradi ulaza je glavni
pokretač rezultata na dugom kontekstu. Izmeriti u koraku 3/4 (tok podataka po uzoru na
FlashAttention, glava 256, GQA 16:2, softmax na vektorskoj jedinici).
*Izmereno (30. nov, `step4/`):* 0,97 u idealnom toku podataka uz preklapanje faza i dvostruki bafer;
0,56 bez oba; 0,36 sa sporom eksponencijalnom funkcijom. Koristi se 0,80 (raspon 0,56–0,90).
Ostaje potvrda po taktu sa SRAM bankama i mrežom (korak 6).

**Q-013 · FP4 aktivacije u obradi ulaza.** Rev C i GPU dobijaju 2× brzinu GEMM-a samo ako aktivacije
mogu u NVFP4/MXFP4. Ako tačnost ne prođe, oba gube podjednako (odnos se menja za ~+5%), ali se
površina za FP4 × 2 u rev C ne isplati. Izmeriti u koraku 1 (Qwen3-Next, W4A4 prema W4A8).

**Q-014 · Potrošnja rev C.** 640 TFLOPS po čipu na 16 nm nije modelovano po snazi; kartica Duo
mora da stane u ~600 W kao RTX PRO 6000 (pretpostavka). Korak 3 (Accelergy + PDK).
*Prva procena (30. nov, `step3/`):* sinteza PE-a na ASAP7 (FP8 74 µm², FP4 × 2 96,6 µm², +31%);
kartica Duo ~280–635 W, sredina ~420 W. U nepovoljnom slučaju prelazi 600 W. Za prave brojke
potreban je izveštaj dizajn kuće sa PDK-om za 16/12 nm (pod NDA), memorijski kompajler i podaci o PHY-ju.

**Q-015 · Efikasnost GEMM-a na rev C.** Naši modeli polja (`step4`, `step6`) daju 0,96–1,0 za veliki
GEMM i atenciju uz ping-pong raspored. LLMCompass (`step2/llmcompass_check.py`, korak 2b) za isti
oblik (2048 × 2048 × 4096) daje 0,64. Realan raspon je ~0,64–0,80. Na 64k to odgovara slučaju
„K1 atencija 0,56–0,70" iz `K1_REVC.md`, odnosno −5% do −25% prednosti. Odluka posle koraka 6 sa
modelom mreže i posle RTL-a jednog polja.

**Zahtevi za dizajn iz koraka 6a/8a (30. nov):** kompajler pravi ping-pong raspored i dodeljuje SRAM
banke po baferima (bez toga atencija 0,74); VU ≥ 128 op/takt po nizu; dovod ≥ ~22 B/takt po polju,
pa je multicast K/V kroz mrežu na čipu obavezan.

**Q-016 · Kodiranje eksponenata bez gubitaka (po uzoru na LEXI, arXiv 2603.15589).** U DMA (koji već
raspakuje FP8/NVFP4) dodati Huffman kodiranje eksponenta za KV (FP8) i stanje (FP16)? Cena u površini
zanemarljiva (LEXI: ~0,09% malog čipleta na 16 nm). `step2/lexi_check.py`: ako KV padne sa 8 na 7 bita,
+~10% agenata na 8k i kod kratkih izlaza alata, 0 na 64k; premeštanje preko PCIe ne dobija ništa.
LEXI je meren samo na BF16. Odluka posle `step1/exponent_entropy.py` na Nemotron-H 8B (prag: ≥ 10–12%
uštede za FP8 KV). Sintetički (Gaus, ne model): FP8 1,22×, FP16 1,13×, BF16 1,51×.

**P-007 · 12. dec 2026 · Veza C2C: K1-link nad dva okvira, sirov 32G i Ethernet (prihvaćeno kao D-018)**
Jedan višeprotokolni SerDes od 32G i jedan sloj veze K1-link (zaglavlje 16 B, redni brojevi, Go-Back-N, krediti, 2 VC).
Unutar kartice sirov okvir na 32G (28,4 GB/s po portu x8), na kablovima i kroz svič Ethernet 100GBASE-R (24,4 GB/s).
RoCEv2 / UEC ne u prvoj generaciji.
*Zašto:* `step7/eth_c2c.py` — unutar Duo / Quad sve opcije imaju rezervu; Ethernet +2,1 mm² na 14 nm, agenti po vatu
−0,1 %; K1 ima 3 porta, pa iznad Quad-a mora svič, kroz koji prolazi samo Ethernet okvir. Test čip se može priključiti na
običan 100G NIC. RoCEv2 dodaje ~12 mm², 1–3 M USD ili ~40 nedelja RTL-a i ~30 nedelja softvera.
*Srodno:* Tenstorrent Wormhole / Blackhole (TT-link, TT-Fabric), Broadcom SUE-T / ESUN. Izveštaj: `docs/eth_c2c/`.

**Q-017 · Poseban čip za dekodiranje (kasnija generacija).** Kartica sa rev C za obradu ulaza i manjim
čipom sa manje računanja i širom memorijom za dekodiranje, po uzoru na DUET. Nije modelovano.

**Q-018 · Način na koji domaćin vidi karticu Duo.** Samo čip A preko PCIe x16 (čip B preko C2C), ili
oba čipa preko PCIe x8 + x8. Utiče na premeštanje sesija u RAM domaćina. Korak 7.

**Q-019 · Poređenje sa konkurentom iz vremena izlaska, ne sa današnjim (5. dec 2026).** Rev C izlazi
~2029–2030, a sva poređenja su sa današnjim RTX PRO 6000. `step2/future_gpu.py` (projekcije su
pretpostavke): uz GPU sa 1,5× računanja i 1,3× propusnosti rev C pada na 0,81–0,95×; uz 2× računanja i
1,5× propusnosti na 0,68–0,74×. **Rev C, kakav je sada, verovatno ne pobeđuje GPU iz 2029.** Cilj za
drugu generaciju mora se postaviti prema projekciji konkurenta (npr. ≥ 1,5× nad „2029 umereno“), a
prednost tražiti i van sirove brzine: cena po agentu, kapacitet memorije po dolaru, potrošnja, dostupnost.

**Q-020 · Ivica čipa D-48 za 1024 bita LPDDR5X.** Na kvadratnom čipu od 19,6 mm ostaje ~2,45 mm ivice po PHY-ju
x64. Proveriti sa dobavljačem PHY-ja na 22 nm; alternativa je izduženi čip ili 768 bita.

**Q-021 · TCO po agentu i glavni proizvod druge generacije (10. dec 2026).** `step2/tco_3y.py`
(PDF: `docs/tco/CRYODYNE_K1_TCO.pdf`). Mera: (cena uređaja + struja 3 god.) / agenti, 24/7, 0,15 USD/kWh.
Granična cena GPU-a 2029 „umereno“ (iznad nje je K1 jeftiniji po agentu), raspon 8k / 64k / alati:
Duo 22 nm 10,4–18,3 hilj. USD; Quad 22 nm 8,9–13,7; Duo 14/16 nm 6,4–9,1; Quad 14/16 nm 4,7–7,4
(prema GPU-u „jako“ oko 25–35% više). Struja malo pomera rezultat (≤ ~11%); najveća poluga je cena
LPDDR5X (~75% BOM-a). Quad je u oba procesa bolji od Duo-a. **Pitanje:** da li u drugoj generaciji
Quad postaje glavni proizvod? Predlog za pozicioniranje: rojevi agenata koji rade sa alatima
(najniža granična cena); javni benchmark u scenariju alata.
*Dopuna (13. dec 2026), pesimistički scenario (`step2/PESIMISTICKI.md`):* kad su sve pretpostavke prioriteta 1 i 2 nepovoljne,
ni Quad ne opstaje (TCO po agentu 0,45–0,73 prema GPU-u); u umereno nepovoljnom slučaju opstaje samo Quad prema GPU-u od
16.500 USD (1,10), Duo gubi. Najveći rizik je propusnost (PHY 6400 MT/s i iskorišćenje 0,6 zajedno: D-48 Duo 256 → 120
agenata u 8k). Ovo jača Quad kao glavni proizvod i čini proveru PHY-ja (Q-001) i iskorišćenja DRAM-a prvim korakom.

**Q-024 · Domaćin na čipu (P-008): broj i izbor jezgara, mreža, memorija.** 4, 8 ili 16 jezgara; Kunminghu ili
komercijalno jezgro (pravni pregled licence i porekla); da li Ethernet port K1-link nosi i običan IP saobraćaj
(EtherType) ili treba poseban MAC; PCIe root port za NVMe; da li 8–16 GB za domaćina smanjuje agente
(`swarm_sim.py`). Odluka zajedno sa Q-008 i Q-021, posle modela površine sa blokom `host`.

**Q-025 · Granica između AOT i JIT prevođenja (12. dec 2026).** Da li model isporučivati kao „debeo paket“ po uzoru
na CUDA (SASS + PTX): potpuno preveden kod za poznate revizije (D-48, D-64…), posredni oblik iz kog drajver pri
učitavanju prevodi za novu reviziju, i unapred prevedene korpe opterećenja (32/64/128/256 agenata)? Predlog granice:
AOT do nivoa polja (31a, 31e, 31f, 31i), JIT do nivoa čipa (31b, 31c, 31d, 31g, podela među čipovima).
*Zašto sada:* polje je isto u D-48 (24 polja) i D-64 (32 polja) rev D, a broj polja i čipova se menja; bez ovoga svaki model mora ponovo
da se prevodi za svaku reviziju (put Itaniuma i ranog ROCm-a). Primeri koji rade: CUDA PTX, XLA na TPU, Android ART;
primer koji nije doneo dovoljno: Apple Bitcode. Rizici: vreme prevođenja na domaćinu (P-008), gubitak od nekoliko %
(izmeriti), promena ISA polja. Obrazloženje sa istorijom VLIW / RISC-V i JIT / AOT: `isa/Q025_AOT_JIT.md`.

**Q-026 · Rad jednog modela na više K1 kartica (13. dec 2026).** Modeli klase DeepSeek-V3 / Kimi K2 (36B+ aktivnih parametara) na
jednoj Quad kartici ne stižu kriterijum od 10 s po krugu, i to zbog brzine po tokenu, ne kapaciteta (`step2/VELICINA_MODELA.md`).
Treba model podele slojeva (pipeline) ili eksperata (expert parallel) preko K1-link mreže: koliko kartica, kolika propusnost
veze, i poređenje sa GPU ×8 modelovanim realnije (PCIe bez NVLink-a). Veza sa pitanjem interkonekcije data centra.

**Q-027 · Polje fiksne veličine umesto KV keša (13. dec 2026).** Rad arXiv 2612.17084 (SGF, jedan autor, kod nije objavljen,
nezavisno neprovereno) tvrdi da Gemma 4 E2B bez treniranja čita do 4M tokena sa ~18,5 MB stanja. Ako se potvrdi, „fiksno stanje
po agentu“ važi i za nepromenjene transformere: ~1.180 agenata po D-48 pri 50 tok/s prema ~27 sa punim KV kešom na 128K (samo
čitanje stanja). Proveriti: (1) broj KV glava i dimenziju glave globalnih slojeva i da li se pozicije stavaka menjaju pojedinačno
u svakom koraku (ako ne, rotira se upit i RoPE skoro ne košta); (2) ceo korak dekodiranja nad poljem u xcrysim-u za 1, 48 i 256
agenata i udeo VPU-a prema rekurenciji; (3) scenario u `step2/swarm_sim.py`. Od toga zavisi Xcry_Zkvrot (P-012).
*Delimičan odgovor (13. dec 2026), tačka (2):* `isa/examples/field_decode.py`, polje 1024 x d 128 u FP8, G = 8, model zagušenja.
Taktova po koraku jednog agenta (1 / 48 / 264 agenta): samo atencija 4.371 / 5.744 / 5.443; + spajanje (pozicije stalne)
4.728 / 6.190 / 5.861; + RoPE na VPU-u 23.337 / 23.638 / 23.490; + RoPE u DMA (gornja granica) 6.745 / 7.023 / 6.979;
sličnost na VPU-u dodaje još ~6 taktova po stavci, na nizu je skoro besplatna. Spajanje i bias = log(masa) koštaju 5–8 %.
Otvoreno ostaju tačke (1) i (3) i procena površine Zkvrot-a u RTL-u. Detalji: `step2/Q027_POLJE_DEKODIRANJE.md`.
*Odgovor (13. dec 2026), tačke (1)–(3) i površina:* (1) prema radu, ključevi se čuvaju bez RoPE-a i ponovo rotiraju kad god
se okvir pomeri, pa važi „pozicija po ključu“; Gemma 4 E2B globalni slojevi imaju D = 512, 1 KV glavu i p-RoPE 0,25 (rotira se 128
dimenzija). (2) Sa boljim rasporedom (3 bafera, RoPE petlja izmešana sa nalozima nizova) globalni sloj Gemma 4 E2B je sa RoPE-om
na VPU-u 1,25 puta sporiji, a sa Zkvrot-om (gornja granica) 1,04 puta (264 agenta); sa običnim RoPE-om (D = 128) 3,1 puta.
(3) Ceo token Gemma 4 E2B (procena, `step2/q027_token.py`): globalni slojevi 12–23 % koraka, RoPE na VPU-u +3 % (48 agenata) i
+6 % (264); sa Zkvrot-om +0,4 % i +1 %. Površina (Yosys + ASAP7 → 22 nm, `isa/rtl/synth_kvrot.py`): 16 parova po taktu u BF16 sa
tabelom u postojećem SRAM-u ~1 mm² za čip (0,22 %); sa novim SRAM-om za tabelu 11 mm²; dvostepena tabela 2,6 mm². Q-027 je
zatvoreno; odluka o ugradnji ide u P-012.

**Q-028 · Usklađenost Xcry-a sa razvojem AI-ja do 2029 (14. dec 2026).** Ne nova arhitektura, nego test postojećih odluka:
scenariji 2029 kao skupovi brojeva, kroz xcrysim / ASTRA-sim / roofline; trendovi razvrstani na pouzdane (u silicijum),
verovatne (proširenje ili kuka, P-014) i neizvesne (softver). Prvi pregled: dobro za formate, SSM, atenciju, MoE i aktivacije;
praznine — MXFP6/MXFP8, dijagonalno gejtovanje stanja, proizvoljne maske (tree / difuzioni modeli), 2:4 retkost (svesno
odbaciti). Otvoreno: scenariji u `step0/scenarios_2029.yaml`, proračun za D-48, površina kuka. Detalji: `isa/Q028_XCRY_2029.md`.

**Q-029 · Poslovni model i partnerstvo sa YADRO-om (14. dec 2026).** Da li i kako ponoviti Tenstorrent model (hardver, sistemi,
licenciranje IP-a) za rusko tržište; struktura srpske IP firme sa ruskim partnerom; uslovi saradnje sa YADRO-om (format kartice,
veza između kartica, telemetrija, ko drži kupca, isključivost, zaštita IP-a). Pod hipotezom bez sankcija — stvarni status
proveriti. Detalji: `docs/strategija/STRATEGIJA_2029.md`.

**Q-030 · JEPA modeli sveta kao referentno opterećenje (16. dec 2026).** Da li D-48 / Xcry 0.4.0 izvršavaju planiranje
V-JEPA 2-AC (CEM, 800 uzoraka × 10 iteracija, prediktor 300M) i šta od šest zahteva (dvosmerna atencija, ugradnja delova,
slučajni brojevi, top-k, malo kašnjenje, unazadni prolaz) već postoji. *Prvi odgovor:* svih šest se pokriva postojećim
instrukcijama ili softverom (vrsta 1); stavke 1, 3 i 4 provereno u xcrysim-u (`isa/tests/test_jepa_wm.py`). Planiranje je
ograničeno računanjem: W1 ~4,7 s na D-48 i ~2,6 s na Duo u FP8 (RTX 4090: 16 s, izmereno u radu), ali ~1,5× sporije od
pretpostavljenog GPU-a iz 2029; BF16 3× sporije. `Xcry_Zmask` donosi ~4 % (W2), RNG instrukcija nije potrebna.
Otvoreno: tačnost prediktora u FP8 (korak 1), ceo sloj prediktora na 24 polja u xcrysim-u. Detalji: `step2/Q030_JEPA_WM.md`.
*Dopuna (16. dec 2026), ceo sloj u xcrysim-u (`isa/xcc/jepa_layer.py`):* efikasnost koraka prediktora 0,61 prema FP8 (ne 0,80),
W1 6,1 s po akciji na D-48. Množenja 0,95–0,98; atencija (glava 64, BF16) 6 % operacija a 26 % vremena; LayerNorm na VPU-u 14 %.
24 polja paralelno po podacima: mreža i DRAM ne usporavaju (×1,001, 60 % DRAM-a). Sledeće: atencija sa blokom upita 256 i u FP8.

**Q-031 · Usaglašenost jezgra sa RV32IM i zvanični riscv-arch-test (16. dec 2026).** Test usaglašenosti
(`isa/tests/test_rv32im_conformance.py`) našao je da je jezgro specifikovano kao RV32IMF, a da `mulh`, `mulhsu` i `mulhu` nisu
postojali ni u xcrysim-u ni u RTL-u (ispravljeno u 0.4.1) i da je `div`/`rem` u xcrysim-u računat u pokretnom zarezu (ispravljeno).
Otvoreno: podskupu RV32I nedostaju `sltiu`, `lb`, `lh`, `lbu`, `lhu`, `sb`, `sh`, `auipc`, `jal`, `jalr`, `fence`, `ecall`, a
xcrysim ne izvršava binarni kod, pa zvanični riscv-arch-test ne može da se pokrene. Bez toga standardni kompajler (GCC, LLVM)
ne može da cilja jezgro. Predlog: dopuniti podskup, dodati izvršavanje binarnog koda u xcrysim i pokretati riscv-arch-test na
simulatoru i RTL-u. Detalji: `isa/CHANGES_v0.4.1.md`.
*Dopuna (17. dec 2026), Xcry 0.4.2:* svih 12 RV32I instrukcija dodato u xcrysim, enkoder i RTL (ranije je RTL svako
učitavanje radio kao `lw` i svako upisivanje pisao 4 bajta); `fence` bez dejstva, `ecall`/`ebreak` su izuzeci 0x0B/0x0C,
neporavnat pristup je ALIGN. Usput ispravljeno u RTL-u: PC izuzetka (bio je PC + 4) i kod izuzetka VPU-a (sve je bilo SHAPE).
Otvoreno ostaje izvršavanje binarnog koda u xcrysim-u (zvanični riscv-arch-test) i privilegovani CSR-ovi, ako ikad zatrebaju.
Detalji: `isa/CHANGES_v0.4.2.md`.

**Q-032 · Zrnatost isključivanja: polje ili niz (19. dec 2026).** P-018 isključuje celo polje (2 niza, SRAM, jezgro, DMA,
VPU, STU). Loš niz tada odnosi i ispravan susedni niz i ceo SRAM polja. Isključivanje po nizu daje više čipova po
pločici sa većim brojem aktivnih nizova (npr. 95 ili 94 umesto 94 ili 92 od 96), ali traži da raspoređivač i kompajler
znaju za polje sa jednim nizom. Odluka posle modela prinosa za 14 nm (gustina defekata od livnice) i cene u `xcc`-u.

**Q-033 · Jedan takt za ceo čip ili takt po polju (19. dec 2026).** P-019 pretpostavlja jedan `clk` za sva polja i mreže.
Na velikom čipu na 14 nm stablo takta (ili mreža takta) preko cele površine troši snagu i teško drži razliku kašnjenja
(skew). Alternativa je takt po polju (GALS ili mezohrono: ista učestanost, nepoznata faza), sa prelazom na svakom portu
polja prema mreži; to je 48 do 96 novih prelaza kroz `xcry_afifo` i nekoliko taktova kašnjenja na svakom skoku mreže.
Odlučuje se sa DSP-om u fizičkom planiranju, posle procene snage takta za izabrani čvor.
