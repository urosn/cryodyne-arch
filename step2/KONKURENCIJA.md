# Konkurencija i performanse po ceni (13. dec 2026)

Javni podaci o konkurentima su uglavnom tvrdnje proizvođača; gde nešto nije objavljeno, to je pretpostavka i tako
je označeno. Brojevi za K1 su iz modela (`node14_levers.py`), ne iz silicijuma.

## 1. Ko je u kategoriji „LPDDR + kapacitet + agenti“

| Firma | Proizvod | Šta je javno | Stanje |
| --- | --- | --- | --- |
| Positron | Asimov (TSMC N3P) | 864 GB – 2,3 TB LPDDR5X po čipu, ostvariva propusnost 2,76 TB/s, 2 GHz, ~400 W, Arm jezgra na čipu, veze čip–čip 16 Tb/s | 875 M USD (sept. 2026); brojke iz simulacija, tape-out planiran oktobra 2026, proizvodnja 2027 |
| Qualcomm | AI200 / AI250 | 768 GB LPDDR po kartici; AI250 sa računanjem uz memoriju | AI200 2026, AI250 2027; kupac Humain, 200 MW |
| Intel | Crescent Island (Xe3P) | do 480 GB LPDDR5X, 350 W, vazdušno hlađenje, „za agentsku inferenciju“ | uzorci 2. pol. 2026 |

Specijalizovanog komercijalnog čipa za hibridne modele (rekurentni + atencija) nismo našli; postoje akademski radovi
(Mamba čiplet na GF 22 nm, MARCA, Mambalaya). Naš model (zadatak 82) ipak kaže da hibrid pojeftinjuje agente na
svakom uređaju, pa specijalizacija sama ne daje veliku relativnu prednost.

## 2. Performanse po ceni (`step2/perf_per_cost.py`, `results/perf_per_cost.csv`)

Ista simulacija roja za sve. „Asimov-like“ je čip sa javnim brojkama Positrona; nepoznato je pretpostavljeno:
površina 600 mm², pločica N3P 20.000 USD (javni rasponi 17.000–22.000), NRE 25 M USD (javne procene za 3 nm:
maske ~15 M, ukupno ~22 M), ista marža kao K1 (BOM × 1,8 + NRE / 10.000). Asimov dobija iste softverske pretpostavke
i istu obradu rekurencije kao K1.

| Uređaj | Snaga | Cena (model) | Agenti 8k / 64k / alati | Agenti na 1.000 USD | TCO po agentu (3 god., kartica) |
| --- | --- | --- | --- | --- | --- |
| K1 D-48 Duo, 14 nm | 394 W | 8.914 | 256 / 112 / 512 | 28,7 / 12,6 / 57,4 | 43 / 99 / 22 |
| K1 D-64 Duo, 14 nm | 484 W | 8.983 | 272 / 160 / 672 | 30,3 / 17,8 / 74,8 | 43 / 73 / 17 |
| **K1 D-64 Quad, 14 nm** | 937 W | 16.869 | 544 / 352 / 1344 | **32,2 / 20,9 / 79,7** | **40 / 63 / 16** |
| Asimov-like, 3 nm, 288 GB | 400 W | 12.170 | 320 / 160 / 672 | 26,3 / 13,1 / 55,2 | 45 / 90 / 21 |
| Asimov-like, 3 nm, 864 GB | 400 W | 27.722 | 320 / 160 / 672 | 11,5 / 5,8 / 24,2 | 94 / 187 / 45 |
| GPU 2029, 9.000 USD | 600 W | 9.000 | 320 / 192 / 800 | 35,6 / 21,3 / 88,9 | 39 / 64 / 15 |
| GPU 2029, 16.500 USD | 600 W | 16.500 | 320 / 192 / 800 | 19,4 / 11,6 / 48,5 | 62 / 103 / 25 |

Šta se vidi:
- **Silicijum je mali deo cene kartice.** Čip od 600 mm² na 3 nm košta ~400 USD (pretpostavljena površina), K1 na 14 nm ~35–47 USD (bez kućišta); memorija
  je ~1.900 USD po čipu (128 GB) do ~13.000 USD (864 GB). Ušteda od 14 nm po komadu je zato nekoliko procenata
  cene kartice, ne višestruka. Prava ušteda 14 nm je u jednokratnom trošku (maske, IP), ne u ceni komada.
