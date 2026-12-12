# P-008 — Domaćin na čipu za serversku generaciju (predlog, 12. dec 2026)

Status: **predlog, nije zamrznuto.** Ne važi za prvu generaciju (D-48, 22 nm), samo za serversku
generaciju (14/16 nm, naslednica rev D). Svi brojevi označeni sa *procena* su gruba procena i treba ih
proveriti modelom površine i snage pre odluke.

## 1. Šta se predlaže

Serverska varijanta K1 dobija **grupu aplikacionih RISC-V jezgara (application cluster)** pored
postojećih polja (tiles). Ta grupa pokreće Linux i preuzima ulogu domaćina (host): raspoređivač agenata,
upravljanje sesijama i stanjima, mrežni sloj i upravljanje uređajem. Uređaj (Quad, serverski modul ili
rek) tada radi kao **samostalan čvor**: struja, memorija, Ethernet — bez spoljnog x86 ili ARM procesora.

Predložena početna konfiguracija (*procena*, za proveru):

| Deo | Predlog | Napomena |
| --- | --- | --- |
| Aplikaciona jezgra (application cores) | 8 jezgara, opcija 16 | profil RVA23, hipervizor (H), AIA, IOMMU |
| Kandidat za jezgro | XiangShan Kunminghu (otvoreni kod, MulanPSL-2.0) | alternative: SiFive P870, Tenstorrent Ascalon, Andes; vidi tačku 6 |
| Keš (cache) | L2 po jezgru + zajednički L3 4–8 MB | |
| Memorija domaćina | deo LPDDR5X samog čipa, 8–16 GB | bez posebne memorije za domaćina |
| Mreža | IP saobraćaj kroz postojeći Ethernet okvir K1-link (D-018) | otvoreno pitanje Q-024 |
| Pokretanje (boot) | OpenSBI + UEFI, prema RISC-V serverskim specifikacijama | isto što ima SpacemiT V100 |
| Upravljanje (management) | postojeće jezgro CVA6 ostaje kao upravljač čipa i koren poverenja | razdvojeno od Linux domaćina |

## 2. Kako je sada

| Proizvod | Ko je domaćin danas | Problem |
| --- | --- | --- |
| Duo kartica | procesor radne stanice (x86/ARM) preko PCIe | u redu za radnu stanicu |
| Quad uređaj | ARM SoC modul (~150 USD) + 32 GB LPDDR5X za domaćina + mrežna kartica 25 GbE (BOM, `bom/data.py`) | treći čip u uređaju, posebna memorija, posebna nabavka |
| Serverska verzija (plan) | Xeon/EPYC server sa karticama | domaćin je skup, a u nekim tržištima ga je teško nabaviti |

Na samom čipu danas postoji samo jedno upravljačko jezgro CVA6 (stavka 20j u `isa/TASKS.md`). Ono
pokreće čip, ali nije dovoljno jako za Linux sa raspoređivačem stotina agenata i mrežom.

## 3. Šta se dobija u odnosu na sadašnju arhitekturu

**3.1 Niža cena Quad uređaja.** Iz BOM-a Quad-a nestaju ARM modul (~150 USD), 32 GB memorije domaćina
(~480 USD po ceni od ~15 USD/GB, dec 2026) i mrežna kartica (~60 USD): ukupno **~690 USD, oko 10% BOM-a**
(~6.750 USD). Dodatna površina na čipu (tačka 4) košta *procena* ~15–30 USD po čipu, odnosno 60–120 USD
za četiri čipa. Neto ušteda *procena* ~570–630 USD po uređaju; uz cenu = BOM × 1,8 to je ~1.000–1.100
USD niža prodajna cena. Memorija domaćina se uzima iz memorije čipova: korak 2 (Nalaz 2 u
`K1_REVD_22.md`) pokazuje da 64 GB po čipu daje isti broj agenata kao 128 GB, pa 8–16 GB za domaćina
praktično ne smanjuje broj agenata. To treba potvrditi u `swarm_sim.py`.

**3.2 Nema zavisnosti od tuđeg procesora.** Uređaj ne zavisi od nabavke Xeon/EPYC/ARM procesora.
Za kupce kojima je domaćin teško dostupan ili im je važan suverenitet nabavke, to je razlika između
proizvoda koji se može isporučiti i proizvoda koji se ne može isporučiti. Isto važi i za orbitalnu
liniju (S-varijanta): manje čipova na ploči znači manje delova koje treba kvalifikovati za zračenje.

**3.3 Jednostavniji serverski proizvod.** Rek se sastoji od K1 čvorova i Ethernet sviča (D-018), bez
klasičnih servera kao nosača kartica. Manje vrsta hardvera znači manje sertifikacije, manje rezervnih
delova i jednostavniju podršku.

**3.4 Kontrola bliže hardveru.** Raspoređivač agenata, parkiranje i nastavak sesija i upravljač sesija
(P-003) rade na istom čipu, bez povratnog puta preko PCIe. **Ovo ne treba precenjivati:**
`SWARM_LEVERS.md` (nalaz 3) je pokazao da upravljanje sesijama ne menja broj agenata, jer je fiksni trošak
mali u odnosu na krug od nekoliko sekundi. Dobitak je u jednostavnosti i manjem odzivu na kontrolne
događaje, ne u protoku.

