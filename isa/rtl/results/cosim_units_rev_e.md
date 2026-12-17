# RTL prototype, rev E (task 85): cosim against xcrysim rev E

Generated with `python3 cosim_units.py unit_e`, `python3 cosim_units.py chip_e`, and the rev D regressions
`vpu`, `stu`, `XCRY_SIM=verilator … dma`, `chip` (Icarus Verilog 12, Verilator 5, xcrysim of ISA 0.4.5 with
`Chip(rev="E")`). Details of the RTL in `isa/CHANGES_v0.4.5.md` §7.

## Units

| Case | xcrysim cyc | RTL cyc | Differences |
| --- | ---: | ---: | --- |
| VHIST + VCMPRS (21 instructions, NaN inputs, mask with NaN lanes) | 34 | 125 | none in registers, scalars and SRAM; the RTL-only row with s1 = 250 traps RANGE (02) as expected |
| STU.GDN.V T=8, S 128×128 FP16, O FP32, g FP32 | 3 104 | 4 251 | S: 1 element, max rel 4.8e-6; O: max rel 1.3e-7 (rounding) |
| STU.GDN.V T=4, S 64×128 FP16, O FP32, g FP16 | 792 | 1 319 | S: 1 element, max rel 4.6e-6; O: max rel 1.2e-7 |
| STU.GDN.V T=4, S 64×128 FP16, O FP32, g BF16 | 792 | 1 319 | S: 2 elements, max rel 3.7e-5; O: max rel 1.2e-7 |
| STU.GDN.V T=4, S 96×64 FP16, O FP16, two orders | 1 200 | 3 477 | none |

The STU differences are of the same kind as those of the scalar `STU.GDN` on main (last bit of an FP16 state
element after FP32 accumulation in a different order); the rev D `stu` cases give exactly the numbers of main.

## Chip, rev E (REV = 1)

One run with six tiles, each doing one case: tile 0 `DMA.ROPE` BF16 8×128, R = 64; tile 1 `DMA.ROPE2` FP32
8×96, R = 32, destination 8×64 (raw columns 32..63 through pass A2); tile 2 `DMA.ROPE2` E4M3 16×64, R = 64,
destination at an unaligned base 0x5010 with stride 80; tile 3 `VLD` mask → `VCMPRS` into a row-index table →
`TD.SET` → `DMA.GATHER` from LPDDR5X; tile 4 `DMA.SCATTER` of 4 rows to LPDDR5X rows 5, 0, 9, 2; tile 5
`STU.LD` FP32 32×64 → `STU.DSCALE` (a with 0 and −1) → `STU.ST` FP16.

| Result | Value |
| --- | --- |
| SRAM bytes changed by the programs | 17 602 |
| SRAM bytes different from xcrysim | **0** |
| LPDDR5X bytes different from xcrysim | **0** |
| xcrysim / RTL cycles until all six tiles halt | 151 / 381 |

## Traps (one tile per run)

| Case | Revision | xcrysim | RTL |
| --- | --- | --- | --- |
| DMA.ROPE | D | ILLEGAL (01) | ILLEGAL (01) |
| DMA.ROPE2 | D | ILLEGAL | ILLEGAL |
| VHIST | D | ILLEGAL | ILLEGAL |
| VCMPRS | D | ILLEGAL | ILLEGAL |
| STU.DSCALE | D | ILLEGAL | ILLEGAL |
| DMA.GATHER, table with layout bit1 | D | ILLEGAL | ILLEGAL |
| DMA.ROPE, position 8 of an 8-row table | E | RANGE (02), nothing written | RANGE, nothing written |
| DMA.ROPE, R = 31 | E | SHAPE (05) | SHAPE |

## Rev D regressions (REV = 0)

| Run | Result |
| --- | --- |
| `vpu` (61 instructions) | same differences as on main (v15–v19 by rounding, 94 SRAM bytes), same cycles (102 / 221) |
| `stu` (3 STU.GDN cases) | same numbers as on main |
| `dma` (5 cases, 24 tiles, Verilator) | 0 bytes of difference, same RTL cycles as stage 1 |
| `chip` (8 programs) | same differences and RTL cycles as in stage 3 (matmul 13 bytes, gdn_v03 791 bytes as on main, attention 58 bytes, gdn.s 393 bytes, the other four 0) |

With `REV = 1` only the FULL tiles get the rotation engine (`xcry_chip.v` passes `REV` to them); the others stay
rev D, as they already carry no MX0, VPU or STU, so that the simulation stays small.
