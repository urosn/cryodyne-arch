# Xcry ISA 0.4.5: changes

17 December 2026. `Xcry_Zkvrot` (rev E, K1-14rE-96) gets a second instruction, **`DMA.ROPE2`**, which reads the
keys once and writes both the rotated and the raw keys. It was the open idea at the end of
`CHANGES_v0.4.4.md` §3, done on Uroš's word of 17 Dec 2026. No new extension bit: rev E still reads
`xcry_isa` = 0x000F0004, rev D 0x00000004, and `DMA.ROPE2` traps ILLEGAL on rev D (P6).

## 1. Why

The decode step over a fixed-size field (Q-027, `examples/field_decode.py`) needs the keys of every chunk twice:
rotated, for attention (Q Kᵀ), and raw, for the similarity of the new token that picks the entry it merges
into. In 0.4.4 (variant V2R) the DMA therefore made two passes: `DMA.2D` LPDDR5X → SRAM of the raw keys, then
`DMA.ROPE` SRAM → SRAM of the first R columns into a second buffer. The second pass is what kept V2R behind
the V2Z upper bound.

## 2. `DMA.ROPE2 td_dst(rs2), td_src(rs1)`

custom-0, funct3 1, format A, op 5; asynchronous, unit DMA, extension `Xcry_Zkvrot`. Free codes in
custom-0..3 go from 384 to 383.

- Operands as `DMA.ROPE`: `td_src` = `td[rs1]`, positions `td[rs1+1]` (U32, one per row), cos / sin table
  `td[rs1+2]` (BF16 or FP32, R = its cols).
- `td_dst` = `td[rs2]` gets the rotated rows, **only its first `td_dst.cols` columns**:
  R ≤ `td_dst.cols` ≤ `td_src.cols`, same rows as the source. In the field step `td_dst.cols` = R = 128, so the
  rotated buffer holds just the rotated part, as in V2 and V2R.
- `td_raw` = `td[rs2+1]` gets the source converted to `td_raw.dt` and not rotated; same shape as the source.

With x the source row, p = pos[r] and the same FP32 arithmetic as `DMA.ROPE`, equations (1) and (2) of
`CHANGES_v0.4.4.md`:

$$\text{dst}_{r,\,0:C} = \operatorname{cvt}\!\big(\operatorname{rope}_R(x_r, p)_{0:C}\big), \qquad \text{raw}_r = \operatorname{cvt}(x_r), \qquad C = \texttt{td\_dst.cols} \tag{1}$$

Traps:

| Case | Trap |
| --- | --- |
| rev without `Xcry_Zkvrot` | ILLEGAL (at issue, precise PC) |
| `td_raw` not the source shape, `td_dst` rows ≠ source rows or cols > source cols, layout bit0 set on any of the three | ILLEGAL |
| positions not U32, table not BF16 / FP32 | ILLEGAL |
| R odd, R > `td_dst.cols`, or position count ≠ source rows | SHAPE |
| a position ≥ table rows | RANGE, neither destination is written |
| `td_src` = td6 / td7, or `td_dst` = td7 | simulator error (no room for the descriptors after them) |

Time (estimate). The source is read once; both destinations go through the tile's DMA write port, whose width
is the new timing parameter `kvrot_write_bytes_per_cycle` (default 64 = `sram_bytes_per_cycle`):

$$t = t_{\text{setup}} + \max\!\left(\left\lceil \frac{B_{\text{src}}}{bw} \right\rceil,\; \left\lceil \frac{n\,h}{L} \right\rceil,\; \left\lceil \frac{B_{\text{dst}} + B_{\text{raw}}}{W} \right\rceil\right) + \text{hops} \tag{2}$$

with L = `kvrot_pairs_per_cycle` (16) and W = `kvrot_write_bytes_per_cycle` (64). For one chunk of the field
step with D = 128 in FP8 (64 rows): reading 8 KB from LPDDR5X takes 164 cycles, the lanes 256 (16 lanes) or
128 (32 lanes), and writing 16 KB through a 64 B port 256 cycles. So at D = 128 the instruction is limited by
the lanes **and** by the write port; only both together (32 lanes, 128 B port) bring it down to the read.

## 3. Measurement in the field decode step

