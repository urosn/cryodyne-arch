# P-019: chip co-simulation with the LPDDR5X controllers on their own clock

Generated from `python3 cosim_units.py chip` (8 programs, 24 tiles, against xcrysim): `MC_ASYNC = 0` (one clock) and
`XCRY_MC_ASYNC=1` (tb_chip `MCA = 1`: controller stubs on `mc_clk` with a 1.37 ns half period, `clk` 1 ns, four
`xcry_afifo` per port). `MC_ASYNC = 0` is identical to the results before P-018 / P-019 in every column.

| Program | SRAM diff bytes (1 clock / 2 clocks) | LPDDR5X diff bytes | RTL cycles (1 clock / 2 clocks) |
| --- | --- | --- | --- |
| core + VPU: integer, memory, branches, FP, CSR, TD | 0 / 0 | 0 / 0 | 212 / 212 |
| examples/matmul_v03.s 128 x 128 x 128 (DMA, MX0, S | 13 / 13 | 0 / 0 | 1325 / 1337 |
| examples/gdn_v03.s T = 8, 128 x 128 (STU.GDN) | 791 / 791 | 0 / 0 | 4333 / 4333 |
| examples/attn_decode_v03.s G = 8, d = 64, 128 toke | 58 / 58 | 0 / 0 | 1059 / 1069 |
| two tiles: NOC.SEND 5 -> 17, semaphore, VPU add, D | 0 / 0 | 0 / 0 | 321 / 327 |
| random core program, 400 instructions (RV32IM + F | 0 / 0 | 0 / 0 | 1266 / 1266 |
| examples/gdn.s T = 4, 128 x 128 (STU.LD / SCALE / | 393 / 393 | 0 / 0 | 3869 / 3869 |
| BAR x2 on tiles 2, 9, 20, SEM.SIGNAL.R 2 -> 9, STU | 0 / 0 | 0 / 0 | 322 / 322 |

The data are the same byte for byte with and without the crossing (the SRAM differences against xcrysim existed
before P-018 and are not caused by these changes); only programs that use LPDDR5X take a few more cycles (+6 to +12),
the latency of the synchronisers. 19 Dec 2026.
