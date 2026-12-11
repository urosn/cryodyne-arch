# Xcry ISA 0.3.5: changes

11 December 2026. Tasks 25, 28, 22, 29 and 30 of isa/TASKS.md, plus decision D-012. All 77 tests pass
(`python3 -m pytest isa/tests`).

## 1. Adaptive prefill cap (task 25, D-012)

`step2/swarm_sim.py` gets `pf_policy = "adaptive"`. A fused prefill pass is capped at `pf_cap_tokens`
(2,048) only when a round prefill is long (`pf_long_tokens`, 2,048 tokens) or the last generation step took
longer than `pf_step_target_s` (50 ms). The cold-start prefill of a new agent does not count. Otherwise the
pass is uncapped. `revc_sensitivity.BASE` now uses the adaptive policy.

| D-48 Duo, factor 10.3 | 8k | 64k | tools |
|---|---|---|---|
| no cap | 136 | 72 | 320 |
| fixed cap 2,048 | 152 | 72 | 264 |
| adaptive (D-012) | **152** | 72 | **320** |

D-64 Duo: 184 / 96 / 448 without a cap, 216 / 104 / 312 with the fixed cap, 216 / 104 / 448 adaptive.

## 2. FP4 x FP4 at twice the FP8 rate (task 28, follows D-011)

The area model has kept the FP8 + FP4 x2 cell since D-011. The ISA now uses it:

- `MX.LDW` with an MXFP4 or NVFP4 descriptor takes a weight block of up to 128 x 64 (two weights per cell)
  in the same 64 cycles.
- `MX.MM` / `MX.MMZ` take K <= 128 when both the activation descriptor and the active weights are FP4, in
  the same M + 127 cycles. That is twice the MACs per cycle.
- Mixed FP4 x FP8 stays at K <= 64 (task 33).
- Timing key `mx_fp4_x2: true` in `xcry.yaml`; `false` gives the 0.3.4 behaviour.
- Tests: `isa/tests/test_v035.py` (result against NumPy, MAC count, busy cycles equal to an FP8 K = 64
  block, limits).

The agent model sets `k1_fp4x2 = True` in BASE, the same assumption it makes for the GPU. This needs an
accuracy check with FP4 activations (task 32).

## 3. Agents lost to D-010 recovered (task 22)

The recurrent prefill factor was 8.3 before D-010 and 10.3 after it. The 0.3.4 layer with split heads and
the shared inverse is 83,062 cycles instead of 97,738, so the factor scales to 10.3 x 83,062 / 97,738 = 8.75
(task 35: measure it directly). BASE now uses 8.75.

| Agents (8k / 64k / tools), adaptive cap | D-48 Duo | D-64 Duo |
|---|---|---|
| factor 10.3, FP8 | 152 / 72 / 320 | 216 / 104 / 448 |
| factor 8.75, FP8 | 160 / 72 / 320 | 224 / 104 / 448 |
| factor 8.75, FP4 x2 (new BASE) | **208 / 88 / 384** | **272 / 128 / 544** |

Before D-010 the D-48 Duo had 144 / 72 / 320. Results: `isa/pdf/agents035.json`, `agents035_fp4.json`,
`agents035b.json`.

## 4. Credits for the shared-inverse slots (task 29)

With a shared inverse each tile multicasts [Tb | Tbg] of its chunks into slot RX[c % 8] on both tiles. In
0.3.4 nothing stopped the sender from overwriting a slot the partner had not read yet. It was safe in the
simulator only because both tiles run in step.

- The A-format `w` field reaches only sem0–15, and all were in use. Wn and E alternate strictly in the
  MX0 stream (signal Wn, wait Wn, signal E, wait E), so they now share one semaphore. That frees sem12 as
  `S_CR`.