New variant **V2D** in `examples/field_decode.py`: as V2R, but each chunk of keys arrives with one
`DMA.ROPE2` (LPDDR5X → KR and KRAW). It passes the same reference check as V2 and V2R (output within 1 %,
merge bit-exact). Cycles relative to V1 (no RoPE of the keys), measured in xcrysim:

**One agent on one tile, 16 chunks (1 024 entries), FP8:**

| Head | V2 (VPU) | V2Z (0.4.2 bound) | V2R, 16 lanes | V2R, 32 lanes | V2D, 16 lanes | V2D, 32 lanes, 128 B port |
| --- | --- | --- | --- | --- | --- | --- |
| D = 128, full RoPE | 3.03× | 1.36× | 1.71× | 1.41× | 1.33× | 1.24× |
| D = 512, p-RoPE 0.25 (Gemma 4 E2B) | 1.26× | 1.11× | 1.20× | 1.12× | 1.01× | 1.01× |

**Whole chip, 24 tiles with one agent each, mesh NoC and LPDDR5X model, 8 chunks:**

| Head | V2R, 16 lanes | V2R, 32 lanes | V2D, 16 lanes | V2D, 32 lanes | V2D, 32 lanes, 128 B port |
| --- | --- | --- | --- | --- | --- |
| D = 128 | 1.36× | 1.27× | 1.29× | 1.29× | 1.22× |
| D = 512 | 1.07× | | 1.03× | | |

> **Note (task 85, later):** these numbers use equation (2) of the timing model, which misses the cost of reading
> each row from the SRAM. With equation (3) (§8, `rtl/results/rope_model.md`, now the default) V2D is 1.47× / 1.07×
> on one tile and 1.31× / 1.06× on the chip, V2R 1.75× / 1.21× and 1.38× / 1.06×, and 32 lanes or a 128 B port gain
> nothing. The bullets below describe equation (2).

What this says, in order of certainty:

- **Measured (simulator):** with today's estimates (16 lanes, 64 B port) `DMA.ROPE2` is faster than `DMA.ROPE`
  in every case: one agent 1.71× → 1.33× at D = 128 and 1.20× → 1.01× for Gemma 4 E2B; whole chip
  1.36× → 1.29× and 1.07× → 1.03×. For Gemma 4 E2B the RoPE of the keys becomes almost free; the remaining
  ~1 % comes from the extra `MX0.LDW` of the raw rotated blocks for the similarity, as in V2.
- **Measured, and a caveat:** on the whole chip at D = 128 with 32 lanes, `DMA.ROPE` (1.27×) is slightly ahead
  of `DMA.ROPE2` with a 64 B port (1.29×). The two destinations double the bytes written, so the write port
  becomes the limit; `DMA.ROPE2` only pays off fully when the port is 128 B wide.
- **Estimate, not measured:** the 64 and 128 B/cycle ports are model parameters (see §6 for the bank check). Whether the tile SRAM can take
  two 64 B writes per cycle (it has 32 banks of 64 B, so two writes to different banks are possible in
  principle) and what a second write path costs in area are open; no RTL or synthesis was done for it.

## 4. Not done

- RTL: neither `DMA.ROPE` nor `DMA.ROPE2` is in `xcry_dma.v` (the RTL prototype is rev D); no cosim. Done later
  with the rest of rev E, §7.
- The width of the DMA write port (64 or 128 B per cycle) and the number of lanes (16 or 32) are open; together
  they decide whether the full-RoPE case (D = 128) reaches 1.24× or stays at 1.33×. Item 85 in `TASKS.md`.
- Compiler (`xcc`) does not emit `DMA.ROPE` / `DMA.ROPE2`.

## 5. Tests

`tests/test_v045.py` (18 tests): encoding and version; both destinations against numpy for full RoPE, p-RoPE,
a `td_dst` wider than R, from SRAM and with a converting raw destination; traps (RANGE writes nothing to either
destination, SHAPE, four ILLEGAL shapes, descriptor room); timing (write port limit, equal to `DMA.2D` with
enough lanes and port, no extra cycles for p-RoPE); V2D passes the field check and beats V2R for D = 128 and 512.
`test_v040.py`, `test_v043.py` and `test_v044.py` take the new version, the new instruction and 383 free codes.

