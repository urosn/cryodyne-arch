# Xcry ISA 0.4.4: changes

17 December 2026. **Xcry_Zkvrot** (P-012, Q-027) joins chip revision E (K1-14rE-96) as its fourth extension,
on Uroš's decision of 17 Dec 2026. Rev D (K1-22rD-48 / -64) does not change: `xcry_isa` still reads
0x00000004 and the new code traps ILLEGAL on it (P6).

## 1. Extension, bit and revision (`xcry.yaml`)

| Extension | Bit in `xcry_isa[31:16]` | Instructions | Requires |
| --- | --- | --- | --- |
| `Xcry_Zkvrot` | 3 | `DMA.ROPE` | |

- Revision E now has `Xcry_Zsparse`, `Xcry_Zdgate`, `Xcry_Zdelta` and `Xcry_Zkvrot`; its `xcry_isa` reads
  **0x000F0004** (was 0x00070004 in 0.4.3).
- `Xcry_Zkvrot` is no longer in the comment with reserved names.
- Free codes in custom-0..3 went from 385 to 384 (`tests/test_v040.py`).

## 2. `DMA.ROPE td_dst(rs2), td_src(rs1)`

custom-0, funct3 1, format A, op 4; asynchronous, unit DMA. It copies `td_src` to `td_dst` like `DMA.2D` and
on the way rotates the first R columns of every row (RoPE, rotate-half layout within the rotated part).

- `td[rs1+1]`: U32 positions, one per source row (rows × cols of this descriptor = `td_src.rows`).
- `td[rs1+2]`: the cos / sin table in BF16 or FP32, row p = [cos₀ … cos_{h−1}, sin₀ … sin_{h−1}], so R = 2h =
  its `cols`. The table sits in the tile's existing SRAM (variant A' of Q-027, ~11 % of 2.5 MB for 1 072
  positions × 64 pairs in BF16); no new SRAM.
- Columns R … cols−1 are only converted (`cvt`), as in `DMA.2D`. This covers partial RoPE (p-RoPE 0.25 of a
  D = 512 head, Gemma 4 E2B global layers) and full RoPE (R = D).

For row r with position p = pos[r], c_j = cos[p][j], s_j = sin[p][j] and j < h:

$$y_{r,j} = \operatorname{fp32}(x_{r,j}\,c_j) - \operatorname{fp32}(x_{r,j+h}\,s_j) \tag{1}$$

$$y_{r,j+h} = \operatorname{fp32}(x_{r,j+h}\,c_j) + \operatorname{fp32}(x_{r,j}\,s_j) \tag{2}$$

Each product and each sum is rounded to FP32, then the row is converted to `td_dst.dt`. This is the same
arithmetic as RoPE on the VPU (`VMUL`, `VSUB`, `VFMA` in `examples/field_decode.py`, variant V2), so moving
RoPE from the VPU to the DMA does not change a single bit of the keys.

Traps:

| Case | Trap |
| --- | --- |
| rev without `Xcry_Zkvrot` | ILLEGAL (at issue, precise PC) |
| src and dst of different shape, or layout bit0 (T) set | ILLEGAL |
| positions not U32, table not BF16 / FP32 | ILLEGAL |
| R odd, R > cols, or position count ≠ `td_src.rows` | SHAPE |
| a position ≥ table rows | RANGE, nothing is written |
| `td_src` = td6 or td7 (no room for the two descriptors after it) | simulator error |

