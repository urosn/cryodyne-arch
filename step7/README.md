# Korak 7 — više čipova i opsluživanje (započet 5. dec 2026)

## 7a · Podeljene uloge na kartici Duo (`disagg_sim.py`)

Pitanje: da li jedan čip rev C na kartici Duo treba da radi samo obradu ulaza (prefill), a drugi samo
dekodiranje, po uzoru na DUET (Kanani i dr., UW-Madison, arXiv 2603.15530)? Model: oba čipa drže sve
težine; snimci agenata žive na čipu za dekodiranje, a čip za obradu ulaza ih čita preko veze C2C i vraća
novo stanje i KV (prenos se preklapa sa računanjem). Iste softverske mere kao osnova.

| Scenario | Zajednički rad (osnova) | Podeljene uloge (C2C 32–128 GB/s) | Odnos (krug < 10 s) |
| --- | --- | --- | --- |
| 8k | 512 / 320 | 384 / 120 | **0,38×** |
| 64k, deljeni prefiks | 184 / 160 | 136 / 112 | **0,70×** |
| izlazi alata 512 | 1024 / 672 | 1024 / 216 | **0,32×** |

Ćelija: agenata sa p95 prvog tokena < 1 s / p95 kruga < 10 s. **Zaključak: sa dva ista čipa podela
uloga je znatno lošija.** Prvi token stiže brzo (čip A ima ceo svoj račun za obradu ulaza), ali čip za
dekodiranje ima samo pola propusnosti memorije (1,1 umesto 2,2 TB/s) i pola mesta za sesije (svaki čip
drži sve težine), pa krug traje predugo. DUET dobija jer su mu paketi *različiti* (vektorske jedinice +
12 TB/s HBM3e za dekodiranje). Za nas bi ideja imala smisla samo sa posebnim, manjim čipom za
dekodiranje (kasnija generacija), ne sa dva rev C. Brzina C2C ovde ne utiče na rezultat: prosečan
saobraćaj je 0,7–1,5 GB/s.

## 7b · Saobraćaj preko veze C2C u zajedničkom radu (`c2c_model.py`)

| Scenario | Tokena/s (Duo) | EP (eksperti podeljeni) | EP + kodiranje eksponenata | PP (slojevi podeljeni) |
| --- | --- | --- | --- | --- |
| 8k, 320 agenata | ~44.700 | 17,6 GB/s (vrh ~53) | 12,6 GB/s (vrh ~38) | 0,18 GB/s |
| 64k, 160 agenata | ~12.900 | 5,1 GB/s (vrh ~15) | 3,7 GB/s (vrh ~11) | 0,05 GB/s |
| alati 512, 672 agenata | ~27.100 | 10,7 GB/s (vrh ~32) | 7,7 GB/s (vrh ~23) | 0,11 GB/s |

Po tokenu: EP 393 KB (2 × 2048 × 2 B × 48 MoE slojeva), PP 4 KB. Vrh = 3 × prosek (pretpostavka).
**Preporuka:** veza C2C od ≥ 64 GB/s u svakom smeru pokriva i EP; uz PP je dovoljna i znatno sporija veza.
Za mnogo agenata PP drži oba čipa punim (dve grupe agenata u protoku), pa je PP prirodan podrazumevani
način; EP ostaje za mali broj agenata sa velikim batch-em po ekspertu. Kodiranje eksponenata na vezi C2C
(LEXI) smanjuje EP saobraćaj ~28%, ali nije neophodno.

Ograničenja: model prvog reda; u PP nisu modelovani mehurići protoka (pipeline bubbles) ni neravnoteža
slojeva; vrh opterećenja je pretpostavka.

## 7c · Ethernet kao veza C2C, po uzoru na Tenstorrent (`eth_c2c.py`, 12. dec 2026)

Poređenje sopstvenog protokola na 32G (37a), Etherneta 100GBASE-R / 400G sa lakim slojem K1-link i RoCEv2 / UEC:
kapacitet porta, EP all-to-all na 2–32 čipa (prsten, torus, svič), površina, snaga i agenti po vatu.
Port x8: 28,4 / 24,4 / 48,7 GB/s (A / B1 / B2). Unutar Duo i Quad sve opcije imaju rezervu (B1 22 % i 62 % na vrhu);
iznad četiri čipa K1 sa tri porta mora kroz svič. Ethernet B1 +2,1 mm² na 14 nm, agenti po vatu −0,1 %.
Izveštaj: `docs/eth_c2c/`.