## 6. Addendum (task 85): the two write streams on the SRAM banks

The tile SRAM (`rtl/xcry_sram.v`) has 32 banks of 64 B lines, bank = line address mod 32, and each bank takes one
line per cycle. A 128 B write port therefore writes two lines per cycle only when they fall in different banks.
New timing parameter `kvrot_write_banks: true` (`machine.py`, `_rope2_write_cycles`): the rotated stream
(`td_dst`) and the raw stream (`td_raw`) each write their lines in order; the port takes
`kvrot_write_bytes_per_cycle / 64` lines a cycle, the two streams take turns for the first line, and a stream
whose next line hits a bank already written in that cycle waits. The cycles counted this way replace
\(\lceil \text{bytes} / \text{port} \rceil\) in the write term of §3, and the tile statistic
`rope2_write_conflict` counts the cycles in which a clash cost a line.

**Measured (xcrysim, field decode, one agent, 16 chunks):** with the field layout (KR and KRAW contiguous, both
starting on bank 0) there are no clashes for D = 128 or 512, 16 or 32 lanes, 64, 128 or 256 B ports: the streams
slip one line apart after the first cycle and then never meet. Every number in §3 stays as it was (V2D 1.33× at
16 lanes, 1.24× at 32 lanes and a 128 B port for D = 128; 1.011× for D = 512).

**Measured (tests):** a deliberately bad layout, every row of both destinations on bank 0 (row stride 2048 B),
loses the second line of a 128 B port completely (512 lines take 512 cycles instead of 256). A 64 B port never
clashes. The model assumes the two streams may drift a line or more apart, i.e. a small buffer per stream; a write
unit that pairs line k of one stream with line k of the other in the same cycle would clash on every cycle of the
field layout. The RTL of the write path is what settles this (task 85).

Tests: three new cases in `tests/test_v045.py` (21 in all).

## 7. Addendum (task 85): RTL of rev E, cosim and area

### 7.1 What was built

The RTL prototype now builds both revisions from one source: parameter `REV` (0 = rev D, 1 = rev E) goes from
`xcry_chip.v` through `xcry_tile.v` to the core, the DMA and (through the core) every unit. Rev D keeps
`xcry_isa` = 0x00000004 and traps ILLEGAL on every rev E instruction; rev E reads 0x000F0004.

| Part | What was added |
| --- | --- |
| core (`xcry_core.v`) | decode of VHIST, VCMPRS, STU.DSCALE, STU.GDN.V, DMA.ROPE, DMA.ROPE2 by `REV`; SHAPE trap when the descriptors after `td_src` / `td_dst` do not fit (td6 / td7); unit-2 orders carry `td[rs1+1]` and `td[rs1+2]` (positions, cos / sin table) |
| VPU (`xcry_vpu.v`) | VHIST (8 lanes a cycle into 64 bins, NaN dropped, clipped to 0..63), VCMPRS (indices of the set lanes of v0 written as U32 rows, RANGE when they do not fit); VCMPEQ / VCMPLT now follow IEEE for NaN (NaN = NaN is false), as xcrysim does |
| STU (`xcry_stu.v`) | STU.DSCALE (state columns times a vector), STU.GDN.V (vector gates g, b; FP32, FP16 or BF16 gate rows) |
| DMA (`xcry_dma.v`, new `xcry_rope.v`) | GATHER / SCATTER with a row-index table (layout bit1: offset = index × stride; rev D traps ILLEGAL); DMA.ROPE and DMA.ROPE2 through a rotation engine with `LANES` pairs per cycle and a `WB`-byte write path; the RANGE / SHAPE / ILLEGAL checks run before anything is written |

The rotation engine (`xcry_rope.v`) reads the source row, the position and the cos / sin row into line buffers,
widens them to FP32 (`xcry_ldcvt`), forms the four products and two sums with round-to-nearest FP32 helpers
(`xcry_fmul_rn`, `xcry_fadd_rn`, the same ones the drain epilogue uses), converts back (`xcry_cvt`) and writes
the lo half and the hi half of the rotated row in chunks of at most `WB` bytes. That is equation (1) of
`CHANGES_v0.4.4.md` with the same rounding, so the RTL should match xcrysim bit for bit, except that the helpers
flush subnormal inputs and products to zero.

