# RTL prototype, stage 2 (20i–20m): chip and FPGA top against xcrysim

Generated with `python3 cosim_units.py chip` and `python3 cosim_units.py fpga` (Icarus Verilog 12, xcrysim of ISA
0.3.8 with D-016). Every case runs the same machine code on both: xcrysim assembles the program, `xcry_enc.py` encodes it
(RV32IM + F subset and Xcry words) and the host loads it into the tile instruction memory. The descriptors and x
registers that the xcrysim host sets directly are set by a prologue (li / TD.SET) in both. All SRAM lines touched and
the whole LPDDR5X image (512 KB) are compared byte for byte.

## 20k: chip top (xcry_chip.v, 6 x 4 tiles, behavioural LPDDR5X controllers)

| Case | xcrysim cyc | RTL cyc | Differences |
| --- | ---: | ---: | --- |
| Core + VPU: integer, memory, branches, FP, CSR, TD.LD, VLD / VST | 86 | 212 | 0 |
| examples/matmul_v03.s 128 x 128 x 128 (DMA, MX0 double buffer, SiLU, BF16) | 1,209 | 1,568 | 13 bytes in 40,897 changed: 1 BF16 ulp (SiLU) |
| examples/gdn_v03.s T = 8, 128 x 128 (STU.GDN) | 3,186 | 4,333 | S: 4 lines 1 FP16 ulp; O (FP32): max abs 6.0e-8 (|O| ≤ 0.32), summation order |
| examples/attn_decode_v03.s G = 8, d = 64, 128 tokens (GATHER, OSM, RSCALE, NORM) | 811 | 1,557 | 58 bytes: OUT up to 7 BF16 ulp, STAT ~1.6e-5 (exp approximation moves the FP8 rounding of P, task 74) |
| Two tiles: NOC.SEND 5 → 17, semaphore, VPU add, DMA to LPDDR5X | 149 | 321 | 0 |
| Random core program, 400 instructions (RV32IM + F subset) | 521 | 1,266 | 0 |

LPDDR5X: 0 bytes differ in every case. The RTL is slower mainly because the prototype core is multi-cycle (~2.4
cycles per instruction, task 70).

## 20l: FPGA top (xcry_fpga_top.v, tiles 0, 1, 6, 7; AXI4 memory ports; host through AXI4-Lite)

The 8 controller ports go through `xcry_mc_axi.v` to one behavioural AXI4 memory (`tb_fpga.v`); the host loads programs
and SRAM and reads results through the AXI4-Lite registers, as the PCIe BAR of the V80 would.

| Case | xcrysim cyc | RTL cyc | Differences |
| --- | ---: | ---: | --- |
| Core + VPU (tile 0) | 86 | 239 | 0 |
| Two tiles: NOC.SEND 1 → 6, semaphore, VPU add, DMA to memory | 149 | 371 | 0 |
| examples/matmul_v03.s 128 x 128 x 128 on tile 0 (weights over all 8 AXI ports) | 1,209 | 1,595 | 13 bytes: 1 BF16 ulp (SiLU), as on the chip top |

RTL cycles include the AXI-Lite polling of the host (start to halt seen by the host).

## Regression of the stage-1 units after the stage-2 changes

`XCRY_SIM=verilator python3 cosim_units.py mxu` and `dma`, on main with ISA 0.3.8: data errors are the same as in stage 1
(MXU: 0 in 5 cases, OSM 1.4e-5, RSCALE + NORM 6.1e-8, FP4 SiLU 6.8e-8; DMA: 0 bytes in 5 cases); RTL cycles unchanged.
xcrysim cycles of the MXU cases moved with 0.3.8 (e.g. fp8 M64 386, was 449).

## 20m

See `lint_cdc_20m.md`.
