# Rotation engine cycles: RTL against the timing model (task 85, 17 Dec 2026)

Question (Uroš, 17 Dec 2026): do 16 lanes and the 64 B write port (D-019) keep up with the field decode step the
way equation (2) of `CHANGES_v0.4.5.md` assumes, and where do the RTL and the model differ?

Cases: one chunk of the field step (`examples/field_decode.py`): 64 rows of FP8 E4M3 keys, cos / sin table in
BF16 with R = 128, h = 64 pairs a row. **V2D** = `DMA.ROPE2` from LPDDR5X into KR (64 × 128) and KRAW (64 × D);
**V2R** = `DMA.ROPE` of the first 128 columns of KRAW (SRAM) into KR; **read** = the plain `DMA.2D` of the same
chunk, as the reference for the LPDDR5X part. D = 128 (full RoPE) and D = 512 (Gemma 4 E2B).

How to rerun: `python3 cosim_units.py rope_cyc` (one tile, 16 / 64 and 32 / 128); the 24-tile cases are
`rope_cycle_cases(chip=True)` through `dma_case(..., timing=dict(noc_model="mesh"), rev="E", rope=(16, 64))`.
Every RTL number below comes from Icarus with **0 bytes of difference** from xcrysim in SRAM and LPDDR5X.

## 1. What is measured and what is a model

- **Measured:** RTL cycles (`tb_dma.v`, Icarus) and xcrysim cycles. Both are simulators of this repository, not
  silicon. The LPDDR5X controllers of the testbench are stubs with no latency (`LAT` = 0); one tile alone reads
  76–109 B a cycle from them, while xcrysim models 50 B a cycle (`dram_bytes_per_cycle`). So the LPDDR5X time of
  the two is not comparable on one tile; compare each rotation case with the **read** case of the same simulator.
- **Model:** equation (2), t = 8 + max(⌈B_src / bw⌉, ⌈n h / L⌉, ⌈(B_dst + B_raw) / W⌉) + hops.

## 2. Before the change: the prototype of PR 49 (16 / 64, one tile)

| Case | RTL | xcrysim | RTL parts |
| --- | ---: | ---: | --- |
| V2D D = 128 | 1 209 | 264 | copy 119, row reads 576, lanes 256, writes 192 |
| V2R D = 128 | 1 198 | 264 | copy 108, row reads 576, lanes 256, writes 192 |
| V2D D = 512 | 1 405 | 664 | copy 311, row reads 580, lanes 256, writes 192 |
| V2R D = 512 | 1 240 | 264 | copy 150, row reads 576, lanes 256, writes 192 |

The lanes took exactly the 256 cycles of equation (2). The rest was the prototype working in passes: a copy of
the rows before the rotation, then for each row a read of x, the position and the cos / sin row (9 cycles a row),
the lanes and the writes one after the other.

## 3. The change (this PR)

1. **`xcry_rope.v` in three overlapping stages:** reading row r + 1 (three SRAM lines a cycle), the lanes on row r
   and writing row r − 1 run at the same time; the lo and hi halves of a finished row wait in two output buffers.
   A line requested twice after a bank clash is no longer taken for the next row (fixed while measuring).
2. **`DMA.ROPE` without the copy:** when the source is local and has the destination's shape (same place or no
   overlap), the engine reads the source directly and pass A is skipped.
3. **`DMA.ROPE2` from LPDDR5X in groups of 16 rows:** pass A copies group g + 1 into KRAW while the engine rotates
   group g from KRAW. One counter fix in `xcry_dma.v`: a pass A write and an engine write in the same cycle each
   count toward the bytes that must be acknowledged.

The ISA, the instruction encoding, xcrysim's results and D-019 do not change.

## 4. After the change: one tile

| Case | Lanes / port | RTL | xcrysim (eq. 2) | Pass A | Engine | Engine: reading rows | Lanes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| V2R D = 128 | 16 / 64 | 280 | 264 | 15 | 264 | 194 | 256 |
| V2R D = 512 | 16 / 64 | 292 | 264 | | | | |
| V2D D = 128 | 16 / 64 | 382 | 264 | 92 | 289 | 195 | 256 |
| V2D D = 512 | 16 / 64 | 532 | 664 | | | | |
| V2R D = 128 | 32 / 128 | 278 | 136 | 15 | 262 | 194 | 128 |
| V2R D = 512 | 32 / 128 | 288 | 136 | 15 | 272 | 204 | 128 |
| V2D D = 128 | 32 / 128 | 374 | 172 | 92 | 281 | 201 | 128 |
| V2D D = 512 | 32 / 128 | 532 | 664 | 180 | 350 | 208 | 128 |