Limits of the prototype for reading the numbers below:

- **Passes and overlap (updated by the cycle check, `rtl/results/rope_cycles.md`).** PR 49 worked in passes and
  row by row: a copy of the rows (pass A, and A2 for the raw columns of DMA.ROPE2 beyond R), then the engine
  rotated row after row with no overlap. The cycle check changed that: the engine runs in three overlapping
  stages (read row r + 1, rotate row r, write row r − 1), DMA.ROPE with a local source of the destination's shape
  skips the copy, and DMA.ROPE2 from LPDDR5X runs in groups of 16 rows, copying group g + 1 while rotating group
  g. On one tile DMA.ROPE now takes 280 / 292 cycles against 264 in equation (2), DMA.ROPE2 382 (D = 128) and 532
  (D = 512) against 264 / 664.
- **`WB` is only the width of the engine's output chunk.** Each chunk becomes a data flit to the tile's own
  network interface, which writes it through the existing 64 B SRAM port. A 128 B write path into the SRAM
  (two lines into two banks per cycle, §6) is not built, so its area is not in the table below.

### 7.2 Area (Yosys + ASAP7, `rtl/synth_rope.py`, `rtl/results/area_rope.csv`)

Yosys runs out of memory on a whole FP32 lane on the 16 GB machine, so the engine is measured in two parts. A
**lane** is the sum of its units: 4 × `xcry_fmul_rn` (273.4 µm²) + 2 × `xcry_fadd_rn` (120.6) + 2 × `xcry_cvt`
(41.7), synthesised one by one in task 43 (`pdf/results_v037.json`), plus 4 × `xcry_ldcvt` (26.0, synthesised
here) = **1 522 µm²**. The **rest** is `xcry_rope` with those modules as black boxes: line buffers (20 lines of
64 B in flip-flops), alignment shifters, output buffer, state machine.

| Lanes | WB | Lanes µm² | Rest µm² | Unit µm² (ASAP7, measured) | Tile mm², 22 nm | Chip mm², 22 nm (24 tiles) | Tile mm², 14 nm | Chip mm², 14 nm (48 tiles) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 | 64 | 24 356 | 33 569 | 57 925 | 0.497 | 11.9 | 0.248 | 11.9 |
| 16 | 128 | 24 356 | 33 509 | 57 865 | 0.496 | 11.9 | 0.248 | 11.9 |
| 32 | 64 | 48 712 | 34 136 | 82 848 | 0.710 | 17.0 | 0.355 | 17.0 |
| 32 | 128 | 48 712 | 34 279 | 82 991 | 0.711 | 17.1 | 0.356 | 17.1 |

(After the cycle check: the second output buffer and the request mask of the overlapped engine add about 2.5 k µm²
to the rest; PR 49 had 31.1 k / 55.5 k µm² at 16 / 64 and 80.9 k at 32 / 128.)

Only the ASAP7 µm² are measured. The mm² use the repository's scaling, which is an assumption and not foundry
data: µm² × density factor / utilisation 0.70, with the factor 6.0 for 22 nm (`step2/revd_22nm.py`) and 3.0 for
14 nm (`step2/tco_3y.py` PHYS14); 48 tiles for E-96 is assumed (the same T1 tile profile as D-48). Against the
~463 mm² that the 14 nm model gives for the D-96 die (`step2/results/node14_levers.csv`, C5) that is about 2.6 %
(16 lanes) and 3.7 % (32 lanes).

