# Xcry / xcrysim / xcc 0.3.2: tasks 1–6 of TASKS.md (11 December 2026)

Every number below comes from xcrysim, Icarus Verilog or Yosys runs in this repository, unless
it says *estimate*. Simulator timing is still an estimate (section 14 of the spec): numbers
compare variants; they are not silicon numbers.

## ISA and simulator changes

| Change | Where | Why |
| --- | --- | --- |
| 32 semaphores per tile. The A-format `w` field stays 4 bits (sem0–15); `s` (5 bits) and `SEM.*` reach sem0–31 | `asm.py`, `machine.py`, `xcry.yaml` | the pipelined GDN prefill uses all 15; streaming from LPDDR5X needs 3 more (sem16–18) |
| `csrr` / `csrw` for the Xcry CSRs (`xcry_wdog`, `xcry_trap`, `xcry_epc`, ...) | `asm.py`, `machine.py` | watchdog and trap state are now programmable |
| Exceptions of section 8 simulated with `Chip(traps=True)`: RANGE, SHAPE, PROT (DMA windows), SEM_OVF, WDOG, NOC_ERR, LINK_ERR, ILLEGAL. A unit exception stops its queue, records cause and issue PC, the core takes the interrupt (handler = WFI) | `machine.py` | spec 8 was only written down |
| Watchdog: any core wait longer than `xcry_wdog` × 1,024 cycles traps WDOG with the waiting PC; without traps it raises `DeadlockError("watchdog ...")` | `machine.py` | |
| Controller recovery per kernel: `Chip.recover(mask)` halts, drops queues and in-flight orders, clears semaphores, barriers and accumulators; `Chip.restart(tile, prog)` | `machine.py` | spec 8 "recovery is per kernel" |
| Several chips: `Chip(..., chips=n)`; addresses of other chips' tiles (0x02_0000_0000 + c × 0x2000_0000) and LPDDR5X (0x90_0000_0000 + c × 64 GB); `SEM.SIGNAL.R` with x[8] = 1 crosses chips; link latency and bandwidth from `xcry.yaml`; a link marked down gives LINK_ERR | `machine.py` | spec 10 |
| NoC / LPDDR5X / chip-link contention model, timing key `noc_model: mesh` (default stays `ideal`) | `xcrysim/noc.py` | spec 14 said "the NoC has no congestion" |

Tests: `tests/test_v032.py` (16 tests). Whole suite: **63 passed**.

## 1. Prefill: two inversions on MX1 (target was ~45 cycles/token)

- MX1 now inverts two chunks at once (interleaved chains, power tiles acc4/acc6, X tiles acc5/acc7),
  with 4 L/T slots and 2 E/S slots.
- Profile-guided merge (`tune_prefill`): run, read each unit's start time from the trace, re-merge
  the MX0 and MX1 streams in that order, keep the best.

| Tokens | 0.3.1 | 0.3.2 tuned | Error O |
| --- | --- | --- | --- |
| 512 | 66.2 cycles/token | **60.8** | 0.45 % |
| 1,024 | — | **58.0** | 0.27 % |

**Not reached: 45.** The trace shows why: MX0 is busy 79 % of the time (U, W, E, O and K Kᵀ are
24,576 busy cycles at 512 tokens = 48 cycles/token on MX0 alone); 45 would need both arrays
100 % busy with perfect balance. Further gains need less MX0 work (FP8 for K Kᵀ where accuracy
allows, or fewer weight loads), not a better schedule.

## 2. Whole GDN layer, 32 heads on 24 tiles, inputs from LPDDR5X (`xcc/gdn_layer.py`)

K, V, Q, g, β stream in by DMA.2D two chunks ahead; O and the final state go back to LPDDR5X.
Tiles 0–7 run two heads one after the other, tiles 8–23 one head.

| Tokens | One head, in SRAM | One head, streamed | Whole layer (32 heads) | Max error |
| --- | --- | --- | --- | --- |
| 512 | 60.8 c/t | 72.1 c/t | **73,846 cycles (82 µs)** | 0.66 % |
| 1,024 | 58.0 c/t | 65.1 c/t | **133,288 cycles (148 µs)** | 0.60 % |

Streaming costs ~4,700 cycles per head (start: first chunk + S0; end: last O chunks + state).
The layer is set by the 8 tiles with two heads (67 % of tiles busy on average). Next step: split a
head's 128 value rows over two tiles (rows of S are independent) for ~1.33 heads per tile, about
−30 % layer time (estimate).