Reference reads (RTL): 108 cycles at D = 128, 300 at D = 512.

- **With 16 lanes the RTL is within 6–11 % of equation (2) for V2R** (280 / 292 against 264): the lanes take
  their 256 cycles and the fill of the three stages adds about 8.
- **V2D at D = 128 is 382 against 264**: the first group must arrive before the engine can start (pass A 92
  before the first rotation), and each group boundary leaves a short bubble.
- **A limit that equation (2) does not have:** the engine reads x, the position and the cos / sin row of each row
  from the SRAM, three lines a cycle, about three cycles a row, ~195 cycles for 64 rows. With 16 lanes this is
  hidden behind the lanes (256). With 32 lanes the lanes need only 128 cycles and the reading becomes the limit:
  the engine takes 262–281 cycles with 32 lanes against 264–289 with 16. **32 lanes gain almost nothing in the
  RTL, so the measurement supports D-019**; it does not change it.

## 5. After the change: whole chip (24 tiles at once, mesh, 8 controllers)

Each tile reads its own chunk from LPDDR5X (at D = 512 the stubs hold 16 chunks, tiles 16–23 read chunks 0–7
again). Cycles of the slowest and the fastest tile.

| Case | RTL max | RTL min | xcrysim eq. (2) max | xcrysim, model in passes, max |
| --- | ---: | ---: | ---: | ---: |
| read D = 128 | 342 | 152 | 207 | |
| V2D D = 128 | 512 | 396 | 264 | 463 |
| read D = 512 | 1 288 | 766 | 693 | |
| V2D D = 512 | 1 392 | 770 | 693 | 949 |

- **At D = 512 the rotation is hidden almost completely behind LPDDR5X:** V2D takes 8 % more than the plain read
  in the RTL (1 392 against 1 288); equation (2) says 0 % (693 = 693).
- **At D = 128 it is not:** V2D takes 50 % more than the read in the RTL (512 against 342), against 28 % in
  equation (2) (264 against 207). The reasons are those of §4: the first group, the group bubbles, and the lanes
  (256 cycles), which here are longer than the read of a tile's share.
- The absolute chip numbers of RTL and xcrysim differ for the LPDDR5X part (stubs against the 50 B a cycle model,
  and the RTL mesh with its request and acknowledgement traffic), so only the ratio to the read is compared.

## 6. What it means for the field step (xcrysim, estimate)

xcrysim can also time `DMA.ROPE` / `DMA.ROPE2` in passes, as the old prototype did (`kvrot_overlap = False`,
new timing option; the default stays equation (2)). Cycles of the field step relative to V1 (no RoPE of keys):

| Where | D | V2R | V2D, eq. (2) | V2D in passes |
| --- | ---: | ---: | ---: | ---: |
| one tile | 128 | 1.71 | 1.33 | 1.68 |
| one tile | 512 | 1.20 | 1.01 | 1.19 |
| one tile, 32 / 128 | 128 | 1.41 | 1.24 | 1.37 |
| chip, 24 tiles | 128 | 1.36 | 1.29 | 1.33 |
| chip, 24 tiles | 512 | 1.07 | 1.03 | 1.09 |

The new RTL lies between the two columns of V2D: on one tile close to equation (2) for V2R and D = 512, on the
whole chip at D = 128 nearer to the model in passes. So the advantage of `DMA.ROPE2` over `DMA.ROPE` that §3 of
`CHANGES_v0.4.5.md` reports holds clearly at D = 512, and at D = 128 on the whole chip it is small (estimate:
V2D about 1.3× against V2R 1.36×).

**Superseded (later in task 85):** `rope_model.md` adds equation (3), with the cost of reading each row from the
SRAM, calibrated on 21 RTL runs; it is now the xcrysim default. With it V2D is 1.47 / 1.07 on one tile and
1.31 / 1.06 on the chip, and 32 lanes no longer help. The columns above stay as the record of equation (2).

## 7. Other findings

- **Sign of zero.** When both inputs of a pair are exactly zero, the RTL writes +0 and xcrysim −0 (E4M3 byte
  0x80); the cause is probably the zero handling of the FP32 helpers, not traced further. The value is the same; random test data
  never meets it, an all-zero chunk does. Not changed here.
- A test bug was fixed on the way: the 24-tile setup bound the number of chunks late, so at D = 128 tiles 16–23
  read empty LPDDR5X and only the sign of zero differed.

## 8. Area of the changed engine (Yosys + ASAP7, `area_rope.csv`)

The second output buffer and the request mask add about 2.5 k µm²: 16 / 64 is 57 925 µm² (was 55 459), 32 / 128
82 991 µm² (was 80 910). With the repository's scaling (estimate) 11.9 and 17.1 mm² a chip.
