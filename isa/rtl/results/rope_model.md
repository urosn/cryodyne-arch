# Rotation engine: equation (3) of the timing model against the RTL (task 85, 17 Dec 2026)

`rope_cycles.md` showed that equation (2) of xcrysim, which times `DMA.ROPE` / `DMA.ROPE2` by the slowest of three
streams (read, lanes, write), misses one cost of the RTL engine: reading each row (x, cos, sin) from the tile
SRAM. This note adds that term, calibrates it on the RTL and reruns the field step. Everything below marked
*measured* comes from Icarus runs of `xcry_dma.v` + `xcry_rope.v` (0 bytes of difference from xcrysim in every
case); everything marked *estimate* comes from xcrysim.

## 1. Equation (3)

Per row the engine reads ℓ SRAM lines through P read ports, then spends a fixed number of cycles c_x on the SRAM
latency and the hand-over to the lanes:

$$\ell = 2\left\lceil \tfrac{h\,e_x}{64} \right\rceil + 2\left\lceil \tfrac{h\,e_{cs}}{64} \right\rceil,\qquad c_r = \left\lceil \tfrac{\ell}{P} \right\rceil + c_x \tag{3a}$$

(two halves of x, then cos and sin; h = rotated pairs a row, e = bytes an element, 64 B lines). The lanes take
⌈h/L⌉ cycles a row and the write side two output chunks a row, w_r = 2⌈h e_dst / W⌉. A row costs the slowest of the
three, and rows follow each other:

$$e_{row} = \max\left(c_r,\ \left\lceil \tfrac{h}{L} \right\rceil,\ w_r\right),\qquad t_{ROPE} = 8 + \left\lceil \tfrac{4n}{64} \right\rceil + n\,e_{row} + f \tag{3b}$$

with f = 10 cycles to fill and drain the pipeline. When the copy of the unrotated part cannot be skipped
(R < D on a narrower destination), the RTL copies first and rotates after, so the copy time of equation (2) is
added in front.

`DMA.ROPE2` reads from LPDDR5X in groups of G = 16 rows; with ng = ⌈n/G⌉ groups, rd the read time of equation (2),
r_g = ⌈rd/ng⌉ and e_g = G e_row + 7 (a bubble between groups):

$$t_{ROPE2} = 8 + r_g + \left\lceil \tfrac{4n}{64} \right\rceil + (ng-1)\max(e_g, r_g) + n_{last}\,e_{row} + f \tag{3c}$$

**Replaced (`rope_groups.md` §5):** since several groups are in flight in the RTL, xcrysim no longer uses the closed
form (3c) but times the groups one by one: arrival at the rate of the read, a window of `kvrot_groups_in_flight` = 2
groups, and the engine taking every group that has arrived in one handover. The numbers below marked *eq. (3)* are
from that version.

plus the copy of the second destination when it is wider than R, and never less than the write term of
equation (2).

**Calibrated values** (`isa/xcry.yaml`, `kvrot_*`): P = 3 read ports, c_x = 2, f = 10, G = 16, bubble 7. For FP8
keys with R = 128 and BF16 cos / sin (h = 64): ℓ = 2·1 + 2·2 = 6 lines, c_r = ⌈6/3⌉ + 2 = 4 cycles a row; for BF16
keys ℓ = 8 and c_r = 5; for R = 64 with FP8 keys ℓ = 4 and c_r = 4. The lanes take ⌈64/16⌉ = 4 cycles with 16 lanes
and 2 with 32, so with 16 lanes reading and lanes are balanced, and with 32 lanes the reading is the limit. The
estimate before the measurement was c_r ≈ 3; the RTL says 4.

The model is selected with `kvrot_model`: `eq3` (new default), `eq2` (the old equation, kept for comparison and
for the tests that check its terms) or `passes` (the old prototype in passes).

## 2. Calibration: one tile (measured RTL against the model)

`python3 cosim_units.py rope_model` (21 cases, every one 0 bytes of difference). Cycles of the whole instruction:

**`DMA.ROPE`, SRAM → SRAM, FP8, R = 128, D = 128:**

