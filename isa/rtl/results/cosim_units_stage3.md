# RTL prototype, stage 3: tasks 57, 68, 72, 75 and D-017

Generated with `XCRY_SIM=verilator python3 cosim_units.py mxu`, `python3 cosim_units.py chip` and the FPGA top cases
of `cosim_units.py fpga` (Icarus Verilog 12, Verilator 5, xcrysim of ISA 0.3.8, main after PR 18).

## Changes

| Task | File | What |
| --- | --- | --- |
| 75 (D-016) | `xcry_drain.v`, `xcry_mxu.v` | exp and 1/x shared by N/2 = 32 lanes; a slow row (OSM, NORM, SiLU, GELU) holds its input 2 cycles, the MX unit issues no row in the cycle after it |
| 57 | `xcry_mxu.v` | MX.ZERO in one cycle: one clear bit per accumulator row; the next MM row overwrites, the next ST of a cleared row drains 0 |
| D-017 | `xcry_mxu.v`, `xcry_tile.v`, `tb_mxu.v` | MX unit port E (tile SRAM ports 22 / 23): the drain writes two lines (128 B) a cycle |
| 68 | `xcry_core.v`, `xcry_tile.v`, `xcry_chip.v`, `xcry_stu.v` | BAR (chip barrier unit, all members released in the same cycle, reusable), SEM.SIGNAL.R (sideband, one chip), STU.LD / ST / SCALE / RANK1 / DELTA / QRY (orders the core waits for) |
| 72 | `xcry_mc_axi.v`, `tb_fpga.v` | AXI bridge with 8 writes and 8 reads in flight (one ID, in order); the test AXI memory takes 16 transactions per port and answers after 24 cycles |

## MX unit (Verilator)

Data errors are the same as in stages 1 and 2 in all 8 cases.

| Case | xcrysim cyc | RTL cyc stage 2 | RTL cyc now | Differences |
| --- | ---: | ---: | ---: | --- |
| fp8 M64 FP32 out | 450 | 599 | 471 | 0 |
| fp8 M200 2 blocks + bias, colscale, scale, BF16 out | 794 | 1,027 | 876 | 0 |
| fp8 M64 3 blocks, GELU, FP8 out | 516 | 490 | 539 | 0 (slow rows 2 cycles, D-016) |
| fp8 M64 online softmax + causal mask | 458 | 634 | 507 | max rel 1.4e-5 |
| fp8 M64 RSCALE, then NORM | 530 | 701 | 574 | max rel 6.1e-8 |
| fp8 M64 resid FP8, ZERO of acc5 | 386 | 422 | 422 | 0 |
| fp4 K128 M64 | 450 | 742 | 614 | 0 |
| fp4 K128 M200 2 blocks, SiLU | 994 | 1,512 | 1,113 | max rel 6.8e-8 |

## Chip top (Icarus)

| Case | xcrysim cyc | RTL cyc stage 2 | RTL cyc now | Differences |
| --- | ---: | ---: | ---: | --- |
| Core + VPU | 86 | 212 | 212 | 0 |
| examples/matmul_v03.s 128 x 128 x 128 | 1,209 | 1,568 | 1,325 | 13 bytes, 1 BF16 ulp (SiLU), as before |
| examples/gdn_v03.s T = 8 (STU.GDN) | 3,186 | 4,333 | 4,333 | as before (summation order) |
| examples/attn_decode_v03.s | 811 | 1,557 | 1,059 | 58 bytes, as before (task 74) |
| Two tiles: NOC.SEND 5 → 17 | 149 | 321 | 321 | 0 |
| Random core program, 400 instructions | 521 | 1,266 | 1,266 | 0 |
| examples/gdn.s T = 4 (STU.LD / SCALE / DELTA / QRY / ST, task 68) | 4,734 | — | 3,869 | state exact; output 393 bytes, max abs 3.0e-8 (summation order) |
| BAR twice on tiles 2, 9, 20, SEM.SIGNAL.R 2 → 9, STU.RANK1 / SCALE (task 68) | 127 | — | 322 | 0 |

## FPGA top, AXI bridge (task 72)

With 24 cycles of AXI memory latency:

| Case | Old bridge (1 in flight) | New bridge (8 + 8) | Differences |
| --- | ---: | ---: | --- |
| Core + VPU (tile 0) | — | 239 | 0 |
| Two tiles 1 → 6, DMA to memory | — | 383 | 0 |
| examples/matmul_v03.s on tile 0, weights over all 8 AXI ports | 1,943 | 1,403 (−28 %) | 13 bytes, 1 BF16 ulp (SiLU), as before |
