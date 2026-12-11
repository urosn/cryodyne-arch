# Xcry RTL (0.3.2–0.3.6): MX array, drain port, accumulator tiles, drain epilogue, tile SRAM

| File | Content |
| --- | --- |
| `xcry_pe.v` | processing element: FP8 E4M3, BF16 in two passes (parameter `BF16`), 0.3.6 MXFP4 x2 (`FP4X2` 1: scale blocks along N, 2: along K) |
| `xcry_mx.v` | N × N array, input skew, BF16 edge converter, row tags, int → FP32, 2 × 256 × N FP32 accumulators in 64-row tiles, MMZ, drain port |
| `fp32.v` | FP32 helpers (truncating): int → FP32, add, multiply; STU lane and accumulator column for area |
| `xcry_drain.v`, `tb_drain.v` | 0.3.6 (20a): MX.ST epilogue, scale / bias / colscale / mask / rowop / act / resid / FP8, BF16 output |
| `xcry_sram.v`, `tb_sram.v` | 0.3.6 (20d): tile SRAM, 32 banks x 64 B, 4 ports, round-robin per bank, hpm7 |
| `tb_mx.v` | testbench: LDW, SWAP, MM(Z), ST with hex files |
| `cosim.py` | runs the testbenches (Icarus Verilog) and the same sequences on xcrysim: check (FP8 / BF16), check_fp4, check_fp4k, check_drain, run_rtl_sram vs ref_sram |
| `synth_area.py` | Yosys + ASAP7 area of the PE variants, accumulator port and STU lane; results in `results/area_asap7.csv` |

    python3 cosim.py            # 64 x 64, ~2 minutes with iverilog
    python3 synth_area.py results/area_asap7.csv