This is about ten times the earlier estimate (~1 mm² for 16 lanes, ~2 mm² for 32, `results/area_kvrot.csv`
option A'). The difference has two causes, both visible in the table:

1. **The lanes are FP32 with round-to-nearest**, because the ISA defines the products and sums in FP32
   (equation (1) of 0.4.4). The earlier estimate used BF16 lanes with truncating helpers (`xcry_kvrot.v`,
   NARROW = 1, 301 µm² a lane), about five times smaller.
2. **The rest is more than half of the unit** (34 k of 58 k µm² at 16 lanes): the engine keeps whole rows
   (up to 256 B per stream, four streams) in flip-flops. The earlier estimate counted lanes only.

The write width WB changes almost nothing inside the engine (the output buffer is sized by the row, not by WB).

### 7.3 What could make it smaller (estimate, not synthesised)

- **Narrow lanes for BF16 and E4M3 keys.** Keys of the target models arrive in BF16 or FP8; a lane with BF16
  products is about 301 µm² instead of 1 522 (`area_kvrot.csv`, truncating helpers). That changes the rounding
  of the products, so xcrysim and the ISA text would have to allow it (for example: products of 8-bit mantissas,
  sums in FP32), and FP32 keys would need two passes or the FP32 lanes kept for them.
- **Buffers per step instead of per row.** The engine needs `LANES` elements of each stream per cycle, not whole
  rows; reading the SRAM line by line into a few lines of buffer would remove most of the 31 k µm² of the rest.
- Both together are, by a rough sum, about 16 × 301 + 31 103 / 4 ≈ 12.6 k µm² for 16 lanes, i.e. ~2.6 mm² on the
  48 tiles at 14 nm. This number is a guess on top of the scaling assumption.

### 7.4 Recommendation on lanes and the write port (task 85)

**Decided (D-019, Uroš, 17 Dec 2026):** 16 lanes and the 64 B write port, the defaults in RTL (`xcry_rope.v`,
`xcry_dma.v`) and xcrysim (`kvrot_pairs_per_cycle`, `kvrot_write_bytes_per_cycle`). The recommendation it follows:

16 lanes and the 64 B write port, with `LANES` and `WB` kept as parameters:

- 32 lanes add 24.9 k µm² a tile (+43 % on the engine, about +5.1 mm² a chip at 14 nm, estimate) and help only
  the full-RoPE case D = 128 (1.33× → 1.24× of V1 in the field step, §3), and only together with a 128 B write
  path into the SRAM, which is not built. At D = 512 (Gemma 4 E2B) both give 1.01×.
- A 128 B output chunk costs nothing inside the engine, and the bank model (§6) shows no clashes with one line of
  buffer per stream; but without 32 lanes it gains nothing, and its real cost is in the SRAM / network-interface
  write path, which is not measured.
- Revisit if the models the chip is sold for turn out to use full RoPE on D = 128 heads in most layers.
- **The RTL cycle check supports this** (`rtl/results/rope_cycles.md`): the engine reads x, the position and the
  cos / sin row of each row from the SRAM in about three cycles a row, ~195 cycles for 64 rows. With 16 lanes that
  hides behind the 256 cycles of the lanes; with 32 lanes it becomes the limit, and the engine takes 262–281
  cycles against 264–289 with 16. Equation (2) has no such term, so its 32-lane numbers are optimistic.

### 7.5 Cosim and checks

Results in `rtl/results/cosim_units_rev_e.md`: the rev E chip run (ROPE BF16, ROPE2 FP32 in two passes and
E4M3 with an unaligned destination, VCMPRS → GATHER by row index, SCATTER by row index, DSCALE) has 0 bytes of
difference from xcrysim in SRAM and LPDDR5X; all eight trap cases (six ILLEGAL on rev D, RANGE and SHAPE on rev E)
match. VHIST / VCMPRS match exactly after two fixes in the VPU (IEEE NaN in VCMPEQ / VCMPLT, NaN detection in
VHIST); STU.GDN.V differs only in the last bit of a few FP16 state elements, as the scalar STU.GDN does. The rev D
regressions (`vpu`, `stu`, `dma`, `chip`) give the same results as on main. Verilator lint has no errors; Yosys
maps the DMA (rotation engine as a black box) and the engine on its own (16 / 64 and 32 / 128, FP32 helpers as
black boxes) without latches (`rtl/results/lint_cdc_20m.md`).

Cycle check (done after PR 50, `rtl/results/rope_cycles.md`): every rotation case on one tile and on the whole
chip (24 tiles) has 0 bytes of difference from xcrysim. On the whole chip DMA.ROPE2 takes 8 % more than the plain
read of the same chunk at D = 512 (equation (2): 0 %) and 50 % more at D = 128 (equation (2): 28 %). When both
inputs of a pair are exactly zero the RTL writes +0 and xcrysim −0; random test data never meets it.

Not done: the 128 B SRAM write path; FPGA build with rev E; `xcc` still emits none of the rev E instructions.

## 8. Addendum (task 85): equation (3) of the timing model

The RTL engine of PR 51 reads the four streams of a row (x lo, x hi, cos, sin) through three SRAM read ports and
spends two more cycles on the latency and the hand-over, so a row costs c_r = ⌈ℓ/3⌉ + 2 cycles (ℓ lines of 64 B),
4 for FP8 keys with R = 128. Equation (2) had no such term. xcrysim now times `DMA.ROPE` / `DMA.ROPE2` with
equation (3) (`kvrot_model: eq3`, new default; `eq2` and `passes` stay as options):

- a row costs max(c_r, ⌈h/L⌉, w_r); `DMA.ROPE` takes setup + positions + n rows + 10 cycles of fill;
- `DMA.ROPE2` rotates in groups of 16 rows as they arrive, with a bubble of 7 cycles between groups.

Measured against the RTL on 21 cases (`rtl/results/rope_model.md`, all 0 bytes of difference): `DMA.ROPE` from
SRAM within ±1 % (equation (2): 4–52 % short); the cycles `DMA.ROPE2` adds over a plain read are 168 / 78 in the
model against 274 / 232 in the RTL at D = 128 / 512 on one tile (equation (2): 92 / 0); on the chip 142 / 81 against
170 / 104. The remaining gap comes from the LPDDR5X model of the test bench (44 cycles of latency) and from pass A
keeping one group of 16 rows in flight; the engine itself starts after the first group and takes the cycles of
equation (3) (`rtl/results/rope_start.md`, which corrects an earlier note that blamed a late start).

What changes in this file (estimate, xcrysim): the field-step numbers of §3 become, for V2D, 1.47× (D = 128) and
1.07× (D = 512) on one tile and 1.31× / 1.06× on the chip; for V2R 1.75× / 1.21× and 1.38× / 1.06×. The RoPE of the
keys for Gemma 4 E2B is no longer almost free (1.01× → 1.07×), and 32 lanes with a 128 B port no longer give 1.24×:
the engine reads at about 4 cycles a row with either number of lanes. This supports D-019 (16 lanes, 64 B port).
`DMA.ROPE2` still beats `DMA.ROPE` everywhere, on the chip at D = 512 only barely.

Tests: `tests/test_rope_model.py` (8 tests: default model, the RTL cycles of FP8 `DMA.ROPE` within 3 % + 6, 32 lanes
equal to 16, BF16 cost, model names); `test_v044.py` and `test_v045.py` check the terms of equation (2) with
`kvrot_model: eq2`, and the field test at D = 512 now allows V2D up to 1.10× of V1.


## 9. Addendum (task 85): several groups of `DMA.ROPE2` in flight

Pass A of `DMA.ROPE2` now runs up to two groups of 16 rows ahead of the engine, and the engine takes every complete
group in one handover (`rtl/results/rope_groups.md`). A group is known to be in from the writes the network
interface makes into the tile SRAM (new `sink_w` output of `xcry_nif.v`, counted per group in `xcry_dma.v`), so the
acknowledgements stay as they were. The ISA, the lanes and the write port (D-019) do not change.

Measured, one tile, FP8, R = 128, 16 lanes / 64 B, n = 64: 382 → 356 cycles at D = 128 (−7 %), 532 → 484 at D = 512
(−9 %); n = 128 at D = 128: 696 → 638. Whole chip, slowest tile: 512 → 504 at D = 128 and 1 392 → 1 374 at D = 512
(−1 to −2 %), because there the eight shared controllers limit the read. A first group of 4 rows and a window of 4
groups were tried: better on one tile, worse on the chip (up to 1 430 at D = 512), so they were not kept.

xcrysim: `DMA.ROPE2` of equation (3) now simulates the groups (window `kvrot_groups_in_flight: 2`, first group
`kvrot_first_group_rows: 16`); field step V2D 1.45× / 1.07× on one tile and 1.30× / 1.06× on the chip
(estimate; before 1.47 / 1.07 and 1.31 / 1.06).
