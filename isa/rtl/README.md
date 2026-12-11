# Xcry RTL (0.3.2): MX array, drain port, accumulator tiles

| File | Content |
| --- | --- |
| `xcry_pe.v` | processing element: FP8 E4M3, and BF16 in two passes (parameter `BF16`) |
| `xcry_mx.v` | N × N array, input skew, BF16 edge converter, row tags, int → FP32, 2 × 256 × N FP32 accumulators in 64-row tiles, MMZ, drain port |
| `fp32.v` | FP32 helpers (truncating): int → FP32, add, multiply; STU lane and accumulator column for area |
| `tb_mx.v` | testbench: LDW, SWAP, MM(Z), ST with hex files |
| `cosim.py` | runs the testbench (Icarus Verilog) and the same sequence on xcrysim, compares values and latency |
| `synth_area.py` | Yosys + ASAP7 area of the PE variants, accumulator port and STU lane; results in `results/area_asap7.csv` |

    python3 cosim.py            # 64 x 64, ~2 minutes with iverilog
    python3 synth_area.py results/area_asap7.csv