| n rows | lanes / write port | RTL | eq. (3) | eq. (2) |
| ---: | --- | ---: | ---: | ---: |
| 16 | 16 / 64 B | 84 | 83 | 72 |
| 16 | 32 / 128 B | 82 | 83 | 40 |
| 32 | 16 / 64 B | 150 | 148 | 136 |
| 32 | 32 / 128 B | 148 | 148 | 72 |
| 64 | 16 / 64 B | 282 | 278 | 264 |
| 64 | 32 / 128 B | 282 | 278 | 136 |
| 128 | 16 / 64 B | 542 | 538 | 520 |
| 128 | 32 / 128 B | 542 | 538 | 264 |
| 64, BF16 keys | 16 / 64 B | 344 | 342 | 264 |
| 64, BF16 keys | 32 / 128 B | 340 | 342 | 264 |
| 64, R = 64 (copy not skipped) | 16 / 64 B | 374 | 406 | 136 |
| 64, R = 64 (copy not skipped) | 32 / 128 B | 372 | 406 | 136 |

Equation (3) is within ±1 % of the RTL wherever the copy is skipped (the usual case: R = D or a separate raw
destination); equation (2) was 4–52 % short. With the copy not skipped equation (3) is 9 % long, because the RTL
starts reading the first rows while the copy drains; that case does not occur in the field step.

**`DMA.ROPE2`, LPDDR5X → SRAM, FP8, R = 128, 16 lanes / 64 B unless noted:**

| n rows | D | RTL | eq. (3) | eq. (2) |
| ---: | ---: | ---: | ---: | ---: |
| 16 | 128 | 138 | 124 | 72 |
| 32 | 128 | 214 | 196 | 136 |
| 64 | 128 | 356 | 333 | 264 |
| 128 | 128 | 638 | 607 | 520 |
| 16 | 512 | 188 | 247 | 172 |
| 32 | 512 | 276 | 412 | 336 |
| 64 | 512 | 484 | 742 | 664 |
| 64, 32 / 128 B | 128 | 352 | 333 | 172 |
| 64, 32 / 128 B | 512 | 484 | 742 | 664 |

The totals of `DMA.ROPE2` do not compare directly: the RTL test bench has LPDDR5X stubs with about 44 cycles of
latency and 128 B/cycle, while xcrysim models 50 B/cycle and no latency. So at D = 512, where the read dominates,
both models are long. What compares is the cost the rotation adds on top of a plain `DMA.2D` of the same chunk,
in each world:

| D | RTL | eq. (3) | eq. (2) |
| ---: | ---: | ---: | ---: |
| 128 (n = 64) | +248 | +161 | +92 |
| 512 (n = 64) | +184 | +78 | 0 |

Equation (3) closes about half of the gap left by equation (2). **Corrected (`rope_start.md`):** the first version of
this note blamed the rest on a late start of the engine, as if pass A requested every row first. A direct probe of
the start shows otherwise: the engine already starts once the first group of 16 rows is in (68 cycles at D = 128,
n = 64; 116 at D = 512), and its own time (288 cycles at D = 128, n = 64) equals the 287 of equation (3). The rest
of the gap comes from the two LPDDR5X models (the test bench has 44 cycles of latency, so each group of pass A
waits that long) and from pass A keeping only one group in flight, while equation (3) assumes the groups stream in
back to back.

**Update (`rope_groups.md`):** the RTL rows of `DMA.ROPE2` above are after several groups in flight (before: 140 /
220 / 382 / 696 at D = 128 and 190 / 304 / 532 at D = 512; added cost +274 / +232). Pass A now runs two groups ahead,
so the 44 cycles of latency of each group are mostly hidden; what remains of the gap is the latency of the first
group and the test bench model of LPDDR5X.

## 3. Whole chip (24 tiles, mesh, 8 controllers), D-chunk of the field step

Largest tile, cycles of `DMA.ROPE2` against the plain read of the same chunk (RTL measured, models estimate):

| D | RTL | eq. (3) | eq. (2) | passes |
| ---: | --- | --- | --- | --- |
| 128 | 504 vs 342 (+162) | 349 vs 207 (+142) | 264 (+57) | 463 |
| 512 | 1 374 vs 1 288 (+86) | 771 vs 693 (+78) | 693 (0) | 949 |

