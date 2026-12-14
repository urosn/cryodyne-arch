# Strategija izlaska na tržište 2029 — Tenstorrent model, YADRO, softver uporedo sa čipom

Status: **zapis rasprave od 14. dec 2026, predlozi, ništa nije odlučeno.** Tehnički deo (usklađenost Xcry ISA)
je u `isa/Q028_XCRY_2029.md`. Prateći PDF sa listinzima ruskih firmi: `RU_CPU_AI_ASIC_serveri.pdf` u ovom
direktorijumu.

Oznake: **provereno** (izvor), **izračunato**, **procena**.

> Napomena o pretpostavci: deo o ruskom tržištu rađen je pod hipotezom „bez problema sa sankcijama“, na zahtev.
> Stvarni status sankcija svake pomenute firme (MCST i Baikal Electronics su pod sankcijama SAD od sep. 2022)
> mora se proveriti pre bilo kakvog kontakta.

## 1. Pejzaž ruskih proizvođača (sažetak PDF-a)

- **CPU:** MCST (Elbrus), Baikal Electronics (Baikal-M/S/L/U), YADRO Microprocessors i Syntacore (RISC-V),
  CloudBear (RISC-V IP), Tramplin Electronics („Irtiš“, LoongArch; mediji sumnjaju da su to preimenovani
  Loongson čipovi), NPC ELVIS, NTC Modul, Milandr, NIISI RAN, Akvarius.
- **AI ASIC:** Baikal-AI (BE-AI1000; AI-E1000 edge; AI-D1000 serverski, cilj 1000 TFLOPS FP8, do 2030 — najava),
  HiTech (LinQ HX / HPS / HPD, u seriji, inferencija), NTC Modul (NeuroMatrix, NM Quad), Motiv NT (neuromorfni
  Altaj), IVA Technologies (IVA TPU).
- **Serveri:** YADRO, Akvarius (+ Aerodisk), DEPO, Kraftway, Fplus, OpenYard, Delta Computers, Rikor, Norsi-Trans.
- **Tržište (provereno, izvori u PDF-u):** serveri ~180 mlrd rubalja 2025 (Fplus); AI serveri ~60 mlrd rubalja
  2025 (procena YADRO-a), *izračunato* ~750–800 mil. USD.
- **Procena:** serijski serverski akcelerator za treniranje u Rusiji ne postoji; ono što se isporučuje služi za
  inferenciju i ugrađene sisteme. Proizvođači servera su prirodni kupci, Syntacore i CloudBear mogući dobavljači
  RISC-V jezgara, Baikal i HiTech konkurencija.

## 2. Tenstorrent model i da li ga ponoviti u Rusiji

**Provereno (Sacra, Jon Peddie, i-scoop, Counterpoint, 2026):** tri sloja zarade — hardver (kartice, radne
stanice), sistemi (Galaxy) i licenciranje IP-a (Ascalon RISC-V, Tensix) — na istoj osnovi: Tensix jezgra,
RISC-V, veza čipleta, kompajler otvorenog koda. Otvoren softver je deo modela zarade (nema pretplate). Kupci
licenci: LG, Samsung, BOS Semiconductors, Hyundai; LSTC u Japanu (2 nm u Rapidus-u). Okt. 2026: 1,5 mlrd USD pri
proceni 6,2 mlrd; ~1.150 ljudi (Santa Klara, Ostin, Toronto, **Beograd**, Tokio, Bangalor); prihod se ne objavljuje.
Keler: „jedna arhitektura, prodata u svakoj veličini“. Softver još zaostaje (kraj 2025: ~70 modela na Blackhole-u).

**Šta se uklapa (procena):** praznina u serverskim akceleratorima; postojeći kanal preko proizvođača servera;
otvoren softver odgovara državnim kupcima (pregled koda); RISC-V je ruski zajednički imenitelj.

**Gde puca (procena):**
1. „Bez sankcija“ seče u oba smera: Nvidia postaje dostupna, pa potražnju nosi regulativa (registri, javne
   nabavke), ne nužda.
2. Licenciranje nema kupce velikih serija u Rusiji — dopunski, ne nosivi prihod.
3. Obim kapitala i ljudi: Tenstorrent je do današnjeg nivoa stigao za 10 godina i milijarde dolara.
4. Softver je najteži deo i manje vidljiv.
5. Baikal bira suprotnu strategiju (CUDA kompatibilnost).

**Predlog: model uvoditi postepeno.** (1) kartice i otvoren softver na PyTorch-u/MLIR-u, (2) sistemi preko
partnera (proizvođači servera sklapaju i prodaju), (3) licenciranje tek kad postoji silicijum u upotrebi.

