# Xcry 0.3.4: tasks 23, 24, 27 (11 December 2026)

Tests: 73 (2 new in `tests/test_v033.py`). Cycle counts come from xcrysim with the bank model; all results are in `pdf/v034.json`.

## Decision D-011 (task 24)

Uroš kept the PE with FP4 at double rate (96.6 µm², step3) in the area model, not the FP8-only cell
(75.2 µm²). Reason: weights increasingly come as FP4 (NVFP4, MXFP4), which halves memory traffic.
`rtl/area_budget.py` now keeps the model PE. D-48 die: 409 / 415 / 426 mm² (low / central / high), with
accumulator storage and ports. Follow-up: the ISA and the agent model still run FP4 at the FP8 rate (task 28).

## Shared inverse for a split GDN head (task 23)

`gen_prefill(dv=64, share=dict(h, mask))`, `run_split(share=True)`, `gdn_layer.run_layer(split=True, share=True)`:

- The two tiles of a split head invert alternate chunks: chunk c is inverted on tile c mod 2.
- Each tile multicasts [Tb | Tbg] (16 KB) with `NOC.MCAST` to both tiles, into 8 receive slots. `F_T` is raised on each tile.
- Every chunk's U, W, E and O read the received copy. Q Kᵀ is computed on both tiles.
- The multicast mask is set with `csrw xcry_mcast`, which the simulator did not wire before (fixed).
- To free a wait semaphore (A-format w reaches sem0–15), P and X of the squaring chain now share `S_X`. The
  drain is in order; the hazard detector and all tests agree.
- The results are bit-identical to the duplicated version.

| Cycles | 512 tokens | 1,024 tokens |
|---|---|---|
| Head on one tile (in SRAM, tuned) | 43,048 | 82,379 |
| Half head, inverse repeated (0.3.3) | 35,845 | 69,111 |
| **Half head, inverse shared** | **31,682** | **60,739** |
| GDN layer, 32 heads, 24 tiles, no split | 97,738 | 179,678 |
| Layer, split heads (0.3.3) | 91,319 | 172,227 |
| **Layer, split heads with shared inverse** | **83,062 (−15 %)** | **158,510 (−12 %)** |

Compared with the 0.3.3 layer (101,440 at 512 tokens, before the bank pass), the layer is now 18 % faster.

Limit: the receive slots are reused every 8 chunks without a credit semaphore. This is safe here because the
two tiles depend on each other every other chunk, so neither can run more than a few chunks ahead. An RTL
version should add a credit (task 29).

## Bank pass for the GDN prefill (task 27)

`layout(skew=...)` puts extra bytes (a multiple of 64, which shifts the buffer by one bank) before a buffer.
`tune_banks(T)` picks, for each buffer in turn, the skew that gives the fewest conflict cycles. It counts them
with the simulator's bank-conflict counter (xcry_hpm7, 0.3.3). The result, tuned at 256 tokens, is
`BANK_SKEW` (22 buffers) and is the default. Tbg stays right after Tb, so the shared mode can multicast both.

| GDN prefill, one tile, tuned | 512 tokens | 1,024 tokens |
|---|---|---|
| Bank-conflict cycles, no skew | 4,342 | 9,006 |
| with BANK_SKEW | 2,093 (−52 %) | 4,266 (−53 %) |
| Cycles, no skew → with skew | 44,540 → 43,048 (−3.4 %) | 85,071 → 82,379 (−3.2 %) |

## Advice given for task 25 (not decided)

The prefill cap should depend on the workload, with no cap by default. Turn it on when an agent brings
≥ 2,048 new tokens, or when the decode step exceeds its latency target. This is a scheduler rule; it needs
no hardware.
