# Xcry ISA 0.3.6: changes

11 December 2026. Tasks 34 and 35 of isa/TASKS.md, and the RTL parts 20a, 20c and 20d as prototypes that
co-simulate against xcrysim. Decision D-013 (FP4 scale blocks along K). New tasks 38–44. All tests pass (`python3 -m pytest isa/tests`).

## 1. GQA row padding (task 34)

`xcc/attn_gqa.py` pads the K/V, Q and O rows by `PAD = {"KV": 64, "Q": 64, "O": 64}` bytes, so rows of one
block no longer start in the same bank. The skews were retuned for the padded rows (`BANK_SKEW = {"V2": 256,
"P00": 64, "STINIT": 128}`). 512 tokens, 2,048 context, 2 tiles:

| Layout | Cycles | Conflict cycles |
|---|---|---|
| no skew | 1,457,237 | 158,136 |
| 0.3.5 skew | 1,456,390 | 133,780 |
| 0.3.6 pad + skew | **1,438,506** | **101,160** |

−36 % conflict cycles against no skew, −1.3 % cycles, error 1.66e-3. About 7 % of cycles are still conflicts,
spread over many unit pairs (RSCALE / MM, DMA / MM, LDW / MM). Data in `isa/pdf/gqa_pad_v036.json`.
These numbers come from the xcrysim bank model, which section 5 shows is only an estimate (task 40).

## 2. Recurrent prefill factor, measured (task 35)

The factor is now measured as throughput on the agent prefill shape: a streamed GDN head, 8 heads on 4 tiles,
`run_layer(T, heads=8, tiles=4)` after `tune_head(T)`. Factor = cycles per token x 0.125 per head.

| Prefill tokens T | 256 | 512 | 1,024 | 2,048 |
|---|---|---|---|---|
| Factor | 13.7 | **11.9** | 11.0 | layout overflows SRAM (task 42) |

`step2/swarm_sim.py` takes `k1_rec_pf_fit = (10.16, 906)`: factor = 10.16 + 906 / T per prefill of T tokens.
`revc_sensitivity.BASE` uses it.

**Correction of 0.3.5.** 0.3.5 used 8.75 = 10.3 x 83,062 / 97,738, the gain of split heads with a shared
inverse on one layer. That is a latency ratio. A half head on two tiles costs 63k tile-cycles against 43k for a
whole head on one tile, so when agents fill the chip, splitting costs throughput. The 10.3 of 0.3.3 was for a
head in SRAM; streamed from LPDDR5X it is 11.9 at 512 tokens.

Agents (8k / 64k / tools), `step2/revd_22nm.py` rerun: the table is unchanged except D-64 Duo 6400 at 64k
(120 → 112). With the vector rate of the ISA STU (as in task 22) the D-48 Duo goes from 208 to 200 at 8k:

| | D-48 Duo | D-64 Duo |
|---|---|---|
| 0.3.5, factor 8.75 | 208 / 88 / 384 | 272 / 128 / 544 |
| 0.3.6, measured factor | 200 / 88 / 384 | 272 / 128 / 544 |
| 0.3.6, FP8 only (no FP4 x2) | 152 / 72 / 320 | 216 / 104 / 448 |

The agent search in `swarm_sim.max_ok` now stops at the first failure of each criterion (task 44). Before, a
p95 dip past the memory limit could pass: D-64 Quad 64k gave 704 instead of 280 in a first rerun.

## 3. RTL 20c: PE with FP8 and MXFP4 x2

`rtl/xcry_pe.v` gets `FP4X2`. The D-010 cell is `BF16 = 0`: 16-bit operands run as FP8 hi/lo passes, which
the array sees as plain FP8. In FP4 mode a cell holds the weights of rows 2r and 2r+1 and the activation lane
carries the two matching E2M1 codes, so a 64 x 64 array does K = 128 in the same M + 127 cycles. The block
scales (E8M0) become exponents below the row or column maximum at the array edge (flush past 15 binades); the
row tags carry the maxima to int → FP32. The products of 128 codes fit the 46-bit partial sum.

`rtl/cosim.py check_fp4()` runs MX.LDW (128 x 64 MXFP4) + SWAP + MMZ + ST on the RTL and on xcrysim:
**bit-exact**, also with scales spread over 2^±6, same latency as FP8 (D-013 cell, see below).

Area (Yosys + ASAP7, `rtl/synth_area.py`, `rtl/results/area_asap7.csv`):

