# Xcry ISA 0.3.8: changes

11 December 2026. Tasks 46, 47 and 48 of isa/TASKS.md, decision D-016. New tasks 65 and 66 (66 decided). All
tests pass (`python3 -m pytest isa/tests`).

## 1. Epilogue timing in xcrysim (task 48, D-016)

`MX.ST` rows that need exp or 1/x (rowop 1/2: online softmax, NORM; act 1/2: SiLU, GELU) take
`epi_shared_cycles` cycles each in the drain instead of 1, because those units are shared by several lanes
(D-015). Cycles of the kernels, 512 tokens:

| Kernel | 1 cycle | 2 cycles (32 lanes) | 4 cycles (16 lanes) |
|---|---|---|---|
| attention prefill | 43,251 | 45,619 (+5 %) | 50,579 (+17 %) |
| GQA, 2,048 context, 2 tiles | 2,878,903 | 3,028,474 (+5 %) | 3,334,754 (+16 %) |
| GDN prefill | 46,274 | 46,274 | 46,274 |
| GEMM + SiLU utilisation, 128×256×512 | 0.502 | 0.472 | 0.422 |
| GEMM + SiLU utilisation, 256×2,048×512 | 0.933 | 0.920 | 0.894 |

Agents (8k / 64k / tools 512), with the attention efficiency of the agent model scaled by the measured slowdown:

| `k1_attn_eff` | D-48 Duo | D-64 Duo |
|---|---|---|
| 0.80 (1 cycle) | 200 / 88 / 384 | 272 / 128 / 544 |
| 0.76 (2 cycles) | 200 / 88 / 384 | 264 / 120 / 544 |
| 0.69 (4 cycles) | 192 / 80 / 384 | 256 / 112 / 544 |

Decision D-016 (Uroš): 32 shared exp / 1/x lanes per array, 2 cycles per slow row (`epi_shared_cycles: 2`,
default in `xcry.yaml` and `xcrysim`). Area model `epi_um2_asap7_per_array` 97,300 → 162,500 µm² ASAP7 (about 40 →
67 mm² per D-48 die at 22 nm); `revc_sensitivity.BASE` `k1_attn_eff` 0.80 → 0.76.

## 2. NVFP4 → MXFP4 weights (task 46)

New `isa/xcc/fp4.py`: `pack_weight(W_nk, dt)` packs N × K weights (layout T, D-013) with scale blocks along K;
`nv4_to_mx4(e, s, N, K)` turns NVFP4 bytes and E4M3 scales into MXFP4 (blocks of 32, E8M0) and reports the error;
`compare(W)` quantises one tensor every way. Relative Frobenius error on a Gaussian 1,024 × 1,024 tensor with
outlier channels:

| Path | Error |
|---|---|
| BF16 → NVFP4 | 9.9 % |
| BF16 → MXFP4 | 14.2 % |
| NVFP4 → MXFP4 | 15.8 % |

So a BF16 checkpoint is the better source. New task 65: task 32 must measure MXFP4 weights and activations on the
model; if the loss is too large, D-014 comes back (an NVFP4 cell costs +50–60 % PE area).

## 3. Bank model residual (task 47)

300 random stream sets against the RTL cycle model (`rtl/cosim.ref_sram`): 2,058 stall cycles against 2,053
(mean error +0.02 per case), p95 |error| 9 cycles, max 46, correlation 0.84. The model is unbiased and good enough
for tuning skews; kept as is. The tile RTL (20b) becomes the reference.

## 4. Variant table

`step2/revd_22nm.py` rerun (`step2/results/revd_22nm.csv`) with the D-016 epilogue and `k1_attn_eff` 0.76. Agents
8k / 64k / tools 512; die at 22 nm; card price in USD.

| Variant | Die mm², 0.3.7 → 0.3.8 | Card price | Agents 0.3.7 | Agents 0.3.8 | vs GPU 2029 (8k) |
|---|---|---|---|---|---|
| D-48 Duo | 425 → 451 | 8,529 → 8,551 | 200 / 88 / 384 | 200 / 88 / 384 | 0.62x |
| D-64 Duo | 538 → 573 | 8,626 → 8,659 | 272 / 128 / 544 | 264 / 120 / 544 | 0.82x |
| D-64 Duo 6400 | 538 → 573 | 8,626 → 8,659 | 200 / 112 / 416 | 200 / 112 / 416 | 0.62x |
| D-96 Duo | 764 → 818 | 8,858 → 8,922 | 272 / 208 / 672 | 272 / 200 / 672 | 0.85x |
| D-48 Quad | 425 → 451 | 16,409 → 16,454 | 416 / 208 / 832 | 416 / 200 / 800 | 1.30x |
| D-64 Quad | 538 → 573 | 16,604 → 16,671 | 544 / 280 / 1,088 | 544 / 272 / 1,088 | 1.70x |

Yield D-48 0.71 → 0.70, D-64 → 0.63. Card power is unchanged (the model has no epilogue power term).

## 5. Files

- `isa/xcrysim/machine.py`: `epi_shared_cycles` in `MX.ST`. `isa/xcry.yaml`: 0.3.8, `epi_shared_cycles: 2`.
- `isa/xcc/fp4.py` (new).
- `step2/revd_22nm.py`: epilogue area of D-016. `step2/revc_sensitivity.py`: `k1_attn_eff` 0.76.
  `step2/results/revd_22nm.csv` rerun.
- `isa/tests/test_v037.py`: NVFP4 → MXFP4 and slow-row tests. `test_v03.py`: GEMM utilisation threshold 0.4 (D-016).
- `DECISIONS.md`: D-016. `isa/TASKS.md`: 46–48 done, 65, 66.
