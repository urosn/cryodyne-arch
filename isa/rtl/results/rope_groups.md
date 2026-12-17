# Several groups of `DMA.ROPE2` in flight (task 85, 17 Dec 2026)

Uroš, 17 Dec 2026: „Spoji i radi više grupa“. `rope_start.md` §3 left this open: pass A of `DMA.ROPE2` fetched the
next group of 16 rows only when the engine took the previous one, so every group waited a whole LPDDR5X latency.
This note builds the change, measures it before and after on one tile and on the whole chip at D = 128 and 512, and
updates equation (3) of xcrysim. Everything marked *measured* comes from Icarus runs (0 bytes of difference from
xcrysim in every run); everything marked *estimate* comes from xcrysim.

## 1. What changed in the RTL

**How a group is known to be in.** The old RTL handed a group to the engine only once every byte it had written
was acknowledged (`acked + ack_bytes >= total`). The acknowledgements of `xcry_nif.v` carry only a byte count, the
same for the raw rows of pass A and the rotated rows of the engine, and the controllers answer groups out of order,
so a count alone cannot tell which group is complete. `rope_start.md` proposed a bit in the acknowledgement. The
build does without it: the network interface (`xcry_nif.v`) now exports, for every data flit it writes into the
tile SRAM that asks for an acknowledgement, its address, length and the tile to acknowledge (`sink_w`, 54 bits).
The DMA keeps the writes addressed to itself and adds their bytes to the group their address falls in (`gcnt`), so
a group is complete when its count reaches its raw bytes. The acknowledgement path and the network flits are
unchanged.

**Window.** Pass A now issues up to RK = 2 groups ahead of the engine (group j is requested once group j − 2 went to
the engine). When the engine is free it takes every leading group that is complete in one handover, so after a
delay it rotates two groups back to back without the bubble between them.

**Not changed:** the ISA, the lanes and the write port (D-019: 16 lanes, 64 B), `xcry_rope.v`, the network. One
condition, as before: the raw rows must not overlap the destination rows of a later group.

Files: `xcry_nif.v` (`sink_w` port), `xcry_tile.v` and `tb_dma.v` (wiring), `xcry_dma.v` (group counters, window,
handover).

## 2. One tile, `DMA.ROPE2`, FP8, R = 128, 16 lanes / 64 B (measured)

Cycles of the whole instruction, test bench LPDDR5X (44 cycles of latency, 128 B/cycle):

| n | D | before (one group) | after (RK = 2) | change |
| ---: | ---: | ---: | ---: | ---: |
| 16 | 128 | 140 | 138 | −1 % |
| 32 | 128 | 220 | 214 | −3 % |
| 64 | 128 | 382 | 356 | −7 % |
| 128 | 128 | 696 | 638 | −8 % |
| 16 | 512 | 190 | 188 | −1 % |
| 32 | 512 | 304 | 276 | −9 % |
| 64 | 512 | 532 | 484 | −9 % |
| 64, 32 lanes / 128 B | 128 | 374 | 352 | −6 % |
| 64, 32 lanes / 128 B | 512 | 526 | 484 | −8 % |

With 16 rows there is only one group, so nothing changes. From 32 rows on, the engine no longer waits a latency
between groups. The start of the engine stays where it was (62 / 68 / 72 / 110 / 120 cycles for n = 16 / 64 / 128 at D = 128 and n = 16 / 64 at D = 512), within bound (1) of
`rope_start.md`.

## 3. Whole chip, 24 tiles, mesh, 8 controllers (measured)

Slowest tile, cycles of `DMA.ROPE2` for the D-chunk of the field step; the plain read of the same chunk (`DMA.2D`) is
342 at D = 128 and 1 288 at D = 512:

| D | before | after | change | added over the plain read |
| ---: | ---: | ---: | ---: | --- |
| 128 | 512 | 504 | −1.6 % | +170 → +162 |
| 512 | 1 392 | 1 374 | −1.3 % | +104 → +86 |

The chip gains much less than one tile, because there the 24 tiles share the eight controllers: the read itself is
the limit, and a tile that reads further ahead takes controller time from its neighbours. The fastest tile gets
faster (396 → 358 at D = 128), the slowest barely moves. At D = 512 the fastest tile gets slower (770 → 830) while
the slowest gets faster, so the spread narrows.

## 4. Variants tried and not kept (measured)

| Variant | one tile, D = 128, n = 16 / 64 / 128 | one tile, D = 512, n = 16 / 64 | chip D = 128 | chip D = 512 |
| --- | --- | --- | ---: | ---: |
| before (one group) | 140 / 382 / 696 | 190 / 532 | 512 | 1 392 |
| window 1, first group of 4 rows | 136 / 364 / 658 | 210 / 546 | 492 | 1 422 |
| window 2, first group of 4 rows | 122 / 346 / 640 | 170 / 490 | 524 | 1 430 |
| window 4, first group of 4 rows | 122 / 340 / 632 | 170 / 494 | 540 | 1 430 |
| window 4, groups of 16 | 138 / 350 / 642 | 188 / 492 | 528 | 1 374 |
| **window 2, groups of 16 (kept)** | **138 / 356 / 638** | **188 / 484** | **504** | **1 374** |