**3.5 Mesto za bezbednosni sloj.** Svaki poziv alata napušta čvor kroz domaćina na čipu. Tu može da radi
deterministički sloj pravila (policy kernel / MCP proxy) pre nego što poziv izađe na mrežu, uz koren
poverenja u CVA6 za atestaciju (attestation). To je osnova za proizvod „rek koji izvršava i kontroliše
agente“, a ne samo akcelerator.

**3.6 Jedna softverska platforma.** Xcry je već proširenje RISC-V (`isa/xcry.yaml`). Domaćin na RISC-V znači isti
kompajler, isti alat i isti Linux od kartice do reka. Na Duo kartici u radnoj stanici grupa jezgara nije
mrtva površina: može da preuzme raspoređivač i rasterećuje procesor radne stanice.

## 4. Šta košta (procena, za proveru)

| Stavka | Procena | Kako proveriti |
| --- | --- | --- |
| Površina, 8 jezgara + L2 + L3 + IOMMU | ~45–75 mm² na 14/16 nm (~4–8 mm² po jezgru sa L2) | dodati blok `host` u model površine (`revd_22nm.py` i model serverske generacije) |
| Snaga | ~15–30 W | Accelergy, kao Q-014 |
| Integracija i verifikacija | ~6–12 meseci dodatnog rada tima | koherentnost sa NoC-om, podela memorije, IOMMU, pokretanje, bezbednost |
| Softver | Linux na RVA23 postoji; rad je na pokretanju, drajverima i raspoređivaču | ista stavka postoji i sa spoljnim domaćinom, samo na drugoj platformi |
| Rizik | najveći je u integraciji, ne u samim jezgrima | prvo FPGA prototip sa otvorenim jezgrom |

Ako se ispostavi da je 8 jezgara previše za ulogu domaćina, 4 jezgra prepolovljavaju površinu.

## 5. Šta ostaje van čipa

Domaćin na čipu je dimenzionisan samo za stranu „misli“ (izvršavanje modela i upravljanje agentima).
**Izvršavanje alata agenata ostaje na posebnim procesorskim serverima** (razdvajanje po ulogama). Alati
traže stotine jezgara pri hiljadama agenata, a to ne pripada AI čipu: troši površinu koja treba matričnim
nizovima i memoriji, i meša nepouzdan kod sa stanjima drugih agenata.

## 6. Izbor jezgra i nezavisnost od njega

Arhitektura treba da bude **nezavisna od izbora jezgra**: grupa se priključuje na NoC kroz standardnu
magistralu (AXI ili CHI), a softver traži samo profil RVA23. Tako se jezgro može zameniti po tržištu i
po proveri porekla, bez promene ostatka čipa.

- **XiangShan Kunminghu:** najjače otvoreno RISC-V jezgro (prema autorima, Kunminghu V2 je blizu Arm
  Neoverse N2 po taktu); već se koristi u SpacemiT V100. Licenca MulanPSL-2.0 dozvoljava komercijalnu
  upotrebu. Kinesko poreklo može otvoriti pitanje poverenja kod zapadnih kupaca i investitora, iako je
  kod otvoren i može se pregledati.
- **Komercijalne licence (SiFive, Tenstorrent, Andes):** zrelija podrška i verifikacija, ali licenca i
  izvozna pravila zavise od tržišta kupca.
- **Više instanci CVA6:** već je u čipu i otvoren je, ali je za ulogu domaćina sa mnogo agenata preslab
  (jednostavno jezgro u redosledu).

Licencu i poreklo jezgra pre odluke pregleda pravnik.

## 7. Razmatrane alternative

| Opcija | Za | Protiv |
| --- | --- | --- |
| A. Spoljni domaćin, kao sada | nema rizika za čip | cena, zavisnost od nabavke, treći čip u Quad-u |
| B. Spoljni RISC-V serverski procesor (npr. SpacemiT V100) | bez rizika za čip; dostupan oko 2027 | i dalje treći čip i posebna nabavka; snabdevanje nesigurno |
| C. Domaćin kao čiplet u istom kućištu | čip K1 ostaje isti | napredno kućište, viša cena kućišta; ima smisla tek uz čiplet arhitekturu |
| **D. Domaćin na čipu (predlog)** | najniža cena uređaja, samostalan čvor | površina, integracija, rizik verifikacije |

## 8. Sledeći koraci

1. Dodati blok `host` (jezgra, keš, IOMMU) u model površine i snage serverske generacije i ponovo izračunati
   cenu čipa i Quad-a.
2. U `swarm_sim.py` proveriti da 8–16 GB memorije domaćina po čvoru ne smanjuje broj agenata.
3. FPGA prototip: otvoreno jezgro + Linux + raspoređivač, preko istog K1-link Ethernet okvira (zadatak 80).
4. Pravni pregled licence i porekla kandidata za jezgro.
5. Odluka zajedno sa Q-008 (čvor druge generacije) i Q-021 (Quad kao glavni proizvod).
