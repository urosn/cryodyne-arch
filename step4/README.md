# Korak 4 — sopstveni modeli jedinica K1

Modeli onoga što postojeći alati ne pokrivaju dobro. Prvi je tok podataka atencije na polju K1.

## 4a · Efikasnost atencije na sistoličkom nizu (`attn_tile_model.py`, 30. nov 2026)

Pitanje (Q-012): koliki deo vršnog računanja polja (niz 64 × 64, FP8) koristi atencija
Qwen3-Next slojeva (glava 256, GQA 16:2) pri obradi ulaza i pri dekodiranju.

**Kako je mereno.** (1) Simulacija niza procesnih elemenata po taktu (weight-stationary, mali
niz 8 × 8) računa stvarni proizvod i broji taktove. Time je potvrđena formula
`taktovi = M + K + N − 1` po stacionarnoj pločici: rezultat je tačan i broj taktova se poklapa u
svim probama. (2) Ta formula, uz ponovnu upotrebu pločica, daje taktove za GEMM. (3) FlashAttention-2
na jednom polju: blok upita od 8 glava × Br tokena (pakovanje GQA grupe, M = 512), petlja po KV
blokovima od Bc tokena, online softmax na vektorskoj jedinici, dovod K/V kroz mrežu na čipu.

**Rezultati (`results/attn_eff.csv`), 2048 novih tokena nad 64k konteksta:**

| Varijanta | Efikasnost |
| --- | --- |
| Preklapanje faza (ping-pong) + dvostruki bafer stacionarnih vrednosti | **0,97** |
| Bez preklapanja faza | 0,70 |
| Bez dvostrukog bafera | 0,73 |
| Bez oba | **0,56** |
| Vektorska jedinica 128 op/takt | 0,97 |
| Vektorska jedinica 64 op/takt | 0,79 |
| Vektorska jedinica 64 op/takt i spora eksponencijalna funkcija (~16 op) | **0,36** |
| Dovod K/V 8–32 B/takt | 0,97 (dovod nije usko grlo; glava 256 daje veliku ponovnu upotrebu) |

Na 8k konteksta vrednosti su 1–3 procentna poena niže. Dekodiranje: efikasnost računanja 0,06
(q = 1) i 0,25 (q = 4, MTP), ali je dekodiranje i tako ograničeno memorijom, pa to ne smeta.

**MoE množenje u obradi ulaza** (ekspert 2048→1024 i 512→2048): sa jednim agentom u prolazu
~40 tokena po ekspertu i efikasnost 0,62; sa dva i više agenata ~1,0. Zato se obrada ulaza više
agenata spaja u isti prolaz (opcija `fuse` u `step2/swarm_sim.py`).

**Kako se koristi u kasnijim koracima.** Model vidi samo idealan tok podataka. Konflikti SRAM
banaka, kašnjenje mreže, upravljanje i rep posla nisu u njemu. Za simulaciju je uzeto
**0,97 × 0,85 ≈ 0,80**, uz raspon 0,56–0,90. Poređenja radi, GPU: FlashAttention-3 na H100 u FP8
postiže ~1,2 od 1,98 PFLOPS (~0,6), a FlashAttention-4 na B200 u BF16 71%.

**Zahtevi za dizajn koji iz ovoga slede:** preklapanje faza (raspoređivanje iz kompajlera),
senka registara za stacionarne vrednosti, vektorska jedinica od bar 128 operacija po taktu po
nizu, posebna jedinica za `exp2` (jedna vrednost po traci po taktu), transponovanje K u DMA-u.

**Šta ostaje:** potvrda u koraku 6 (simulacija celog polja po taktu, sa SRAM bankama i mrežom),
pa u RTL-u.