| PE | µm² ASAP7 |
|---|---|
| FP8 (D-010 cell) | 75.1 |
| FP8 + MXFP4 x2, scale blocks along N (0.3.5 memory layout) | **140.0** |
| FP8 + MXFP4 x2, scale blocks along K (proposal, `FP4X2 = 2`) | **96.8** |
| area model (D-011) | 96.6 |

With the 0.3.5 layout the two weights of a cell have two scales, so the cell needs two shifters: +45 %, about
+73 mm² per D-48 die at 22 nm. With scale blocks along K (OCP MX, weights stored N x K) the cell matches the
model. NVFP4 (E4M3 scales) is not in the cell: task 39.

**Decision D-013 (task 38):** FP4 weight scale blocks run along K. FP4 weights for `MX.LDW` are stored N x K
(descriptor layout T, as PyTorch stores `Linear.weight`); `MX.LDW` refuses FP4 weights in row layout
(`mx_fp4_kblocks: true`). xcrysim reads and writes FP4 in layout T. `check_fp4()` runs the D-013 cell
(`FP4X2 = 2`) against xcrysim: bit-exact. `FP4X2 = 1` stays as the variant that was not chosen
(`check_fp4n()`, against the exact product).

## 4. RTL 20a: drain epilogue

`rtl/xcry_drain.v`, one accumulator row of 64 FP32 per call, in the order of xcrysim MX.ST: scale, bias,
colscale, causal mask, rowop (online softmax, NORM, row scale), act (SiLU, GELU, ReLU), resid, conversion to
FP32 / BF16 / FP8 E4M3 (saturating at 448). FP32 multiply and add round to nearest even.

`rtl/cosim.py check_drain()` against xcrysim (MX0.CFG + MX0.ST): scale, bias, colscale, masks, row scale,
ReLU, resid and the FP8 / BF16 conversion, subnormals and saturation included, are **bit-exact**. exp (64-entry
2^x table, linear interpolation) and 1/x (table seed, two Newton steps) are approximations: NORM, SiLU and GELU
within 5e-7 of the row maximum, online softmax within 6e-6 (statistics 1.5e-5). The row is combinational with
one register; pipeline and area are task 43.

## 5. RTL 20d: tile SRAM with 32 banks

`rtl/xcry_sram.v`: 32 banks of 64-byte lines (bank = line mod 32), 4 ports, one line per port per cycle,
round-robin grant per bank, a refused port holds its request, reads return one cycle after the grant, hpm7
counts stalled port-cycles. `cosim.ref_sram()` is a cycle model of the same arbitration; the RTL matches it
exactly (completion cycles, hpm7, read data).

Against the xcrysim bank model (`cosim.xcrysim_estimate`, the overlap rule of `machine._bank_stall`), delay of
the last port in cycles:

| Streams, 64 lines each | RTL | xcrysim |
|---|---|---|
| two, stride 2,048 (one bank) | 64 | 64 |
| two, stride 2,112, same bank sequence in lockstep | 1 | 64 |
| row stream + DMA burst | 4 | 2 |
| four ports, strides 256 / 320 / 576 / 64 | 15 | 6 |

The xcrysim model is off in both directions: it does not let a stalled stream shift out of lockstep, and it
does not propagate stalls between more than two orders. Tasks 27, 30 and 34 tuned against it (task 40).

## 6. Files

- `isa/xcc/attn_gqa.py`: PAD, padded strides, new BANK_SKEW.
- `step2/swarm_sim.py`: `k1_rec_pf_fit`, `_rec_pf()`, `max_ok` stops at the first failure.
- `step2/revc_sensitivity.py`: BASE with the measured factor. `step2/results/revd_22nm.csv` rerun.
- `isa/rtl/xcry_pe.v`, `xcry_mx.v`, `tb_mx.v`: FP4X2. New: `xcry_drain.v`, `tb_drain.v`, `xcry_sram.v`, `tb_sram.v`.
- `isa/rtl/cosim.py`: FP4, drain and SRAM co-simulation. `isa/rtl/synth_area.py`: two FP4 PE variants.
- `isa/xcrysim/machine.py`: FP4 in layout T, MX.LDW rule of D-013. `isa/tests/test_v035.py`, `test_xcry.py`: FP4 weights N x K.
- `isa/tests/test_v036.py`: 15 tests. `DECISIONS.md`: D-013.
- `isa/xcry.yaml`: version 0.3.6.