- The receiver signals `S_RXF` (sem16, `s` only) when it has read a partner chunk. Later in the same chunk,
  after the E chain, it waits on it and sends a 64-byte `NOC.SEND` to the partner's `CRD` buffer with
  `s = S_CR`. That raises S_CR on the partner.
- The sender starts with 4 credits (the partner's 4 slots of its parity). It waits on S_CR before
  multicasting a chunk c >= 8.
- Only own chunks now return R_T. With share, R_T starts at 2, because Tb[c % 4] is reused every 4 chunks
  and only own chunks write it.

Cost at 512 tokens: half head 31,682 → 31,705 cycles tuned (+0.07 %). GDN layer 83,062 → 83,046. Tests:
`test_shared_inverse_slot_credits` (semaphores end at 0, signal and wait counts) and
`test_layer_share_with_credits`.

## 5. Bank pass for the other kernels (task 30)

`xcc/banks.tune_skew(names, score)` is the 0.3.4 GDN pass made generic. For each buffer in turn it keeps the
skew (0–1,024 bytes) that minimises (conflict cycles from xcry_hpm7, cycles). New tuners:
`attn_prefill.tune_banks`, `attn_gqa.tune_banks` and `gdn_prefill.tune_banks_half`. The half head keeps I
and cst at the whole-head positions, because both layouts share them on one tile. The tuned skews are the
defaults: `BANK_SKEW` in both attention files, `BANK_SKEW_HALF` in gdn_prefill. Results are in
`isa/pdf/banks_v035.json`.

| 512 tokens | conflict cycles before → after | cycles before → after |
|---|---|---|
| attention prefill, d = 256 | 1,252 → 1,056 (−16 %) | 43,215 → 43,169 |
| GQA, 2,048 context, 2 tiles | 158,136 → 133,780 (−15 %) | 1,457,237 → 1,456,390 |
| half head with share | 2,670 → 1,332 (−50 %) | 31,905 → 31,763 |

The conflicts mostly overlap with other work, so cycles change by less than 0.5 %. GDN layer with every
0.3.5 change: 82,938 cycles at 512 tokens. GQA keeps about 9 % conflict cycles and needs row-stride padding
(task 34).

## 6. Variant table

`step2/revd_22nm.py` was rerun with the new BASE: adaptive cap, factor 8.75, and FP4 x2 on K1 and the GPU.
The adaptive cap also applies to the GPU, so its numbers move from 352 / 168 / 832 to 320 / 192 / 800.
The table is in `step2/results/revd_22nm.csv`.

| Card | Power | Price | Agents 8k / 64k / tools | vs GPU 2029 |
|---|---|---|---|---|
| GPU 2029 (assumed) | 600 W | $9,000 | 320 / 192 / 800 | 1× |
| D-48 Duo | 465 W | $8,497 | 208 / 88 / 384 | 0.65 / 0.46 / 0.48 |
| D-64 Duo | 578 W | $8,579 | 272 / 128 / 544 | 0.85 / 0.67 / 0.68 |
| D-64 Duo 6400 | 560 W | $8,579 | 200 / 120 / 416 | 0.62 / 0.62 / 0.52 |
| D-96 Duo | 805 W | $8,770 | 272 / 208 / 672 | 0.85 / 1.08 / 0.84 |
| D-48 Quad | 900 W | $16,346 | 416 / 208 / 832 | 1.30 / 1.08 / 1.04 |
| D-64 Quad | 1,127 W | $16,510 | 544 / 280 / 1,088 | 1.70 / 1.46 / 1.36 |

Before 0.3.5 the D-64 Duo was at 0.52–0.57× of the GPU. Most of the gain comes from FP4 x2, so it depends on
task 32.

## New tasks

32–36 in isa/TASKS.md: FP4 activation accuracy, W4A8 rate, GQA stride padding, a direct measurement of
the recurrent prefill factor, and the 0.3.5 PDF with its Serbian translation. Item 31 (compiler) and item
20 (RTL) are split into subtasks with estimates.
