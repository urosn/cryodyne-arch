# Xcry RTL (0.3.2–0.3.7): MX array and unit, drain epilogue, tile SRAM, DMA, NoC, VPU

| File | Content |
| --- | --- |
| `xcry_pe.v` | processing element: FP8 E4M3, BF16 in two passes (parameter `BF16`), 0.3.6 MXFP4 x2 (`FP4X2` 1: scale blocks along N, 2: along K) |
| `xcry_mx.v` | N × N array, input skew, BF16 edge converter, row tags, int → FP32, 2 × 256 × N FP32 accumulators in 64-row tiles, MMZ, drain port |
| `fp32.v` | FP32 helpers (truncating): int → FP32, add, multiply; STU lane and accumulator column for area |
| `xcry_drain.v`, `tb_drain.v` | 0.3.6 (20a): MX.ST epilogue, scale / bias / colscale / mask / rowop / act / resid / FP8, BF16 output |
| `xcry_sram.v`, `tb_sram.v` | 0.3.6 (20d): tile SRAM, 32 banks x 64 B, 4 ports, round-robin per bank, hpm7 |
| `tb_mx.v` | testbench: LDW, SWAP, MM(Z), ST with hex files |
| `xcry_mxu.v`, `tb_mxu.v` | 0.3.7 (20b): MX unit: main and drain queues, semaphores, LD / feed / drain / zero engines, FP8 and MXFP4 (layout T, transpose buffer) loads, ST epilogue pipeline with byte-masked line writes, RSCALE, OSM statistics; `xcry_mx.v` SKEW = 1 (SWAP token, skewed LDW) |
| `xcry_noc.v`, `tb_noc.v` | 0.3.7 (20f): 6 x 4 mesh router (XY, multicast tree with partial forwarding, round robin), mesh with north / south edge ports for the LPDDR5X controllers |
| `xcry_dma.v`, `xcry_nif.v`, `xcry_mc_stub.v`, `tb_dma.v` | 0.3.7 (20e): DMA engine (2D, GATHER, SCATTER, NOC.SEND, NOC.MCAST, FP4 scale tables), tile network interface (data / request / acknowledgement meshes), behavioural LPDDR5X controller stub; 24-tile testbench |
| `xcry_vpu.v`, `tb_vpu.v` | 0.3.7 (20g): VPU, 64 lanes FP32, 32 registers, every V* instruction of 0.3.6 |
| `xcry_stu.v`, `tb_stu.v` | 0.3.7 (20h): STU.GDN, W = 128 lanes, 3 cycles per state row, state kept in the unit |
| `cosim_units.py` | co-simulation of the units against xcrysim: `mxu` (8 cases), `noc` (7 scenarios), `dma` (5 cases, 24 tiles), `vpu` (60 instructions), `stu` (3 cases); results in `results/cosim_units_stage1.md` |
| `cosim.py` | runs the testbenches (Icarus Verilog) and the same sequences on xcrysim: check (FP8 / BF16), check_fp4, check_fp4k, check_drain, run_rtl_sram vs ref_sram |
| `synth_area.py` | Yosys + ASAP7 area of the PE variants, accumulator port and STU lane; results in `results/area_asap7.csv` |

    python3 cosim.py            # 64 x 64, ~2 minutes with iverilog
    XCRY_SIM=verilator python3 cosim_units.py mxu   # ~16 min Verilator build, then ~10 s per case
    python3 cosim_units.py noc                      # Icarus, a few minutes
    XCRY_SIM=verilator python3 cosim_units.py dma   # ~10 min build
    python3 cosim_units.py vpu                      # Icarus, seconds
    python3 cosim_units.py stu                      # Icarus, ~1.5 min
    python3 synth_area.py results/area_asap7.csv
