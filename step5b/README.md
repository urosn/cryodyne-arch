# Korak 5b — TCO model kartice i servera

Verzija 0.1, 30. nov 2026. Pokretanje: `python3 tco_model.py`. Pretpostavke: `tco_assumptions.yaml`.
Rezultati: `tco_cards.csv`, `tco_comparison.csv`, `tco_server.csv`.

## Šta model radi

1. **Cena čipa:** broj čipova po pločici od 300 mm, prinos po Poisson modelu (gustina grešaka D0),
   cena pločice, pakovanje i test.
2. **Cena kartice:** čipovi + LPDDR5X (cena po GB u rasponu 8 / 15 / 21 USD) + ploča, napajanje
   i hladnjak; prodajna cena = BOM × 1.8; dodaje se amortizacija maski i IP licenci na 10 000
   ili 50 000 kartica (plate tima nisu uključene).
3. **Brzina:** isti model prvog reda iz koraka 2a, za naše kartice i za konkurente (80% iskorišćenja
   memorije za sve). To je pošteno u smislu iste metode, ali nije zamena za stvarna merenja.
4. **Glavna mera:** tokena/s za Qwen3-Next 80B (MXFP4, kontekst 128k, scenario P3) po 1000 USD cene.

## Rezultat (osnovna cena memorije 15 USD/GB, 10 000 kartica)

| Uređaj | Cena (USD) | P3 tok/s | P3 tok/s po 1000 USD | Prompt 8k, 56B |
| --- | --- | --- | --- | --- |
| K1-22, 1 čip, 64 GB | ~3 100 (2 300–3 800) | 81 | 25.9 | 10.1 s |
| K1-22 Duo, 128 GB | ~5 200 (3 600–6 600) | 147 | 28.1 | 5.6 s |
| K1-16 Duo, 256 GB | ~9 800 (6 600–12 600) | 297 | 30.2 | 2.2 s |
| Mac Studio M5 Max 128 GB | 5 100 | 89 | 17.5 | (approx) |
| Mac Studio M5 Ultra 256 GB | 10 799 | 172 | 15.9 | (approx) |
| Mac Studio M5 Ultra 512 GB | 22 299 | 172 | 7.7 | (approx) |
| DGX Spark 128 GB | 4 699 | 40 | 8.5 | (approx) |
| Blackhole p150a 32 GB | 1 399 | ne staje | — | — |
| RTX 5090 32 GB | 1 999 | ne staje | — | — |

Obrada ulaza (prompt) za konkurente je računata sa približnim brojkama računanja i služi samo
kao orijentacija.

## Glavni nalazi

1. **Cenu kartice određuje memorija, ne čip.** Čip K1-22 košta oko 80 USD, a 64 GB LPDDR5X oko
   960 USD. Kod K1-16 Duo čipovi su oko 230 USD, a memorija oko 3 840 USD. Prelaz na 12/16 nm
   gotovo ne menja cenu kartice; menjaju je cena memorije i amortizacija maski.
2. **K1 je po meri „tokena/s po 1000 USD" oko 1.6–1.9 puta bolji od Mac Studio-a**, uz ove
   pretpostavke. Cilj „bar dvostruko bolji od najboljeg konkurenta" još nije ispunjen.
3. **Cena memorije pomera rezultat više od bilo čega drugog**: raspon cene K1-16 Duo je
   6 600–12 600 USD samo zbog cene po GB.
4. **Server:** 8 × K1-16 Duo sa ECC-om daje u modelu ~9 000 tok/s za ~90 000 USD (~100 tok/s po
   1000 USD), naspram ~68 za server sa 8 × H100. Poređenje je za H100 namerno optimistično
   (pretpostavljeno je da model staje u jedan GPU), a cena H100 servera je procena.

## Izvori za cene konkurenata

- Mac Studio M5 Ultra 256 GB i 512 GB: MacRumors, Macworld (okt 2026): 512 GB od 22 299 USD,
  11 500 USD više od iste konfiguracije sa 256 GB.
- Mac Studio M5 Max 128 GB: computingforgeeks (oko 5 100 USD).
- DGX Spark: 4 699 USD (akash.network, 2026).
- Blackhole p150a: 1 399 USD (runaihome / dev.to, 2026).
- RTX 5090: preporučena cena 1 999 USD; tržišna cena je viša.
- Cena LPDDR: SemiAnalysis (~10 USD/GB početkom 2026), ugovori 8–21 USD/GB (wccftech, maj 2026),
  TrendForce (4Q26: cene i dalje rastu, ali sporije).