Time (estimate, `timing.kvrot_pairs_per_cycle` = 16, variant A' of Q-027): as `DMA.2D`, but never shorter than
the rotation lanes need:

$$t = t_{\text{setup}} + \max\!\left(\left\lceil \frac{B}{bw} \right\rceil,\; \left\lceil \frac{n\,h}{16} \right\rceil\right) + \text{hops} \tag{3}$$

where B is the number of bytes of the source, bw the bandwidth of the path (LPDDR5X 50, SRAM 64 B per cycle per
tile) and n the number of rows.

## 3. Measurement in the decode step over a fixed-size field (Q-027)

`examples/field_decode.py` has a new variant **V2R**: as V2Z, but with the real `DMA.ROPE` on rev E, so the
keys the array sees are actually rotated and are checked against the V2 reference (bit-exact keys, output
within 1 %). One agent, 1 024 field entries in FP8, cycles relative to V1 (no RoPE of the keys):

| Head | V2 (RoPE on VPU) | V2Z (copy, upper bound of 0.4.2) | V2R, 16 lanes | V2R, 32 lanes |
| --- | --- | --- | --- | --- |
| D = 128, full RoPE | 3.03× | 1.36× | 1.71× | 1.41× |
| D = 512, p-RoPE 0.25 | 1.26× | 1.11× | 1.20× | 1.12× |

> **Note (task 85, 0.4.5 §8):** the table uses equation (2) of the timing model. The RTL engine (PR 51) also spends
> about 4 cycles a row reading x, cos and sin from the SRAM, whatever the lanes; with that term (equation (3), now the
> xcrysim default) V2R is 1.75× at D = 128 and 1.21× at D = 512 for both 16 and 32 lanes, so the "within 4 % of V2Z"
> below no longer holds. See `rtl/results/rope_model.md`.

What this says, in order of certainty:

- **Measured in the simulator:** with the real instruction RoPE in the DMA is 1.8× faster than on the VPU for
  full RoPE and 5 % faster for Gemma 4 E2B. The VPU is then free for the recurrence (P-011).
- **Why V2R is slower than V2Z:** the step needs both the raw keys (for the similarity of the new token) and
  the rotated ones (for attention), so the DMA makes a second pass, SRAM → SRAM, over the first R columns. With
  16 lanes that pass is limited by the lanes (64 × 64 pairs / 16 = 256 cycles per chunk instead of 128 for the
  bytes). With 32 lanes it is limited by the SRAM port and V2R comes within 4 % of V2Z.
- **Estimate, not measured:** 32 lanes are about twice the area of 16 (A' ~1 mm² → ~2 mm² for the whole chip,
  22 nm figures from Q-027; 14 nm smaller). A form that writes raw and rotated keys in the same pass from
  LPDDR5X (two destinations) would remove the second pass altogether; it is not specified here (done in 0.4.5:
  `DMA.ROPE2`, `CHANGES_v0.4.5.md`).

## 4. Not done

- RTL: `xcry_kvrot.v` lane exists from Q-027 (synthesis only); it is not wired into `xcry_dma.v`, and the RTL
  prototype is rev D. No cosim for `DMA.ROPE`.
- Area at 14 nm and the number of lanes (16 or 32) are open; the timing model takes 16.
- Compiler (`xcc`) does not emit `DMA.ROPE` yet.

## 5. MoE router with `VCMPRS` (Xcry_Zsparse, rev E)

`examples/moe_router_zsparse.s` replaces the scalar loop of `moe_router.s` (one branch and two table writes per
token) with one vector pass: `VCMPLT` gives the mask of expert 1, `VCMPRS` writes its token list, `VSUB` from 1
gives the mask of expert 0 and a second `VCMPRS` its list. Because the list holds row indices (layout bit1), the
same list drives `DMA.GATHER` of the rows of X (stride 64) and `DMA.SCATTER` of the rows of Y (stride 128); the
second table of byte offsets is gone.

| Tokens | `moe_router.s` (rev D) | `moe_router_zsparse.s` (rev E) | Router instructions |
| --- | --- | --- | --- |
| 16 | 1 007 cycles | 763 cycles (−24 %) | 510 → 264 |
| 32 | 1 415 cycles | 875 cycles (−38 %) | 806 → 264 |

Whole chip (router and two experts), measured in xcrysim; the outputs are identical (error 0). The router's
instruction count no longer grows with the number of tokens up to 64. `VHIST` is not needed for top-1 over two
experts, because `VCMPRS` returns the count; it becomes useful with many experts (load per expert in one
instruction, for capacity limits) and for top-k by threshold.

`isa/results/examples.*` are regenerated. They were last written for 0.3.1 and no longer matched the simulator
(for example 9.1 matmul 3 856 → 4 374 cycles, after later changes to the timing model); no document quotes the
old numbers.
