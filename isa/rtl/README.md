# Xcry RTL (0.3.2–0.4.5): MX array and unit, drain epilogue, tile SRAM, DMA, NoC, VPU, STU, tile core, chip, FPGA build

| File | Content |
| --- | --- |
| `xcry_pe.v` | processing element: FP8 E4M3, BF16 in two passes (parameter `BF16`), 0.3.6 MXFP4 x2 (`FP4X2` 1: scale blocks along N, 2: along K) |
| `xcry_mx.v` | N × N array, input skew, BF16 edge converter, row tags, int → FP32, 2 × 256 × N FP32 accumulators in 64-row tiles, MMZ, drain port |
| `fp32.v` | FP32 helpers (truncating): int → FP32, add, multiply; STU lane and accumulator column for area |
| `xcry_drain.v`, `tb_drain.v` | 0.3.6 (20a): MX.ST epilogue, scale / bias / colscale / mask / rowop / act / resid / FP8, BF16 output; task 75: exp and 1/x shared by 32 lanes (D-016), slow rows 2 cycles |
| `xcry_sram.v`, `tb_sram.v` | 0.3.6 (20d): tile SRAM, 32 banks x 64 B, 4 ports, round-robin per bank, hpm7 |
| `tb_mx.v` | testbench: LDW, SWAP, MM(Z), ST with hex files |
| `xcry_mxu.v`, `tb_mxu.v` | 0.3.7 (20b): MX unit: main and drain queues, semaphores, LD / feed / drain / zero engines, FP8 and MXFP4 (layout T, transpose buffer) loads, ST epilogue pipeline with byte-masked line writes, RSCALE, OSM statistics; `xcry_mx.v` SKEW = 1 (SWAP token, skewed LDW); task 57: MX.ZERO in one cycle (clear bit per row); D-017: two output lines a cycle (ports D and E, 128 B) |
| `xcry_noc.v`, `tb_noc.v` | 0.3.7 (20f): 6 x 4 mesh router (XY, multicast tree with partial forwarding, round robin), mesh with north / south edge ports for the LPDDR5X controllers |
| `xcry_dma.v`, `xcry_nif.v`, `xcry_mc_stub.v`, `tb_dma.v` | 0.3.7 (20e): DMA engine (2D, GATHER, SCATTER, NOC.SEND, NOC.MCAST, FP4 scale tables), tile network interface (data / request / acknowledgement meshes), behavioural LPDDR5X controller stub; 24-tile testbench |
| `xcry_vpu.v`, `tb_vpu.v` | 0.3.7 (20g): VPU, 64 lanes FP32, 32 registers, every V* instruction of 0.3.6 |
| `xcry_stu.v`, `tb_stu.v` | 0.3.7 (20h): STU.GDN, W = 128 lanes, 3 cycles per state row, state kept in the unit; task 68: synchronous STU.LD / ST / SCALE / RANK1 / DELTA / QRY |
| `cosim_units.py` | co-simulation of the units against xcrysim: `mxu` (8 cases), `noc` (7 scenarios), `dma` (5 cases, 24 tiles), `vpu` (60 instructions), `stu` (3 cases); stage 2: `chip` (8 programs on the chip top), `fpga` (3 programs on the 4-tile FPGA top through AXI); results in `results/cosim_units_stage1.md`, `results/cosim_units_stage2.md`, `results/cosim_units_stage3.md` (tasks 57, 68, 72, 75, D-017) |
| `xcry_core.v`, `xcry_tile.v`, `xcry_enc.py` | stage 2 (20i): tile core (multi-cycle RV32IM + F subset, Xcry decoder, TDs, CSRs, semaphore wait / signal, FENCE.ACC; task 68: BAR, SEM.SIGNAL.R, STU synchronous ops), tile with MX0, DMA, NIF, VPU, STU on 24 SRAM ports and 32 semaphores; machine-code encoder for RV + Xcry (xcrysim assembler output) |
| `xcry_chip.v`, `tb_chip.v` | stage 2 (20j): chip top, 6 x 4 tiles on three meshes, 8 LPDDR5X controller ports (stub or exposed), host bus (CVA6 / PCIe side); `FULL`, `MXM`, `PRESENT` choose which tiles carry units; task 68: barrier unit and remote semaphore sideband |
| `xcry_fpga_top.v`, `xcry_mc_axi.v`, `tb_fpga.v`, `fpga/` | stage 2 (20l): 4-tile V80 build (tiles 0, 1, 6, 7; MX0 on 0 and 1), controller port → AXI4 master bridge (task 72: 8 writes + 8 reads in flight), AXI4-Lite host registers; `fpga/build.tcl`, `v80_bd.tcl`, `xcry_v80.xdc`, `xcry_v80_wrap.v` (from `gen_wrap.py`) — not run in Vivado, see TASKS 71 and 73 |
| `xcry_k1link.v`, `tb_k1link.v` | 0.3.9 (task 80, D-018): K1-link controller prototype (isa/K1LINK.md): Ethernet II or raw framing on 512-bit AXI-Stream to a MAC, 16-B header, Go-Back-N (12-bit sequence numbers, replay buffer of 8 frames, cumulative ack in every frame, one NAK per gap, timeout replay), receive FIFO with commit / rollback. Testbench: two links through a lossy channel (bad FCS, lost frames, MAC stalls). No credits, e2e table or link training yet |
| `xcry_dft.v`, `xcry_mbist.v`, `tb_dft.v` | P-018 (DFT, `step2/P018_DFT.md`): JTAG TAP (IEEE 1149.1: IDCODE, BYPASS, DFT_CTRL, TILE_DIS, MBIST_STAT, MBIST_ADDR) in its own tck domain, `xcry_sync2` for every crossing; March C- MBIST per tile on SRAM port 24 (tile stopped only); tile disable from fuses or JTAG (tile held in reset, mesh ports sink); `test_mode`, `scan_en` for the DFT tool; testbench with and without an injected SRAM fault (`XCRY_SRAM_FAULT`) |
| `xcry_afifo.v`, `tb_afifo.v`, `formal/` | P-019 (clocking, `step2/P019_TAKTOVI.md`): asynchronous FIFO (Gray pointers through `xcry_sync2`), the only multi-bit crossing block; formal proof with yosys-smtbmc (`formal/run_afifo.py`: BMC 40, k-induction 16, cover, negative check; `results/formal_afifo.md`); simulation at three clock ratios; `xcry_chip.v` `MC_ASYNC = 1` puts the LPDDR5X controller ports on `mc_clk` through four FIFOs each (`XCRY_MC_ASYNC=1 python3 cosim_units.py chip`, `results/mc_async.md`) |
| `gen_decoder.py`, `xcry_dec.v`, `tb_dec.v` | task 86: `xcry_dec.v` is **generated** from `isa/xcry.yaml` (do not edit): legal bit of every custom-0..3 word by revision (`REV` = index in the `revisions` section) and the CSR `xcry_isa` value; `xcry_core.v` traps ILLEGAL on illegal words. After any change to the instruction table, extensions or revisions run `python3 gen_decoder.py`; `tests/test_decoder_gen.py` fails while the file is stale and sweeps the decoder against `isa_def` with `tb_dec.v` |
| `lint_cdc.py` | stage 2 (20m): Verilator lint, clock-domain check, Yosys latch check; results in `results/lint_cdc_20m.md` |
| `cosim.py` | runs the testbenches (Icarus Verilog) and the same sequences on xcrysim: check (FP8 / BF16), check_fp4, check_fp4k, check_drain, run_rtl_sram vs ref_sram |
| `synth_area.py` | Yosys + ASAP7 area of the PE variants, accumulator port and STU lane; results in `results/area_asap7.csv` |
| `xcry_rope.v`, `synth_rope.py` | task 85 (rev E, `REV = 1`): rotation engine of `DMA.ROPE` / `DMA.ROPE2` inside `xcry_dma.v` (line buffers for source, positions and cos / sin rows, `LANES` = 16 or 32 pairs per cycle with FP32 products and sums rounded to nearest as in xcrysim, output in chunks of `WB` = 64 or 128 bytes); `synth_rope.py` writes `results/area_rope.csv` (lane = sum of the task 43 FP32 units, rest = the unit with the FP32 modules as black boxes) |
| rev E in the other units | task 85: `xcry_core.v` decodes by `REV` (rev D traps ILLEGAL on VHIST, VCMPRS, STU.DSCALE, STU.GDN.V, DMA.ROPE / ROPE2; CSR `xcry_isa` 0x4 or 0x000F0004; since task 86 both come from the generated `xcry_dec.v`); `xcry_vpu.v` VHIST and VCMPRS, IEEE NaN in VCMPEQ / VCMPLT; `xcry_stu.v` STU.DSCALE and STU.GDN.V; `xcry_dma.v` row-index tables (layout bit1) for GATHER / SCATTER; `REV` passes from `xcry_chip.v` to the FULL tiles |
| `xcry_kvrot.v`, `synth_kvrot.py` | Q-027 / P-012: rotation lanes for the proposed Xcry_Zkvrot extension (RoPE in the DMA path), area only (not simulated, not in the tile); `synth_kvrot.py` runs Yosys in a temporary folder (works with YoWASP) and writes `results/area_kvrot.csv` |

    python3 gen_decoder.py      # task 86: regenerate xcry_dec.v after editing isa/xcry.yaml (--check: only compare)
    python3 cosim.py            # 64 x 64, ~2 minutes with iverilog
    XCRY_SIM=verilator python3 cosim_units.py mxu   # ~16 min Verilator build, then ~10 s per case
    python3 cosim_units.py noc                      # Icarus, a few minutes
    XCRY_SIM=verilator python3 cosim_units.py dma   # ~10 min build
    python3 cosim_units.py vpu                      # Icarus, seconds
    python3 cosim_units.py stu                      # Icarus, ~1.5 min
    iverilog -g2012 -o k1l tb_k1link.v xcry_k1link.v && vvp -n k1l   # task 80, seconds; prints PASS
    python3 cosim_units.py chip                     # Icarus, ~10 min (6 programs, xcrysim with 24 tiles)
    python3 cosim_units.py unit_e                   # task 85: VHIST / VCMPRS and STU.GDN.V against xcrysim rev E, ~3 min
    python3 cosim_units.py chip_e                   # task 85: rev E chip (ROPE, ROPE2, row indices, DSCALE) and traps, long
    python3 cosim_units.py rope_cyc                 # task 85: rotation engine cycles against equation (2), one tile (results/rope_cycles.md)
    python3 cosim_units.py rope_model               # task 85: RTL against equation (3), 21 cases (results/rope_model.md)
    python3 cosim_units.py rope_start               # task 85: start delay of the rotation engine, 6 cases (results/rope_start.md; several groups in flight: results/rope_groups.md)
    python3 synth_rope.py                           # task 85: area of the rotation engine, results/area_rope.csv
    python3 cosim_units.py fpga                     # Icarus, 4-tile FPGA top with AXI memory, slow (~1 h)
    python3 lint_cdc.py                             # Verilator lint + clocks + Yosys, a few minutes
    python3 synth_area.py results/area_asap7.csv
    python3 synth_kvrot.py                          # Q-027: Xcry_Zkvrot area, results/area_kvrot.csv