A small first group (4 rows) starts the engine at about 30 cycles instead of 68 and is the best on one tile, but
it costs 2–3 % on the chip at D = 512 (more requests to the shared controllers, each of them shorter). A window of 4
groups is as good as 2 on one tile but worse on the chip at D = 128, because the tiles that read ahead crowd the
others. Window 2 with groups of 16 is the only variant that is not worse than before anywhere.

## 5. Equation (3) of xcrysim (estimate)

Equation (3c) of `rope_model.md` assumed the groups stream in back to back. xcrysim now follows the RTL: the rows
arrive at the rate of the whole read, a = rd / n cycles a row, after the positions; group j is requested once group
j − K went to the engine (K = `kvrot_groups_in_flight` = 2); when free the engine takes every group that has
arrived, up to K at once. With s_j the arrival of group j, h_j its handover and m_j its rows:

$$s_j = \max\!\left(s_{j-1},\ h_{j-K}\right) + a\,G_j,\qquad s_{-1} = 8 + \left\lceil \tfrac{4n}{64} \right\rceil \tag{1}$$

$$t_{next} = \max(t, s_j) + m_j\,e_{row} + \begin{cases} 7 & \text{more groups follow} \\ f & \text{last} \end{cases} \tag{2}$$

(G_j = 16 rows, e_row and f as in equation (3b) of `rope_model.md`.) On one tile, FP8, R = 128, 16 lanes:

| n | D | RTL after | eq. (3), new | eq. (3), old |
| ---: | ---: | ---: | ---: | ---: |
| 16 | 128 | 138 | 124 | 124 |
| 64 | 128 | 356 | 333 | 340 |
| 128 | 128 | 638 | 607 | 628 |
| 16 | 512 | 188 | 247 | 247 |
| 64 | 512 | 484 | 742 | 742 |

One thing the model cannot show: xcrysim's LPDDR5X has no latency, so a group arrives 16 a cycles after it is
asked for, and the window K changes nothing there (`tests/test_rope_model.py`). What the new model adds is the
handover of several groups at once (fewer bubbles of 7 cycles) and the timing group by group instead of the closed
formula (3c). The gain of the RTL comes from hiding the 44 cycles of latency each group of pass A waits on the test
bench, which the model leaves out. At D = 128 the model is now 5–10 % short of the RTL (the test bench LPDDR5X has 44 cycles of latency, xcrysim none);
at D = 512 the totals still do not compare, because xcrysim reads at 50 B/cycle and the test bench at 128 B/cycle
(`rope_model.md` §5). On the chip the model gives 349 and 771 cycles (D = 128 and 512), against 349 and 774 before.

New timing fields in `xcry.yaml`: `kvrot_groups_in_flight: 2` (RK of `xcry_dma.v`) and
`kvrot_first_group_rows: 16` (kept as a field so the small first group can be modelled again).

## 6. Field step (xcrysim, estimate)

`examples/field_decode.py`, V2D (keys rotated by `DMA.ROPE2`) relative to V1, 16 lanes / 64 B:

| Where | D | eq. (3) old | eq. (3) new |
| --- | ---: | ---: | ---: |
| one tile | 128 | 1.47 | 1.45 |
| one tile | 512 | 1.07 | 1.07 |
| chip, 24 tiles | 128 | 1.31 | 1.30 |
| chip, 24 tiles | 512 | 1.06 | 1.06 (1.056) |

V2R (`DMA.ROPE`) is unchanged: 1.75 / 1.21 / 1.38 / 1.06.

## 7. Cost (measured, Yosys)

`python3 lint_cdc.py` on the final RTL (`results/lint_cdc_20m.md`): Verilator 0 errors, Yosys maps every unit
without latches. Generic Yosys cells (not area): `xcry_dma` with `REV` = 1 249 655 → 255 884 (+2.5 %, the group
counters and the comparators of the group addresses), `xcry_nif` 37 117 → 37 133. Verilator WIDTHEXPAND
warnings 240 → 251 (implicit zero extension in the new address arithmetic, checked by cosim). The tried
version with a window of 4 and a first group of 4 rows had 275 463 cells.

## 8. Open

- **Controller fairness.** On the chip the slowest tile limits, and it is limited by its share of the eight
  controllers, not by the DMA. A fairer arbitration in the controllers, or an order of requests that spreads the
  tiles over the controllers, would help the chip more than a deeper window (estimate, not measured).
- **Common LPDDR5X model** for the test bench and xcrysim, still open (`rope_model.md` §5).

## 9. How to rerun

```
cd isa/rtl
python3 cosim_units.py rope_model      # 21 RTL runs against eq. (3) and eq. (2)
python3 cosim_units.py rope_start      # start of the engine, 6 cases
python3 cosim_units.py chip_e          # rev E chip, includes DMA.ROPE2
```