## 3. Compiler operators (`xcc/`)

| Operator | File | Result |
| --- | --- | --- |
| Causal attention prefill (MX.MM + OSM epilogue + MX.RSCALE + NORM, triangular mask on the diagonal chunk, no VPU) | `attn_prefill.py` | 512 tokens, d = 256: **31,179 cycles per head**, error 0.07 %, MX busy 89 % |
| MoE expert (gate+up, down) | measured with `gemm.py` | 69.8k cycles per expert per tile while ≤ 64 tokens use it: **weight-bound** (3 MB FP8 per expert at 50 B/cycle) |
| Whole Qwen3-Next-80B layer | `qwen3next_layer.py` | table below |
| SRAM bank assignment (32 banks × 80 KB, 64-byte interleave) | `banks.py` | skew + stride padding: attention step **276 → 80** conflict cycles (cost model; the simulator does not charge bank conflicts yet) |
| MLIR lowering (linalg.matmul, linalg.generic SiLU fused into the epilogue, linalg.fill) | `mlir_lower.py` | real MLIR parser (upstream bindings in `iree-base-compiler`); MLP 128×256→512→256 runs on xcrysim, **error 0.18 %**, 10,245 cycles |

Qwen3-Next-80B-A3B, prefill of 512 tokens on one D-48 chip (cycles at 0.9 GHz):

| Layer part | Cycles | How |
| --- | --- | --- |
| GDN: in_proj (2048 → 12,352), FP8 | 67,972 | simulated |
| GDN: chunked recurrence, 32 heads | 73,846 | simulated |
| GDN: out_proj (4096 → 2048) | 22,454 | simulated on 8 tiles, scaled |
| GDN: conv1d + gated RMSNorm (VPU) | 19,114 | estimate |
| Attention: q/k/v projections | 50,715 | scaled from in_proj |
| Attention: 16 heads of 256 | 31,179 | simulated |
| Attention: o_proj | 22,454 | scaled |
| **MoE: 512 experts, ~10 tokens each** | **1,534,632** | simulated per expert |
| MoE: shared expert, router | 11,533 | simulated / estimate |

Whole model (36 GDN + 12 attention layers): **91 ms for 512 tokens (5,600 tokens/s); MoE is 90 %**.
The routed experts read all 1.6 GB of expert weights per layer, whatever the batch. Prefill must
be batched across agents (thousands of tokens per batch) to amortise the weights: at 4,096 tokens
the non-MoE work grows 8× and MoE stays the same (estimate ~25k tokens/s).

## 4. Simulator: exceptions, watchdog, chip link, NoC congestion

All implemented and tested (see the table at the top).

**Finding (important): the NoC as specified cannot carry the LPDDR5X bandwidth.** With
`noc_model: mesh`, 24 tiles streaming from LPDDR5X at the same time:

| NoC | Chip bandwidth | of 1,213 B/cycle |
| --- | --- | --- |
| ideal (0.3.1 simulator) | 1,194 B/cycle | 98 % |
| as specified: 64 B/cycle links, one 64 B/cycle port per controller | **509 B/cycle** | **42 %** |
| 128 B/cycle links, 192 B/cycle controller ports | 1,014 B/cycle | 84 % |
| 192 B/cycle links and ports | 1,199 B/cycle | 99 % |

Each controller enters the mesh through one router: that port and the edge-row links carry all its
traffic. Effect on measured kernels: GEMM in_proj utilisation 97 % → 66 %, GDN layer +11 %;
weight-bound work (MoE, decode) would slow ~2.3×. Recommendation for 0.3.2: controller ports and
edge links of 192 B/cycle (or two NoC planes), which restores the bandwidth in the model.

## 5. Area by synthesis (Yosys + ASAP7 predictive 7 nm, scaled ×6 / 0.7 to 22 nm like step2)

| Block | ASAP7 µm² | 22 nm µm² (estimate) | Per chip |
| --- | --- | --- | --- |
| PE FP8 (0.3) | 75.2 | 645 | 126.8 mm² for 196,608 PEs |
| PE FP8 + BF16 in 2 passes (0.3.1) | 102.4 (**+36 %**) | 878 | 172.5 mm² (**+45.7 mm²**) |
| Accumulator port, one column (int → FP32, add) | 199.9 | 1,713 | 5.3 mm² (64 columns × 48 arrays) |
| STU lane (FP32 multiply-add) | 417.5 | 3,579 | W = 128: 11.0 mm² lanes, **~16.5 mm²** with ×1.5 for buffers and control (spec estimate: 13.8 mm²) |

