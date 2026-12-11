# Xcry 0.3.3: tasks 13–19 (11 December 2026)

Six tasks from `TASKS.md` after draft 0.3.2. Every number is from the files named; cycle counts are from
xcrysim's estimated timing (now with SRAM bank conflicts), not from RTL or silicon. Tests: 71 (7 new in
`tests/test_v033.py`).

## 1. FP8 hi/lo path of decision D-010 (task 14)

- `MX.CFG` bit 18 `resid`: `MX.ST` stores the rounding remainder `Y − cvt(Y, td_dst.dt)`, the FP8 low part.
- `VQRES v[rd], v[rs1]` (custom-1, funct7 24): `v[rs1] − fp8(v[rs1])`, the low part of a BF16 or FP32 value on the VPU.
- Timing: a BF16/FP16 weight block loads twice (hi and lo, `mx_16bit_ldw_loads: 2`).
- `xcc/hilo.py`: a BF16 GEMM (256 × 64 × 64) on the FP8-only array. The VPU splits A with a power-of-two
  scale (5 VPU orders per row of 64). The array runs 3 passes. The epilogue stores C as an FP8 hi/lo pair
  with a calibrated output scale.

| 256 × 64 × 64, xcrysim | Error (rel. to max) |
|---|---|
| 3 passes, FP32 output | 7.2 × 10⁻⁴ |
| 3 passes, FP8 hi/lo output | 1.5 × 10⁻³ |
| same, stored as BF16 | 2.7 × 10⁻³ |
| 1 FP8 pass | 4.7 × 10⁻² |

MX0 busy for the 3 passes: 896 cycles (3 × 256 + 2 × 64).

## 2. Area: NoC routers and accumulator storage (tasks 13, 15)

`rtl/xcry_router.v`: 5-port XY router, input FIFOs, round-robin arbitration, registered outputs. It was
synthesised with Yosys on ASAP7 at 64, 128 and 256 bits and extrapolated linearly to 1,536 bits (D-009).
`rtl/area_budget.py` → `rtl/results/area_budget_v033.csv`:

