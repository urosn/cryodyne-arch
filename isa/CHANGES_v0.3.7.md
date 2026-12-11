# Xcry ISA 0.3.7: changes

11 December 2026. Tasks 39–43 and 45 of isa/TASKS.md, decisions D-014 and D-015. New tasks 45–47. All tests pass
(`python3 -m pytest isa/tests`). Numbers in `isa/pdf/results_v037.json`.

## 1. Bank conflicts per cycle (tasks 40, 41)

`xcrysim` gets `bank_arb: cycle` (default; `overlap` keeps the 0.3.3–0.3.6 estimate). An order that streams
tile SRAM waits a cycle when one of its banks is taken by a running order, so it can shift out of lockstep. Round
robin as in `rtl/xcry_sram.v`: it waits at most as many cycles in a row as there are orders holding its banks,
then wins, and the cycle the overtaken order loses is charged to the new order.

Against the cycle model of the RTL (`rtl/cosim.ref_sram`), total stall cycles of 200 random stream sets:

| Model | Total stall cycles | Absolute error |
|---|---|---|
| RTL | 1,166 | — |
| 0.3.7 per cycle | 1,196 (+3 %) | 430 |
| 0.3.6 overlap | 948 (−19 %) | 822 |

Two streams in lockstep on the same bank sequence: 1 cycle (RTL 1, old model 64). One bank: +64 (both).
`xcry_hpm7` is now defined as the cycles a unit waits for a bank, summed over units (port-cycles).

Skews retuned with the new model (bytes before a buffer, 64 = one bank), 512 tokens:

| Kernel | Conflict cycles, old skews → new | Cycles |
|---|---|---|
| GDN head | 2,845 → 2,640 (−7 %) | 46,444 → 46,268 |
| half head, shared inverse | 4,945 → 3,261 (−34 %) | 32,405 → 31,892 (−1.6 %) |
| GQA (2,048 context, 2 tiles) | 147,190 → 145,020 | 2,880,611 → 2,878,903 |
| attention prefill (256) | 384 → 364 | 12,672 → 12,654 |

With the new model the GQA row padding of task 34 matters more than the skews: without padding and skews GQA has
505,148 conflict cycles and 2,964,214 cycles; with them 145,020 and 2,878,903 (−71 %, −2.9 %).

## 2. Long prefills of a streamed GDN head (task 42)

A head streamed from LPDDR5X keeps K, Q, V, g, beta and O in a ring of 8 chunks (`gdn_prefill.RING`) instead of
all T tokens, so SRAM no longer grows with T. T ≤ 512 is unchanged. T = 2,048 runs (it overflowed in 0.3.6;
0.3.6 TASKS called this a GQA problem by mistake, it was the GDN head layout).

Recurrent prefill factor (task 35 procedure, new bank model, new skews):

| T | 256 | 512 | 1,024 | 2,048 |
|---|---|---|---|---|
| 0.3.6 | 13.7 | 11.9 | 11.0 | — |
| 0.3.7 | 13.8 | 12.0 | 11.1 | 10.5 |

Fit 10.07 + 966 / T in `revc_sensitivity.BASE`. Variant table (`step2/revd_22nm.py`): only D-48 Duo at 8k
changes, 208 → 200 agents (0.62x the 2029 GPU); the rest is as in 0.3.6.

## 3. FP4: MXFP4 only at twice the rate (task 39, D-014)

NVFP4 scales are E4M3, so an NVFP4 cell also multiplies scale mantissas. Synthesis (`rtl/xcry_pe_nv4.v`,
`rtl/synth_extra.py`, ASAP7):

| PE | µm² |
|---|---|
| FP8 + MXFP4 x2, blocks along K (D-013) | 96.8 |
| FP8 + NVFP4 x2, 7 binades, PSUM 48 | 145.3 |
| FP8 + NVFP4 x2, 15 binades, PSUM 56 | 155.4 |

Decision D-014 (Uroš): 2x only when both operands are MXFP4. NVFP4 stays at the FP8 rate in xcrysim; the compiler
converts NVFP4 weights to MXFP4 (task 46) and the new `VQUANT.MX4` (custom-1, funct3 1, funct7 9) writes MXFP4
activations (blocks of 32, E8M0 scale). Task 32 now measures MXFP4 accuracy.

## 4. Drain epilogue area (task 43)

The FP32 units of `rtl/xcry_drain.v`, synthesised one by one (ASAP7): multiply 273 µm², add 121, exp 372,
convert 42; reciprocal estimated at 1,335 (4 multiply + 2 add). A lane with every unit is about 5,350 µm²; 3,072
lanes per D-48 die are ~141 mm² at 22 nm. The area model counts 41 mm² for all tile logic besides the arrays.
Task 45 proposes a basic lane plus shared exp / reciprocal (~58 mm²) and BF16-precision multipliers. The pipeline
goes to the RTL work (20b). The RTL files of the epilogue were not changed here.

## 5. Epilogue in the area model (D-015, task 45)

Decision D-015 (Uroš): a basic lane per column (scale, colscale, row scale with BF16-precision multipliers, bias
and resid with an FP32 adder, convert to FP8 / BF16) plus exp / reciprocal shared by 16 lanes per array, 4 cycles
per row only for softmax and activation rows. A BF16-precision multiplier synthesises to 18 µm² (FP32: 273).
Per array 97,300 µm² ASAP7: basic lanes 1.17 mm², shared lanes 3.13 mm², row trees 0.37 mm² for D-48, about
40 mm² at 22 nm. `step2/revd_22nm.py` adds it as `epi`: D-48 die 384 → 425 mm² (yield 0.74 → 0.71), D-64 484 →
538 mm². Agent counts do not change; D-48 Duo card price 8,497 → 8,529 USD, D-64 Duo 8,579 → 8,626. The 4-cycle
rows are not yet in xcrysim timing (task 48).

## 6. Files

- `isa/xcrysim/machine.py`: `bank_arb`, VQUANT.MX4, D-014 rule. `isa/xcry.yaml`: 0.3.7, `bank_arb`, hpm7, VQUANT.MX4.
- `isa/xcc/gdn_prefill.py`: RING, BANK_SKEW, BANK_SKEW_HALF. `attn_gqa.py`, `attn_prefill.py`: BANK_SKEW.
- `step2/revc_sensitivity.py`: factor fit. `step2/revd_22nm.py`: epilogue area. `step2/results/revd_22nm.csv` rerun.
- `isa/rtl/xcry_pe_nv4.v`, `isa/rtl/synth_extra.py` (new files only; the other RTL files are unchanged).
- `isa/tests/test_v037.py`; `test_v033.py` threshold of the GDN skew test (−21 % with the new model); `test_v035.py`,
  `test_v036.py` for D-014 and VQUANT.MX4. `DECISIONS.md`: D-014, D-015.