On the whole chip the read is shared by 24 tiles, so the rotation hides better; equation (3) is now within a few
tens of cycles of the RTL's added cost, while equation (2) said the rotation was free at D = 512.

## 4. What changes in the field step (xcrysim, estimate)

`examples/field_decode.py`, cycles relative to V1 (no RoPE of the keys), equation (2) → equation (3):

| Where | D | lanes / port | V2R | V2D |
| --- | ---: | --- | --- | --- |
| one tile | 128 | 16 / 64 B | 1.71 → 1.75 | 1.33 → 1.47 |
| one tile | 128 | 32 / 64 B | 1.41 → 1.75 | 1.33 → 1.47 |
| one tile | 128 | 32 / 128 B | 1.41 → 1.75 | 1.24 → 1.47 |
| one tile | 512 | 16 / 64 B | 1.20 → 1.21 | 1.01 → 1.07 |
| one tile | 512 | 32 / 64 B or 128 B | 1.12 → 1.21 | 1.01 → 1.07 |
| chip, 24 tiles | 128 | 16 / 64 B | 1.36 → 1.38 | 1.29 → 1.31 |
| chip, 24 tiles | 128 | 32 / 64 B | 1.27 → 1.38 | 1.29 → 1.31 |
| chip, 24 tiles | 128 | 32 / 128 B | 1.27 → 1.38 | 1.22 → 1.31 |
| chip, 24 tiles | 512 | 16 / 64 B | 1.07 → 1.06 | 1.03 → 1.06 |

The equation (2) column reproduces the published numbers of `CHANGES_v0.4.5.md` §3 and `rope_cycles.md` §6, so the
baseline is the same. What changes in the published claims:

1. **Gemma 4 E2B (D = 512, p-RoPE 0.25):** "RoPE of the keys almost free" (1.01×) becomes about 1.07× on one tile
   and 1.06× on the chip. `DMA.ROPE2` still saves most of what V2R costs on one tile (1.21×), but on the chip at
   D = 512 the two are now close (1.06 against 1.06).
2. **32 lanes and a 128 B write port:** "1.24× instead of 1.33×" (CHANGES §3 and §4, D-019) no longer holds. The
   engine reads rows at about 4 cycles a row whatever the lanes, so 32 lanes gain nothing in any case measured.
   This strengthens D-019 (16 lanes, 64 B port) and removes the reason to revisit it for D = 128 heads.
3. **CHANGES_v0.4.4:** V2R with 32 lanes (1.41×) is no longer close to V2Z (1.36×); it is 1.75× like 16 lanes.
4. `DMA.ROPE2` still beats `DMA.ROPE` everywhere, by 1.75 → 1.47 on one tile at D = 128 and by a hair on the chip at
   D = 512.

After several groups in flight (`rope_groups.md` §6, 16 lanes / 64 B) the V2D column of equation (3) becomes 1.45
(one tile, D = 128), 1.07 (one tile, D = 512), 1.30 (chip, D = 128) and 1.06 (chip, D = 512); V2R does not change.

## 5. Open

- **One group in flight in `DMA.ROPE2`:** done (`rope_groups.md`): pass A two groups ahead, groups counted from the
  SRAM writes of the network interface, so the acknowledgements were not changed.
- **Write term of equation (2)** used as the floor of `DMA.ROPE2` is pessimistic at D = 512 on one tile (648
  against the RTL's 532 for the whole instruction); it does not change the field step, where the read dominates.
- **Copy not skipped** is 9 % long (above).
- **Test bench LPDDR5X** (44 cycles, 128 B/cycle) differs from the xcrysim model (0 cycles, 50 B/cycle); a common
  model would let the totals of `DMA.ROPE2` be compared directly.

## 6. How to rerun

```
cd isa/rtl
python3 cosim_units.py rope_model      # 21 RTL runs against eq. (3) and eq. (2), ~40 min
cd ..
python3 -m pytest tests/test_rope_model.py
```

Equation (2) stays available with `kvrot_model: eq2` in the timing block of `xcry.yaml`.
