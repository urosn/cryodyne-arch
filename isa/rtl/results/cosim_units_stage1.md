# Co-simulation of the 0.3.7 RTL units against xcrysim (stage 1: 20b, 20e, 20f, 20g, 20h)

Run with `rtl/cosim_units.py` (see rtl/README.md). Cycles: xcrysim end of the last order vs RTL testbench cycles.

## 20b MX unit (xcry_mxu.v + xcry_mx.v SKEW = 1, Verilator)
| Case | xcrysim cyc | RTL cyc | Differing bytes | Max rel. error |
| --- | ---: | ---: | ---: | ---: |
| FP8 M64, FP32 out | 449 | 599 | 0 | 0 |
| FP8 M200, 2 blocks, bias + colscale + scale, BF16 out | 857 | 1,027 | 0 | 0 |
| FP8 M64, 3 blocks, GELU, FP8 out | 578 | 490 | 0 | 0 |
| FP8 M64, online softmax + causal mask | 457 | 634 | 3,150 | 1.4e-5 (exp table) |
| FP8 M64, RSCALE then NORM | 529 | 701 | 1,667 | 6.1e-8 |
| FP8 M64, resid FP8 (D-010 low part), ZERO acc5 | 449 | 422 | 0 | 0 |
| MXFP4 K128 M64 (D-011, D-013) | 449 | 742 | 0 | 0 |
| MXFP4 K128 M200, 2 blocks, SiLU | 857 | 1,512 | 14,521 | 6.8e-8 |

RTL is slower on FP32 output (4 lines per row, task 50) and on MXFP4 loads (transpose buffer, task 51).

## 20f NoC (xcry_noc.v, Icarus)
| Scenario | RTL cyc | xcrysim mesh cyc |
| --- | ---: | ---: |
| Unicast 96 KB (185.5 B/cycle) | 530 | 544 |
| Permutation | 270 | 284 |
| Hot spot (one ejection port) | 740 | 404 |
| Multicast 0 -> all 24 | 274 | 5,152 |
| 4 multicasts | 76 | 340 |
| LPDDR5X writes, interleaved (1,081 B/cycle, 89 % of 1,213) | 1,091 | 973 |
| LPDDR5X writes, not interleaved | 2,045 | — |

## 20e DMA (xcry_dma.v + xcry_nif.v + xcry_mc_stub.v, 24 tiles, 3 meshes)
All tile SRAM and LPDDR5X bytes equal to xcrysim in every case.
| Case | xcrysim cyc | RTL cyc |
| --- | ---: | ---: |
| LPDDR5X -> SRAM -> LPDDR5X (BF16 strided, unaligned) | 184 | 207 |
| NOC.SEND 5 -> 17 + local copy on a semaphore; NOC.MCAST 2 -> {2, 3, 8, 9} | 110 | 116 |
| GATHER 4 pages -> tile 10; SCATTER tile 11 -> 3 pages | 91 | 56 |
| MXFP4 + scales LPDDR5X -> tile 20; layout T BF16 tile 20 -> 21 | 144 | 142 |
| 24 tiles read 16 KB each from LPDDR5X | 358 | 658 (task 55) |

## 20g VPU (xcry_vpu.v, Icarus)
One program with every V* instruction (60 instructions). Bit-exact: VADD / VSUB / VMUL / VFMA (.F), VMAX, VMIN,
compares, VSEL, VQRES, VREDMAX, VREDSUM (numpy pairwise order), VREDARGMAX, VSETVL, VBCAST, VTOPK, VLD of FP32 / BF16 /
FP16 / FP8 E4M3 / E5M2 / INT8 and layout T, VST of FP32 / BF16 / FP8 (strided, layout T, vl = 13), VQUANT.NV4.
Approximations: VEXP 1.5e-5, VSILU 1.4e-5, VRSQRT and VRCP 1.2e-7 (1 ulp), VGELU absolute 1.7e-6 (task 59).
Cycles: xcrysim 101, RTL 219 (task 60).

## 20h STU.GDN, W = 128 (xcry_stu.v, Icarus)
| Case | xcrysim cyc | RTL cyc | S max rel. | O max rel. |
| --- | ---: | ---: | ---: | ---: |
| T = 8, S 128 x 128 FP16, O FP32 | 3,088 | 4,131 | 1.7e-5 (2 elements, 1 FP16 ulp) | 1.5e-7 |
| T = 4, S 64 x 128 FP32, O BF16 | 784 | 1,539 | 5.4e-8 | 0 |
| T = 4, S 96 x 64 FP16, O FP16, two orders on a semaphore | 1,184 | 3,397 | 0 | 0 |

The dot products use a pairwise tree; numpy's sgemv order is not specified, so FP32 results agree to ~1e-7.
