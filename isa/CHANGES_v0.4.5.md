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

- RTL: neither `DMA.ROPE` nor `DMA.ROPE2` is in `xcry_dma.v` (the RTL prototype is rev D); no cosim.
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