| D-48 die, 22 nm | mm² |
|---|---|
| Model 0.3.2 (step2/revd_22nm.py) | 384.5 |
| NoC routers 24 × 1,536 bits (inside the model's 25 % tile overhead) | 3.3 (2-flit) – 5.2 (4-flit) |
| Accumulator storage, 6 MB, two-port register files (assumption 3.2–6.0 mm²/MB) | 19–36, central 25 |
| Accumulator ports, 48 × 64 columns (synthesis 0.3.2) | 5.3 |
| PE: FP8 cell of D-010 (75.2 µm²) instead of the model's 96.6 µm² | −36.1 |
| **Die, 0.3.3 budget** | **373 / 379 / 426** (low / central / high) |

The routers are small. Accumulator storage is the largest open item and needs a memory compiler (task 26).

## 3. Prefill batching across agents (task 16)

`xcc/prefill_batch.py` measures the Qwen3-Next 512-token prefill on one chip with B agents in one pass over
the weights. MoE GEMMs of 10 B rows per expert are simulated; the other parts scale with B.

| Agents per pass | 1 | 2 | 4 | 8 | 16 | 24 |
|---|---|---|---|---|---|---|
| ms per agent | 92.7 | 51.7 | 31.3 | 21.3 | 16.2 | 15.5 |
| MoE share | 88 % | 79 % | 65 % | 49 % | 33 % | 30 % |

The agent model (`step2/swarm_sim.py`, `fuse=True`) already merges prefills into one weight pass. Its
`iter_s` gives 48.5 ms for one agent and 14.5 ms per agent from 4 agents on. Two things explain the gap:

- At one agent, the model streams MXFP4 weights and xcrysim streams FP8 weights. That accounts for 2×.
- At 16 agents and more, the two agree within 10 %.

New option `pf_batch_tokens` caps the tokens of one fused pass. D-48 Duo (`pdf/agents_v033.json`):

| Agent model, D-48 Duo | 8k | 64k | tools |
|---|---|---|---|
| 0.3.1: recurrent prefill factor 8.3 | 144 | 72 | 320 |
| 0.3.3: factor 10.3 (D-010, measured) | **136** | 72 | 320 |
| + cap 8,192 tokens per pass | 144 | 72 | 272 |
| + cap 2,048 tokens per pass | 152 | 72 | 264 |

## 4. A GDN head on two tiles (task 17)

`gdn_prefill.gen_prefill(dv=64)` splits the value dimension: the state rows are independent. Each tile
keeps K Kᵀ and the inverse whole, and halves U, E, O and the state. `run_split`, `tune_split`, and
`gdn_layer.run_layer(split=True)` work as follows:

- Every tile runs one whole head.
- The remaining 8 heads are split into 16 halves on the last 16 tiles.

| | 512 tokens | 1,024 tokens |
|---|---|---|
| One head, one tile (streamed) | 50,720 | 92,267 |
| One head, two tiles | 37,417 (−26 %) | 72,063 (−22 %) |
| Layer, 32 heads on 24 tiles | 101,440 | 184,534 |
| Layer with split heads | 95,039 (**−6 %**) | 178,220 (−3 %) |

The −30 % estimate did not hold. Both tiles repeat K Kᵀ and the inverse, so MX1 (inverse and state) bounds
the half head. Next step: compute the inverse of alternate chunks on each tile and exchange it (task 23).
The layout now puts the constants first, so a whole head and a half head can share a tile.

## 5. GQA attention, K/V streamed, long context (task 18)

`xcc/attn_gqa.py` computes causal attention prefill for 16 query heads of 256 sharing 2 K/V heads:

- The context K/V stay in LPDDR5X and stream through a ring of 4 chunk slots, two chunks ahead.
- Both arrays use the same chunk for two query heads, so one K/V load serves two heads.
- Work items (query block, head pair) are balanced over 12 tiles per K/V head.
- SRAM per tile: 676 KB at every context length (0.3.2 needed the whole K/V in SRAM, under 1,000 tokens).

| 512 new tokens, 24 tiles | Context 0 | 8,192 | 32,768 |
|---|---|---|---|
| Cycles | 37,875 | 984,002 | 3,822,530 |
| ms | 0.04 | 1.09 | 4.25 |
| LPDDR5X read | 834 B/cycle (69 %) | 578 (48 %) | 570 (47 %) |
| Error | 0.11 % | 0.19 % | not checked (skipped for run time) |

Single-head 0.3.2 kernel, K/V in SRAM, context 0: 43,215 cycles. The streamed GQA kernel is faster and
includes its loads.

At 32k the arrays run at ~55 % of the BF16 (3-pass) peak. The kernel is compute-bound, not
bandwidth-bound.

Why pairs: one head's output (64 × 256 FP32) uses four of the eight accumulator tiles. All 8 heads of a
group cannot stay in the accumulators, so K/V are read 4× per query block, not 1×.

## 6. SRAM bank conflicts in the simulator (task 19)

`timing.bank_model: true` (default) charges SRAM bank conflicts:

- An order that streams tile SRAM gets per-cycle bank masks: one row per cycle for strided blocks, spread
  evenly for contiguous blocks.
- Each cycle that collides with a running order on the same tile adds one cycle to the new order.
- The cycles are counted in `xcry_hpm7` (`csrr`) and `stats["bank_conflict"]`.

| Kernel | Without | With bank model | Conflict cycles |
|---|---|---|---|
| GDN prefill, 512 tokens (cycles/token) | 88.9 | 94.4 (+6 %) | 6,508 |
| Attention prefill d = 256 | 42,955 | 43,215 (+0.6 %) | 1,252 |
| GEMM 256 × 1024 × 2048, 1 tile (utilisation) | 97.1 % | 96.0 % | |

The prefill is the case for the compiler's bank pass (`xcc/banks.py`); it does not apply it yet.

## Files

ISA: `xcry.yaml` (0.3.3: resid, VQRES, mx_16bit_ldw_loads, bank_model). Simulator: `xcrysim/machine.py`.
Compiler: `xcc/hilo.py`, `xcc/prefill_batch.py`, `xcc/attn_gqa.py`, `xcc/gdn_prefill.py` (dv, run_split),
`xcc/gdn_layer.py` (split). RTL / area: `rtl/xcry_router.v`, `rtl/area_budget.py`. Model:
`step2/swarm_sim.py` (pf_batch_tokens, factor 10.3 noted). Results: `pdf/split_v033.json`,
`pdf/prefill_batch_v033.json`, `pdf/gqa_v033.json`, `pdf/agents_v033.json`, `rtl/results/area_budget_v033.csv`.
