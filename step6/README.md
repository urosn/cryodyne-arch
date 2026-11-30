# Korak 6 (i 8a) — simulacija polja po događajima i raspored iz kompajlera

## 6a / 8a · Atencija na polju rev C (`tile_sim.py`, 30. nov 2026)

Polje rev C: dva sistolička niza 64 × 64, jedna deljena vektorska jedinica (VU), jedan DMA dovod,
SRAM sa 32 banke. Svaki niz obrađuje svoj blok upita; za svaki KV blok: dovod K/V → QK → softmax na VU
→ PV. Korak 8a (kompajler) daje raspored operacija i dodelu SRAM banaka baferima. Trajanja operacija
su iz `step4/attn_tile_model.py` (formula potvrđena simulacijom niza po taktu).

| Raspored | Banke | VU (op/takt po polju) | Dovod (B/takt) | Efikasnost |
| --- | --- | --- | --- | --- |
| redom (bez preklapanja) | kompajler | 256 | 44 | 0,66 |
| **ping-pong** | **kompajler** | **256** | **44** | **0,965** |
| ping-pong | rasute (heš) | 256 | 44 | 0,74 |
| ping-pong | kompajler | 128 | 44 | 0,79 |
| ping-pong | kompajler | 512 | 44 | 0,97 |
| ping-pong | kompajler | 256 | 22 | 0,93 |
| ping-pong | kompajler | 256 | 11 | 0,68 |
| redom | rasute | 256 | 44 | 0,52 |

**Zahtevi za dizajn koji iz ovoga slede:**
1. Kompajler mora da pravi ping-pong raspored **i da dodeljuje SRAM banke po baferima**. Bez dodele
   banaka efikasnost pada na ~0,74, i to je najveći pojedinačni gubitak u simulaciji.
2. VU od 256 operacija po taktu po polju (128 po nizu) je dovoljna; ispod toga je usko grlo.
3. Dovod u polje mora biti ≥ ~22 B/takt. Rev C ima 32 polja, pa svakom polju od ~874 GB/s
   (efektivno) ostaje ~22 B/takt na 1,22 GHz, odnosno granica. Zato je **multicast K/V blokova**
   kroz mrežu na čipu obavezan (16 polja čita istu KV glavu).

**Ograničenja:** model konflikta banaka je pretpostavka (kašnjenje +0,5 × udeo deljenih banaka);
nema kašnjenja mreže ni arbitraže. Sledeći korak je model mreže na čipu sa multicast-om i pravi
generator rasporeda za ceo sloj.