**Ideja više:** firma u Srbiji sa ruskim kapitalom je struktura „malog Tenstorrenta“ — srpska firma drži IP i
razvija arhitekturu i softver, ruski partner je kupac licence ili modula (kao LSTC za Tenstorrent). Tenstorrent
ima kancelariju u Beogradu: konkurencija za iste inženjere, uračunati u plan zapošljavanja.

## 3. Plan: čip → PCIe kartica → serverska kartica → sistemi sa YADRO-om

Redosled je dobar i odgovara Tenstorrentovom putu. Sve ispod je procena.

### 3.1 Glavna ispravka: softver ne čeka čip

„Softver kad imamo čip“ znači 12–24 meseca kartica na polici. Softver kreće uporedo sa arhitekturom, na
postojećim stepenicima MVP-a (D-001):

- **simulator** (xcrysim): kompajler i biblioteka jezgara; provera da kompajler koristi ono što ISA nudi, dok se
  ISA još menja;
- **FPGA:** pravi modeli sporo, drajver i runtime;
- **silicijum:** ista grana se prebacuje; cilj — prvi veliki model za nedelje.

Mera: na dan tape-outa ciljni modeli rade na simulatoru sa poznatim performansama.

### 3.2 Slojevi softvera

1. drajver i runtime (Linux kernel modul, memorija kartice, slanje poslova);
2. nisko-nivovski programski model (ekvivalent CUDA-e / TT-Metalium-a), ručno optimizovane operacije;
3. kompajler na MLIR-u (graf modela → sistolički nizovi; granica AOT/JIT po Q-025);
4. PyTorch: uređaj PrivateUse1 i backend za `torch.compile`;
5. servisiranje modela (vLLM dodatak) — kupci servera poslužuju modele, ne treniraju ih.

Obim: 3–5 popularnih otvorenih LLM-ova + sopstveni hibridni SSM, urađeni odlično, umesto širokog pokrivanja.

### 3.3 Hlađenje: YADRO izvodi, budžet snage određuje CRYODYNE

Snaga se određuje u arhitekturi. PCIe slot daje do 75 W; uz dodatno napajanje u dva slota — nekoliko stotina W
na vazduhu; iznad toga tečno hlađenje (drugi server, druga cena). Za svaku generaciju unapred zapisati energetski
okvir (radna stanica: nisko, vazduh; serverska: viši, dogovoren sa YADRO-om pre kraja arhitekture). YADRO-u rano
dati termički model i mehanički uzorak sa grejačem iste snage.

### 3.4 Šta dogovoriti sa YADRO-om

Tehnički: format kartice (PCIe FHFL dva slota ili OAM); veza između kartica (PCIe P2P, sopstveni linkovi ili
Ethernet / K1-link — odluka u čipu); telemetrija ka BMC-u; drajveri u njihovim slikama sistema (ruske Linux
distribucije); domaćin na čipu (P-008) — da li žele i sistem bez x86 domaćina.

Poslovno: ko drži kupca i podršku; podela prihoda i cena za integratora; izbegavati isključivost (ili je
vremenski ograničiti) da ostanu otvoreni Akvarius, DEPO i drugi; zaštita IP-a — YADRO razvija sopstvene RISC-V
čipove.

### 3.5 Ideja više: YADRO u softveru pre čipa

Partnerstvo početi FPGA karticom: YADRO i jedan njihov ključni kupac dobijaju rani pristup (FPGA prototip u
njihovom serveru + softverski paket). Softver se testira na stvarnim zadacima pre silicijuma, YADRO stiče
iskustvo sa integracijom, a na dan dolaska čipa postoji referentni kupac.

## 4. Analiza 2029 — ne ispočetka nego kao test postojećih odluka

Ne praviti arhitekturu iznova; analizu raditi kao test opterećenja Xcry 0.4.0 i rev D, vremenski ograničen
(4–6 nedelja). Postupak i rezultat: `isa/Q028_XCRY_2029.md`.

## 5. Moguće sledeće stvari (ponuđeno 14. dec, nije urađeno)

- gantogram sa dve paralelne trake (hardver, softver) i tačkama sustizanja (ISA zamrznuta, tape-out, prvi silicijum);
- lista pitanja za prvi sastanak sa YADRO-om (tehnička i poslovna);
- poređenje tri strukture: čisto ruska firma, srpska IP firma sa ruskim partnerom, hibrid;
- šablon scenarija 2029 (`step0/scenarios_2029.yaml`) i prvi proračun za D-48.
