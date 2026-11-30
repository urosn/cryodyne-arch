# K1 rev B — kandidat arhitekture (30. nov 2026)

Status: **kandidat, ne zamrznuta odluka.** Brojke su iz modela prvog reda (`arch_model.py`,
`noc_model.py`) i pretpostavki za 22 nm iz `variants.yaml`.

## Šta se menja u odnosu na prvu skicu K1

Prva skica je imala sve memorijske ulaze na donjoj ivici, i to raspoređene po vrsti saobraćaja
(težine u kolone 0–1, stanje u kolonu 2, KV u kolonu 3). Proračun opterećenja mreže na čipu
(`results/noc_loads.csv`) pokazao je da to stvara usko grlo:

| Raspored memorijskih ulaza | Najopterećenija veza mreže | Najopterećeniji ulaz | Potrebna širina veze na 1 GHz |
| --- | --- | --- | --- |
| A — sadašnja skica | ~160–200 GB/s | ~160–265 GB/s | ~230–285 B/takt |
| B — 4 zajednička ulaza dole | ~80 GB/s | ~105 GB/s | ~115 B/takt |
| **C — PHY na dve ivice, 4 ulaza gore + 4 dole** | **~27 GB/s** | **~54 GB/s** | **~40 B/takt** |

(Scenariji P2, P3, P7, D1; stanje u FP32 ili FP16; iskorišćenje veze 70%, pretpostavka.)

## Rev B ukratko

- **Memorija na dve ivice.** LPDDR5X PHY je podeljen: kanali 0–7 (256 bita) na gornjoj ivici,
  kanali 8–15 na donjoj. Usput se rešava i problem mesta na obodu čipa (shoreline) za 16 PHY-ja.
- **Memorijski blokovi na obe ivice.** Na svakoj ivici: strujanje težina (weight streaming),
  upravljač stanja (state manager), upravljač KV keša (KV cache manager) i zajednički memorijski
  sloj (memory-side crossbar) sa 4 ulaza u mrežu, po jedan u svaku kolonu.
- **Polja se služe sa bliže ivice.** Redovi 0–1 čitaju sa gornje memorije, redovi 2–3 sa donje.
  Kompajler zato smešta težine, stanje i KV svakog polja u kanale njegove ivice.
- **Mreža na čipu (NoC):** 2D mreža 4 × 4, usmeravanje XY, veze od **512 bita (64 B/takt)**,
  što daje rezervu od oko 1.6 puta prema potrebnih ~40 B/takt. Ulazi iz memorijskog sloja:
  **1024 bita (128 B/takt)** ili dve veze od 512 bita. Polazna osnova: FlooNoC (otvoren kod).
- **Kontrola na bočnim ivicama.** PCIe i upravljačko jezgro (CVA6) levo, veza čip–čip desno.
- Računanje, SRAM i polja kao kod V7: 128 TFLOPS FP8, 32–48 MB SRAM, 16 polja sa sistoličkim
  nizom 64 × 64, vektorskom jedinicom i Snitch upravljačkim jezgrom.

## Osetljivost brzine K1 na pretpostavke (`results/k1_sensitivity.csv`)

Promena u odnosu na osnovu, u procentima tokena/s (P = po korisniku, D = ukupno):

| Promena pretpostavke | P1 | P2 | P3 | P4 | P7 | D1 | D3 | Prompt 8k (P2) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| iskorišćenje DRAM 0.6 umesto 0.8 | −25 | −25 | −25 | −25 | −25 | −25 | −25 | 0 |
| iskorišćenje DRAM 0.9 | +12 | +12 | +12 | +12 | +12 | +12 | +12 | 0 |
| PHY 6400 MT/s | −25 | −25 | −25 | −25 | −25 | −25 | −25 | 0 |
| PHY 3200 MT/s | −62 | −62 | −62 | −62 | −62 | −62 | −62 | 0 |
| stanje u FP16 | +2 | +3 | +1 | 0 | +7 | +6 | +61 | 0 |
| KV keš u FP8 | +6 | +8 | +43 | +67 | +6 | +9 | +4 | 0 |
| iskorišćenje računanja 0.4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | +75 (sporije) |
| takt −20% | 0 | 0 | 0 | 0 | 0 | 0 | 0 | +25 (sporije) |
| kartica sa 2 čipa | +81 | +80 | +81 | +81 | +81 | +80 | +80 | −44 (brže) |

Model ne obuhvata: nebalans i kašnjenje MoE eksperata, kašnjenje memorije, neidealno
preklapanje računanja i prenosa, energiju. Ti efekti se procenjuju u koraku 6.

## Serverska verzija: ECC (dodato 30. nov)

Serverski kupci traže zaštitu memorije od grešaka. LPDDR5X nema bočni ECC kakav imaju serverski
DDR5 moduli, pa se dodaje **inline ECC** u memorijskom kontroleru: kodovi se čuvaju u istoj
memoriji. Pretpostavka u TCO modelu: gubitak ~12.5% kapaciteta i ~10% propusnosti. Ostalo za
serversku karticu: pasivno hlađenje, spoljne veze čip–čip na konektorima, BMC/telemetrija,
SR-IOV i izolacija korisnika. Čip je isti (D-003).