- **Performanse po ceni određuje memorija: koliko propusnosti dobijemo po dolaru memorije.** Quad ima četiri jeftina
  čipa sa po 1024 bita LPDDR5X (ukupno ~4,4 TB/s nominalno), pa po dolaru daje ~1,2–1,6× više agenata od jednog
  Asimov-like čipa sa 288 GB. Asimov sa 864 GB plaća kapacitet koji roju srednjih hibridnih modela ne treba.
- **Prema GPU-u od 9.000 USD K1 Quad je otprilike izjednačen ili malo slabiji** (TCO 40 / 63 / 16 prema 39 / 64 / 15);
  prema 16.500 USD je ~1,5× bolji. Cena GPU-a sadrži maržu NVIDIA-e, a naša je BOM × 1,8.
- Ova poređenja važe pri potvrđenoj propusnosti (A2, A4 u `PRETPOSTAVKE.md`); u pesimističkom scenariju prednost
  nestaje (`step2/PESIMISTICKI.md`).

*Dopuna (13. dec 2026):* kapacitet je prevelik za ovaj model. Quad sa 256 GB ima iste agente uz ~41 % nižu cenu
(54,6 / 35,4 / 135 na 1.000 USD, 1,5–1,7× GPU od 9.000 USD). Bolje korišćenje računanja ne menja poredak. Vidi
`FAZE_I_POLUGE.md` i P-011.

## 3. Orbita: oblast nije prazna

| Ko | Šta |
| --- | --- |
| NVIDIA | Space-1 Vera Rubin modul za orbitalne data centre (mart 2026), Jetson Orin i IGX Thor za letelice |
| SpaceX (Starmind) | do milion satelita sa orbitalnim računanjem; FCC odobrenje 25. nov 2026; Rubin GPU i Vera CPU u satelitima AI1; prvi lansiranja Q4 2027; sopstveni čipovi kasnije (projekat Terafab sa Teslom i Intelom) |
| Starcloud | H100 u orbiti od nov. 2025; Starcloud-2 2027 sa Blackwell; prikupio 250 M USD |
| AMD | Versal XQR (7 nm), otporni na zračenje, kvalifikovani za let; Versal AI Core XQRVC1902 kvalifikacija 2027 |
| Microchip | PIC64-HPSC: RISC-V SoC otporan na zračenje, sa vektorskim jedinicama (NASA HPSC) |
| EdgeCortix | Sakura-II, prošao NASA testove teškim jonima |
| Axelera AI | Metis + ESA (mart 2026) |
| Intel | Starfire, SoC za svemirsko računanje i AI (avg. 2026) |
| Evropa | po ESA posteru (jun 2026) evropska rešenja su na 28 nm FD-SOI, iza AMD-ovih 7 nm; ESA podržava EDGX STERNA (Jetson Orin, ≥90 % BOM iz EU) |

Procena tržišta procesora otpornih na zračenje sa AI (jedan izvor): 0,3–0,6 mlrd USD 2026, 2,2–4,3 mlrd 2034.

Zaključak: tvrdnja da niko ne pravi AI čip za orbitu nije tačna. Orbitalni data centri koriste standardne GPU-ove
(H100, Blackwell, Rubin) sa zaštitom, a ne starije čvorove. Prostor za K1 S-varijantu je uži: evropska ili
neutralna rešenja otporna na zračenje za obradu na satelitu, gde je Evropa na 28 nm, uz uslov da lanac nabavke
odgovara kupcu (ESA traži pretežno evropski BOM, a K1 bi se pravio u Koreji).

## 4. Rusija

Javni plan ruskog orbitalnog data centra nismo našli. „Biro 1440“ (IKS Holding) gradi komunikacionu niskoorbitnu
grupaciju „Rassvet“ (prvih 16 serijskih satelita mart 2026), ne orbitalno računanje. Roskosmos u istom periodu
navodi Rusku orbitalnu stanicu (razmeštanje od 2028) i nacionalni projekat „Kosmos“ (2,2 bilion rubalja 2026–2030).
