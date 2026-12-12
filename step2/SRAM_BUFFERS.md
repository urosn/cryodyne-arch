# Više SRAM-a po polju za bafere i prefill? (12. dec 2026)

Skripta `step2/sram_buffers.py`, rezultat `step2/results/sram_buffers.csv`. Analitički model (roofline) po kernelu, sa
parametrima iz `revd_22nm.py` i `node14_levers.py` (14 nm na 1,15 GHz) i oblikom Qwen3-Next-80B-A3B. Za svaki kernel:
koliki blok SRAM dozvoljava, koliki blok treba da čip bude ograničen računanjem, i iskorišćenje = min(1, dozvoljeno /
potrebno). To je **gornja granica** dobitka od SRAM-a; ne meri konflikte banaka ni trošak DMA (to meri xcrysim).
Pretpostavke: LPDDR5X 1024 bita, 8533 MT/s, efikasnost 0,8; 0,5 MB po polju rezervisano; MXFP4 0,53 B po težini.

| Kernel | Šta odlučuje | 2,5 MB po polju (danas) | Da li više SRAM-a pomaže |
| --- | --- | --- | --- |
| guste projekcije (in/out, q/k/v) | blok tokena po polju | dozvoljeno 488 tokena, potrebno 215–366 | ne: već ograničeno računanjem |
| atencija u prefill-u (GQA, d = 256) | blok upita Bq | dozvoljeno 192, potrebno 26–44 (kernel koristi 64) | ne |
| MoE eksperti, jedan agent, 8k | tokeni po ekspertu (8192 · 10 / 512 = 160) | iskorišćenje 0,74 (22 nm D-48) do 0,44 (14 nm D-64) | **ne**: ograničenje je broj tokena po ekspertu, ne SRAM |
| MoE, zajednički prefill 32 agenta | isto | 1,0 | — (pomaže grupisanje prefill-a, `isa/xcc/prefill_batch.py`) |
| dekodiranje, KV zajedničkog prefiksa od 8k u SRAM-u | prefiks ~98 MB mora ceo da stane | ne staje | tek sa 5 MB po polju: −5,8 % saobraćaja pri batch-u 1, −0,5 % pri batch-u 32 |

Cena (procena, model površine i cene iz istih skripti): 3,5 MB po polju = +24 mm² (D-48) / +32 mm² (D-64) na 14 nm i
oko +13–15 % cene čipa; 5 MB = +60 / +80 mm² i oko +33–38 %. Uz to nov profil polja (T2), dakle rE i ponovno
prevođenje tela jezgara (P-009).

**Zaključak.** Na 14 nm ostati na 2,5 MB po polju (profil T1). Jedino mesto gde je prefill ograničen nije SRAM, nego
MoE pri jednom agentu: na 14 nm (brže računanje) ekspert treba ~366 tokena da bi čip bio ograničen računanjem, a pri
promptu od 8k dobija 160. To se rešava grupisanjem prefill-a više agenata, ne SRAM-om. Ovo potvrđuje raniji nalaz
koraka 2a (`step2/README.md`, nalaz 3) i Q-003 za drugu ulogu SRAM-a (baferi, ne stanje).