- **BF16 in the array cell costs ~46 mm² (≈ +12 % of the 384 mm² die)**: weight registers double
  (2 × 16 bits), the multiplier grows from 4×4 to 8×4 bits, the alignment shifter and partial sum
  widen. Options: BF16 only in MX1 (half the cost), or keep BF16 out of the cell and run BF16 as
  FP8 hi/lo splits (4 passes, no area).
- **Accumulator storage is not in the area model**: 2 × 256 × 64 FP32 = 128 KB per array, 6 MB
  per chip, ~10 mm² as single-port SRAM, 15–20 mm² as the 2-port memory a read-modify-write needs
  (estimate). The 0.3.1 tile addressing itself (row offset adders, row-aware interlock) is tiny.
- The step3 PE (FP8 + FP4×2) synthesises to the same area with this flow (75.2 vs 74.0 µm² for FP8).

## 6. RTL of the first tile piece (`rtl/`)

`xcry_pe.v` (PE, FP8 and BF16 two-pass), `xcry_mx.v` (64 × 64 array, input skew, BF16 edge
converter, column maxima, row tags, int → FP32, two accumulators of 256 × 64 in 64-row tiles, MMZ,
drain port), `fp32.v`, testbench `tb_mx.v`, co-simulation `cosim.py` against xcrysim:

| Case | RTL vs xcrysim | MX.MM latency RTL / xcrysim |
| --- | --- | --- |
| FP8, M = 64 | **bit-exact** | 192 / 191 |
| FP8, M = 200 | **bit-exact** | 328 / 327 |
| BF16, M = 64 | 7.7 × 10⁻⁵ relative (exponent window of 11 + truncation) | 256 / 255 |

The one-cycle difference is the RTL input register; the simulator's `M + 127` holds. A full tile
(core, DMA, VPU, STU, NoC router, SRAM banks) is about 10–20× this RTL; the array is the largest
and most regular piece. Next: drain epilogue (OSM, NORM, scale), DMA and SRAM model, then FPGA
synthesis for the Alveo V80.

## Tools added

`iverilog`, `verilator`, `yosys` (apt), `iree-base-compiler` (pip, for MLIR). ASAP7 liberty files
are fetched by `rtl/synth_area.py` from OpenROAD-flow-scripts (BSD-3), not stored.

## Decision D-009 (11 December 2026): NoC links and controller ports of 192 B/cycle

Uroš took the recommendation. `xcry.yaml`: `noc_bytes_per_cycle` 64 → 192, `mc_attach_bytes_per_cycle`
64 → 192. With `noc_model: mesh` the chip now reaches 1,199 of 1,213 B/cycle from LPDDR5X. The ideal
model also charges chip-link bandwidth and latency for transfers to another chip (it used the NoC rate).
Recorded in `DECISIONS.md` as D-009. Router and wire area are not yet in the area model.

## Decision D-010 (11 December 2026): no BF16 in the array cell

Uroš chose option C. The cell stays FP8 (and FP4); BF16/FP16 operands are split into FP8 hi and lo
parts with per-tensor scales and run in 3 passes (hi·hi + hi·lo + lo·hi). `xcry.yaml`:
`mx_16bit_passes` 2 → 3. Precision model `xcc/precision.py` (GDN chunked prefill, 256 tokens):

| Option | Output error | State error |
|---|---|---|
| A. BF16 in both arrays (0.3.1) | 0.55 % | 0.44 % |
| B. BF16 only in MX1 | 9.9 % | 4.7 % |
| **C. FP8 hi/lo, 3 passes (chosen)** | **0.30 %** | **0.32 %** |
| FP8 with per-tensor scale only | 9.8 % | 8.7 % |

Cost: recurrent prefill ~+35 % cycles per head (65 → 88 at 512 tokens, untuned), attention prefill
~+30 %; whole-model prefill ~+2 % (MoE dominates). Saves ~46 mm² per chip on 22 nm. One test
threshold in `tests/test_v031.py` moved from 100 to 120 cycles per token. Follow-up for 0.3.3: MX.ST
residual mode, BF16 split on the VPU, and the second weight load (hi, lo) in the simulator timing.
Recorded in `DECISIONS.md` as D-010.
