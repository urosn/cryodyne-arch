# K1 / Xcry: remaining tasks after 0.3.8 (11 December 2026)

## Done in 0.3.1
- Decisions 1–3 recorded: STU W = 128, partitions with DMA windows, CVA6 controller.
- Chunked Gated DeltaNet prefill simulated, model updated (D-48 Duo 144 / 72 / 320 agents). PR 2 merged.

## Done in 0.3.2 (tasks 1–6, details in isa/CHANGES_v0.3.2.md, PR 3)
1. Prefill with two inversions on MX1 and a profile-guided schedule: 66 → 61 cycles/token (512 tokens), 58 at 1,024. Target 45 not reached: MX0 alone needs 48.
2. Whole GDN layer from LPDDR5X, 32 heads on 24 tiles: 73,846 cycles for 512 tokens, error 0.66 %.
3. Attention prefill, MoE measurement, whole Qwen3-Next layer, SRAM bank pass, MLIR (linalg) lowering.
4. Simulator: exceptions, watchdog, recovery, DMA windows, chip link, NoC / LPDDR contention model; 32 semaphores.
5. Area by synthesis (Yosys + ASAP7): BF16 in the cell +36 % PE area (~46 mm² per chip), STU W = 128 ~16.5 mm², accumulator ports 5.3 mm².
6. RTL of the MX array (64 × 64, drain port, accumulator tiles, BF16 two-pass), bit-exact against xcrysim in FP8.

## New from 0.3.2 (decisions and follow-ups)
13. **Done 0.3.3:** NoC width DECIDED (D-009); router area by synthesis 3.3–5.2 mm² (CHANGES_v0.3.3.md §2). Was: NoC width: DECIDED 11 Dec 2026 (D-009), links and controller ports 192 B/cycle. Open: router and wire area in the area model; rerun the agent model with the mesh model.
14. **Done 0.3.3:** MX.ST resid, VQRES, hi/lo GEMM in xcc (§1). **BF16 in the array: DECIDED (D-010).** No BF16 in the cell; 16-bit operands as FP8 hi/lo in 3 passes (mx_16bit_passes: 3). Follow-up for 0.3.3: MX.ST residual mode and BF16 split on the VPU in the ISA, simulator and compiler.
15. **Done 0.3.3 (estimate, see 26):** 19–36 mm² (§2). **Accumulator storage in the area model**: 6 MB per chip (2 × 256 × 64 FP32 per array), ~10–20 mm², not counted yet.
16. **Done 0.3.3:** 92 → 16 ms per agent with 16 agents per pass; swarm_sim already fuses; pf_batch_tokens added (§3). Was: Prefill batching across agents: MoE weights (1.6 GB per layer) dominate a 512-token prefill (90 % of 91 ms). Model the batch size in swarm_sim.
17. **Done 0.3.3:** −26 % per head, −6 % per layer (§4; follow-up 23). Was: Split a GDN head over two tiles (rows of the state are independent): ~−30 % layer time on 24 tiles.
18. **Done 0.3.3:** xcc/attn_gqa.py, K/V streamed, 32k context in 4.25 ms (§5). Was: Attention: GQA with 8 query heads per K/V load (M = 512 rows per weight load), K/V streamed from LPDDR5X, longer contexts than SRAM holds.
19. **Done 0.3.3:** bank_model on by default, xcry_hpm7 (§6). Was: Bank conflicts in the simulator timing (counter xcry_hpm7), not only in the compiler's cost model.
20. **RTL of the tile and chip.** Exists today: PE (xcry_pe.v), 64x64 array (xcry_mx.v), FP32 helper, router (xcry_router.v), co-simulation with xcrysim (cosim.py). Each subtask has three columns: (1) agent work on a prototype that passes co-simulation against xcrysim, (2) what needs Vivado and the Alveo V80, (3) product-level verification by a team (person-weeks, rough industry norm: verification 2–3x the design work).
    | Sub | Work | (1) Agent, prototype | (2) Vivado + V80 | (3) Product, person-weeks |
    |---|---|---|---|---|
    | 20a | **Done 0.3.6 (prototype):** rtl/xcry_drain.v. Drain epilogue in MX: scale, colscale, bias, act, OSM, NORM, mask, resid | ~3 h | — | ~8 |
    | 20b | **Done 0.3.7 (prototype):** rtl/xcry_mxu.v. MX control: LDW / SWAP double buffer, MMZ, acc0–7, pipelined MM, drain port | ~2 h | — | ~5 |
    | 20c | **Done 0.3.6 (prototype):** xcry_pe.v FP4X2. PE per D-010 / D-011: FP8 cell, FP4 x2, hi/lo passes | ~1.5 h | — | ~4 |
    | 20d | **Done 0.3.6 (prototype):** rtl/xcry_sram.v. SRAM: 32 banks, 64-byte interleave, arbitration, conflict counter hpm7 | ~2 h | map onto URAM / BRAM, ~2 days | ~6 (foundry memory compiler through the DSP) |
    | 20e | **Done 0.3.7 (prototype):** rtl/xcry_dma.v, xcry_nif.v. DMA engine: descriptors, GATHER / SCATTER, FP4 scale tables (8 windows: not yet, task 54) | ~3 h | — | ~8 |
    | 20f | **Done 0.3.7 (prototype):** rtl/xcry_noc.v. NoC: 6x4 mesh, multicast, ready / valid flow control, 192 B/cycle | ~2 h | — | ~6 |
    | 20g | **Done 0.3.7 (prototype):** rtl/xcry_vpu.v. VPU: 64 lanes, transcendentals, VQUANT, VQRES (VQUANT.MX4 of D-014 still to add) | ~4 h | — | ~10 |
    | 20h | **Done 0.3.7 (prototype):** rtl/xcry_stu.v. STU.GDN, W = 128 | ~3 h | — | ~10 |
    | 20i | **Done (prototype, stage 2):** rtl/xcry_core.v, xcry_tile.v, xcry_enc.py. Tile core: multi-cycle RV32IM + F subset with the Xcry decoder, TDs, CSRs, 32 semaphores; tile with MX0, DMA, NIF, VPU, STU on 22 SRAM ports (product core: tasks 68, 70) | ~3 h | — | ~12 |
    | 20j | **Done (prototype, stage 2):** rtl/xcry_chip.v. 6 x 4 tiles on three meshes, 8 LPDDR5X controller ports (behavioural stub or exposed), host bus for the CVA6 controller and PCIe (CVA6 itself is bought / open IP, not instantiated) | ~2 h | — | ~12 (IP integration) |
    | 20k | **Done (prototype, stage 2):** rtl/cosim_units.py chip. The same machine code on xcrysim and the RTL chip: core, matmul, GDN, attention, two tiles, random core program; results in rtl/results/cosim_units_stage2.md | ~2 h | — | ~40 (UVM, coverage, formal) |
    | 20l | **Done (scripts, not run in Vivado):** rtl/xcry_fpga_top.v, xcry_mc_axi.v, fpga/. 4 tiles (0, 1, 6, 7), 8 AXI4 memory ports, AXI4-Lite host; simulated against xcrysim (cosim_units.py fpga). Fit: tasks 71, 73 | ~2 h scripts | ~2–3 weeks, 1 engineer, Vivado licence + V80 | ~6 |
    | 20m | **Done (open tools):** rtl/lint_cdc.py, results/lint_cdc_20m.md. Verilator lint 0 errors, one clock domain (no CDC inside), Yosys maps without latches. DFT scan and the real library are for the DSP | ~1 h scripts (ASAP7 only) | — | ~12 |
    Total: (1) about 30.5 h of agent work for a prototype that runs in simulation; (2) about 3 weeks on the V80; (3) about 140 person-weeks, i.e. a team of 5–6 for 9–12 months to tape-out quality. The agent prototype is a starting point that shortens (3); it does not replace it.
21. **Done:** spec PDF 0.3.2 (isa/pdf/build_v032.py, appendix B; results in isa/pdf/results_v032.json).

## New from 0.3.3 (11 December 2026)
22. **Corrected 0.3.6 (task 35):** 8.75 was a latency ratio, not throughput; the measured factor is 11.9 at 512 tokens. **Done 0.3.5:** recurrent prefill factor 8.75 = 10.3 x 83,062 / 97,738 (0.3.4 layer with split + shared inverse); D-48 Duo 160 / 72 / 320 at FP8 (above the 144 before D-010), 208 / 88 / 384 with FP4 x2. Was: D-010 costs agents: with the recurrent prefill factor measured at 3 passes (10.3 instead of 8.3) the D-48 Duo serves 136 agents at 8k instead of 144 (64k: 72, tools: 320, unchanged). Recover with task 24 or by sharing the inverse (task 23).
23. **Done 0.3.4:** layer −15 % (83,062 vs 97,738 cycles at 512 tokens; CHANGES_v0.3.4.md). Was: Split GDN head, share the inverse: on two tiles each tile now repeats K K^T and the inverse, so a head is only 26 % faster and the layer 6 % (95,039 vs 101,440 cycles at 512 tokens). Compute the inverse for alternate chunks on each tile and exchange Tb / Tbg over the NoC.
24. **DECIDED (D-011):** keep the FP8 + FP4 x2 PE (96.6 µm²) in the area model. Was: Area model: step2 uses 96.6 µm² per PE (FP8 + FP4 x2); the FP8 cell of D-010 synthesises to 75.2 µm², about −36 mm² per die. Update PHYS in step2/revd_22nm.py and the cost per agent (decision: which PE the model assumes).
25. **Done 0.3.5 (D-012):** adaptive cap: 2,048 tokens only when a round prefill is long or the last step was slow; best of both fixed policies (D-48 Duo 152 / 72 / 320 at factor 10.3). Was: Advice given (not decided): cap by workload, none by default. Fused prefill cap (swarm_sim pf_batch_tokens): 2,048 tokens per pass gives 152 agents at 8k but 264 instead of 320 with tools. Scheduler policy to choose per workload.
26. Accumulator storage needs a memory compiler quote (two-port, 2,048-bit wide, 64 deep): 19–36 mm² per die is a range, not a number.
27. **Done 0.3.4:** BANK_SKEW, conflicts −52 %, head −3.4 %. Was: Bank pass for the GDN prefill: 6,508 conflict cycles (+6 %) at 512 tokens; apply xcc/banks.py to gdn_prefill layouts.
28. **Done 0.3.5:** mx_fp4_x2: FP4 weight block 128 x 64 in 64 cycles, MX.MM K <= 128 when both operands are FP4, same M + 127 cycles; test_v035.py; agent model k1_fp4x2 = True in BASE. Was: FP4 at double rate in the ISA (follows D-011): the area model keeps a cell that multiplies FP4 twice as fast, but ISA 0.3.x says FP4 runs at the FP8 rate and the agent model uses k1_fp4x2 = False. Specify FP4 x FP4 at 2x (MX.MM with both operands FP4), simulate it, and rerun the agents with k1_fp4x2 = True.
29. **Done 0.3.5:** S_CR = sem12 (S_E merged into S_WN), the receiver returns a 64-byte NOC.SEND credit per partner chunk, the sender waits before reusing RX[c % 8]; cost +0.07 % on the half head. Was: Credit semaphore for the shared-inverse receive slots (task 23): safe in simulation by construction; RTL needs an explicit free signal from the partner.
30. **Done 0.3.5:** xcc/banks.tune_skew for any kernel; conflicts at 512 tokens: attention −16 %, GQA −15 %, half head −50 %; cycles −0.1 to −0.5 %. Was: Bank pass for the other kernels: attention prefill (1,252 conflict cycles), GQA and the split half head use the unskewed or untuned layouts.
31. **Compiler (xcc) from PyTorch to Xcry**, today a set of separate kernel generators. Estimates are agent working time for a prototype that runs on xcrysim, not a product.
    - 31a. Front end: PyTorch (torch.export) to MLIR linalg, through IREE / torch-mlir bindings (~2 h).
    - 31b. Graph partitioning and tiling over the 24 tiles; choose a kernel per operation: GEMM, attention, GDN, MoE (~2 h).
    - 31c. Memory planning: SRAM per tile, LPDDR5X layout, bank pass from task 30 for every buffer (~1.5 h).
    - 31d. Common scheduler: DMA prefetch, double buffering, semaphore assignment (today repeated in every generator) (~2 h).
    - 31e. Kernel library behind one interface with a cost model: gemm, attn_gqa, gdn_prefill, hilo, MoE expert (~1.5 h).
    - 31f. Precision pass: FP8 / FP4 quantisation, BF16 hi/lo (D-010), scale calibration (~1 h).
    - 31g. Code emission: binary per tile, program package for the host runtime (BAR0) (~1 h).
    - 31h. End-to-end test: one Qwen3-Next layer from PyTorch to xcrysim, compared with PyTorch (~1.5 h).
    - 31i. Autotuning loop: profile-guided merge, bank skews, priorities, for every kernel (~1 h).
    Total about 13.5 h of agent work. That is a prototype that compiles one Qwen3-Next layer from PyTorch to xcrysim. A product compiler (many models, dynamic shapes, robustness, performance, PyTorch plugin and runtime) needs a team of 4–6 for 9–12 months; the prototype shortens that, it does not replace it.

## New from 0.3.5 (11 December 2026)
32. **FP4 activations need an accuracy check (since D-014: MXFP4, blocks of 32 with power-of-two scales, not NVFP4).** BASE now has k1_fp4x2 = True (same assumption as the GPU). It holds only if Qwen3-Next GEMM activations quantise to NVFP4 / MXFP4 without a real quality loss. Measure perplexity and agent task scores with FP4 activations; without them the D-48 Duo is 152 / 72 / 320 instead of 200–208 / 88 / 384 (0.3.6, measured recurrent factor).
33. **Mixed FP4 weights x FP8 activations (W4A8) runs at the FP8 rate.** It is the common inference format. A cell that does FP4 x FP8 at 2x would cost area; decide only after task 32.
34. **Done 0.3.6:** row padding PAD = 64 bytes on K/V, Q and O rows, skews retuned; conflict cycles 158,136 → 101,160 (−36 % against no skew, −24 % against the 0.3.5 skew), cycles −1.3 %. About 7 % of cycles are still conflicts, spread over many unit pairs (task 40). Was: **GQA bank conflicts remain about 9 % of cycles** (133,780 of 1.456 M at 512 tokens, 2,048 context) after the skew pass. The K/V ring needs row-stride padding (banks.assign has it), not only skews.
35. **Done 0.3.6:** measured on a streamed head as throughput (8 heads on 4 tiles): 13.7 / 11.9 / 11.0 at 256 / 512 / 1,024 tokens, fit 10.16 + 906 / T in swarm_sim (k1_rec_pf_fit). 8.75 was a latency ratio: split + shared inverse shortens one layer but costs more tile-cycles per head (63k vs 43k), so it does not help when agents fill the chip. Was: **The recurrent prefill factor 8.75 is scaled, not measured.** Measure it directly from the agent prefill shape (many short rounds), with split heads and the shared inverse, to replace the ratio.
36. **Done:** spec PDF 0.3.5 in English (isa/pdf/build_v035.py) and in Serbian (build_v035_sr.py, task 12, decided by Uroš 11 December 2026).

37. **C2C interconnect between chips (Duo, Quad).** Same three columns as 20 and 31: (1) agent prototype, (2) tools and hardware, (3) product, person-weeks. A test chip needs one C2C port; Duo and Quad need the three x8 32G ports of the interconnect report.
    | Sub | Work | (1) Agent, prototype | (2) Tools + hardware | (3) Product, person-weeks |
    |---|---|---|---|---|
    | 37a | Link controller and protocol: packets, credits, replay on error (CRC + retry), remote-chip addressing in the ISA (chip id in NOC.* addresses, CHIP_TILE_BASE in xcrysim). Must match the chip top of 20j. | ~3 h (RTL + xcrysim model + test) | FPGA loopback on two V80 over QSFP, ~1 week | ~12 |
    | 37b | Board design for Duo and Quad: traces, connectors, signal integrity of 32G lanes; from the SerDes vendor's reference design | ~1 h (link budget, lane map) | board engineer, SI simulation (HyperLynx / ADS), ~6–8 weeks | ~10 |
    | 37c | SerDes PHY: bought IP, not designed here. Quote and area are outside items 7 and 8. | — | — | integration is in 37a / 20j |
    Total: (1) about 4 h; (2) about 2 months of a board engineer plus a V80 pair; (3) about 22 person-weeks after the PHY is chosen.

## New from 0.3.6 (11 December 2026)
38. **DECIDED (D-013) and done in 0.3.6:** FP4 weights for MX.LDW in layout T (N x K), scale blocks along K; xcrysim, tests and the RTL cell FP4X2 = 2 (bit-exact against xcrysim). Was: **FP4 weight scale blocks should run along K. DECISION.** The 0.3.5 memory layout puts the FP4 block scales of a weight block along N (rows of 64 outputs), so the two weights of a cell have two scales. The RTL cell with that layout synthesises to 140.0 µm² (ASAP7), +45 % over the 96.6 µm² of the area model (D-011), about +73 mm² per D-48 die at 22 nm (196,608 PEs). With scale blocks along K (the OCP MX convention, weights stored N x K as in PyTorch), both weights of a cell share one scale and the cell is 96.8 µm², as the model assumes. Change: FP4 weights in N x K layout (MX.LDW with the transposed layout for FP4), xcrysim and xcc to follow. Recommended.
39. **DECIDED (D-014), done 0.3.7:** NVFP4 cell 145–155 µm² (+50–60 %), so 2x only for MXFP4; VQUANT.MX4 added; NVFP4 at the FP8 rate in xcrysim. Was: **NVFP4 at 2x in the cell.** The RTL does MXFP4 (power-of-two E8M0 scales, a shift). NVFP4 scales are E4M3, so the cell would multiply scale mantissas as well: more area, not synthesised. VQUANT.NV4 writes NVFP4 activations, so either add VQUANT.MX4 and run MXFP4 at 2x, or synthesise the NVFP4 cell and decide. Depends on task 32 (accuracy) and 38.
40. **Done 0.3.7:** bank_arb = cycle in xcrysim (round robin per bank as in RTL): on 200 random stream sets total stall +3 % against RTL (old model −19 %), absolute error 430 vs 822 cycles; lockstep and one-bank cases exact. Skews retuned for GDN, half head, attention, GQA. Was: **The xcrysim bank model is off in both directions.** Against the cycle model of rtl/xcry_sram.v (round robin per bank, bit-exact with cosim.ref_sram): two streams in lockstep on the same bank sequence cost 1 stall cycle in RTL (the second stream shifts by one cycle and stays clear), xcrysim charges 64; four ports on different strides cost 15 cycles in RTL, xcrysim 6. The bank tuning of tasks 27, 30 and 34 used the xcrysim model, so its gains are estimates. Replace _bank_stall with the per-cycle arbitration of the RTL, then retune BANK_SKEW and PAD (~1.5 h).
41. **Done 0.3.7:** xcry_hpm7 = cycles a unit waits for a bank, summed over units (port-cycles), in xcry.yaml. Was: **hpm7 definition.** The RTL counts stalled port-cycles (two streams on one bank: 127); xcrysim counts extra cycles of the later order (64). The spec should say which; port-cycles show which unit waits.
42. **Done 0.3.7:** streamed GDN heads keep K, Q, V, g, beta and O in a ring of 8 chunks (gdn_prefill.RING); T = 2,048 runs, error 0.63 %; factor remeasured 256–2,048. Was: the GDN head layout (task 35 measurement; 0.3.6 said GQA by mistake) overflowed SRAM at T = 2,048 (address 0x300300).
43. **Done 0.3.7 (area):** units by synthesis (ASAP7): FP32 multiply 273 µm², add 121, exp 372, convert 42; reciprocal estimated 1,335 (4 multiply + 2 add; its synthesis did not finish in 25 min). A lane with every unit is ~5,350 µm², ~141 mm² per D-48 die at 22 nm; see task 45. The pipeline itself goes to the RTL thread (20b). Was: **Drain epilogue pipeline.** rtl/xcry_drain.v is one combinational row with one register: about 30 FP32 operations deep for GELU or softmax. The product needs a pipeline of ~10–20 stages (xcrysim mx_drain_latency) and a shared exp / reciprocal unit; the area of 64 lanes is not synthesised yet (~1.5 h).
44. **Agent search stopped at the first failure (fixed in 0.3.6).** swarm_sim.max_ok took the largest passing count, so past the memory limit, where few agents finish, a p95 dip could pass (D-64 Quad 64k showed 704 instead of 280). Now the first failure ends each criterion.

## New from 0.3.7 (11 December 2026)
45. **DECIDED (D-015), done 0.3.7:** basic lane per column (BF16 multipliers) + exp / 1/x shared by 16 lanes per array; ~40 mm² per D-48 die, now in the area model (epi). Was: **Drain epilogue area. DECISION.** The epilogue of 0.3.x (scale, bias, colscale, row scale, convert, resid, plus online softmax, NORM, SiLU, GELU per lane) is ~141 mm² per D-48 die at 22 nm with every unit in all 3,072 lanes; the area model counts 41 mm² for all tile logic besides the arrays (tile_overhead 0.25). Options: (a) basic lane (scale, bias, colscale, row scale, convert, resid: ~30 mm²) plus exp / reciprocal shared by 16 lanes per array, 4 cycles per row only for softmax and activation rows (~28 mm²): ~58 mm²; (b) basic lane only, softmax and activations on the VPU (~30 mm², VPU load grows); (c) BF16-precision multipliers in the epilogue (outputs are FP8 / BF16), roughly half the multiplier area. Recommended: (a) with (c), then put the result in the area model.
46. **Done 0.3.8:** xcc/fp4.py (nv4_to_mx4, pack_weight for N x K). Weight error on a Gaussian tensor with outlier channels: NVFP4 9.9 %, MXFP4 from BF16 14.2 %, NVFP4 converted to MXFP4 15.8 % (task 65). Was: **xcc: NVFP4 → MXFP4 conversion pass (follows D-014).** Weights converted offline, activations through VQUANT.MX4; part of 31f (~0.5 h).
48. **Done 0.3.8:** epi_shared_cycles in xcrysim. 4 cycles per slow row: attention prefill +17 %, GQA +16 %, GDN 0, GEMM with SiLU −4 % utilisation at K = 2,048 (−16 % at K = 256); agents D-48 Duo 192 / 80 / 384, D-64 Duo 256 / 112 / 544. 2 cycles: attention +5 %, D-48 unchanged. Lane count: task 66. Was: **Epilogue timing of D-015 in xcrysim and RTL.** Rows with rowop 1/2 or act 1/2 take 4 cycles in the drain (16 shared lanes); xcrysim MX.ST still charges 1 per row. Add it, rerun attention and GDN, and give it to the RTL thread for 20a / 20b (~1 h).
47. **Done 0.3.8 (analysis):** on 300 random stream sets the per-cycle model is unbiased (2,058 vs 2,053 stall cycles, mean error +0.02), p95 |error| 9 cycles, max 46, correlation 0.84 with the RTL. Kept as is; the tile RTL (20b) replaces it as reference. Was: **Bank model residual.** The per-cycle model gives existing orders priority and charges an overtaken cycle to the new order; per-case error is still up to ±10 cycles on random streams. Good enough for tuning; the RTL of the tile (20b) will be the reference.

## New from 0.3.8 (11 December 2026)
65. **MXFP4 weights lose accuracy against NVFP4.** On a Gaussian weight tensor with outlier channels the relative error is 14.2 % for MXFP4 (from BF16) against 9.9 % for NVFP4; converting an NVFP4 checkpoint gives 15.8 %. Prefer BF16 checkpoints as the source. Task 32 must measure the model with MXFP4 weights and activations; if the loss is too large, revisit D-014 (an NVFP4 cell is +50–60 % PE area).
66. **DECIDED (D-016), done 0.3.8:** 32 shared lanes, 2 cycles per slow row, ~67 mm² per D-48 die; k1_attn_eff 0.80 → 0.76. Was: **Shared exp / 1/x lanes per array (D-015). DECISION.** 16 lanes (4 cycles per slow row, ~40 mm²) or 32 lanes (2 cycles, ~67 mm² per D-48 die). See task 48 for the cost in time and agents.
67. **Done (PDF version 2):** 22 nm reference 0.62 / 0.68 / 0.73× the GPU per watt (D-48 Duo / D-64 Duo / D-64 Quad; version 1: 0.52–0.59), 14 nm at 0.9 GHz 1.08 / 1.24 / 1.37×, C2 1.27–1.63×, C5 1.66–1.72×; against a GPU capped at 300 W still below parity (best 0.93×). Without FP4 at 2× −10 to −14 % per watt, −17 to −20 % agents. 14 nm die 262 / 327 mm² with the D-016 epilogue. Was: **Redo the 14 nm per-watt analysis (PR 8, step2/node14_levers.py) with the 0.3.7 / 0.3.8 numbers.** It fixes the recurrent factor at 10.3 (D-010, 0.3.3) and has no epilogue area; rerun with factor fit 10.07 + 966 / T, epi of D-016 and k1_attn_eff 0.76.

## New from the RTL prototype, stage 1 (20b, 20e–20h; 11 December 2026)
Co-simulation of every unit against xcrysim: rtl/cosim_units.py, results in rtl/results/cosim_units_stage1.md. Numbers 50–64 follow the 0.3.7 list (45–48); 49 is left free.

50. **FP32 output of MX.ST is 4 lines per row.** One drain port of 64 B writes a 64-wide FP32 row in 4 cycles; xcrysim charges M cycles per ST. FP8 / BF16 outputs fit (1 / 2 lines). Either a 256-B drain port (4 SRAM ports) or charge 4 cycles per FP32 row in xcrysim (~0.5 h).
51. **FP4 weights in layout T need a transpose.** MX.LDW of MXFP4 N x K (D-013) arrives as rows of K; the array loads columns. The prototype uses a 64 x 64 transpose buffer: ~133 cycles per LDW instead of 64. Alternative: load weights horizontally (a weight chain along rows), no buffer. Decide before the product RTL (~1 h study).
52. **SWAP as a token and skewed LDW are needed for xcrysim's timing.** Without them a SWAP waits for the array to drain. With them the array needs per-column delay lines (~46k flip-flops per 64 x 64 array, ~0.2 mm² per array at 22 nm). Put in the area model.
53. **MX.MM operand rules.** RTL needs both operands of the same kind (FP8 with FP8, MXFP4 with MXFP4); xcrysim accepts BF16 and mixed. Prototype rules to state in the spec: an MX row inside one 64-B line, stat stride 16 B, OSM needs cols = 64 (the drain has no lane enable; same for xcry_drain_pipe.v).
54. **DMA windows and conversion.** The prototype DMA does not convert types (same dt and layout on both sides, else trap), keeps GATHER / SCATTER tables in local SRAM (≤ 256 entries) and has no 8 windows yet. xcrysim converts on copy: say in the spec which side converts, or drop conversion from DMA (~1 h).
55. **LPDDR5X reads run at half the xcrysim rate.** 24 tiles each reading 16 KB: RTL 658 cycles, xcrysim 358 (data equal). The 256-B controller granule is cut into flits of 192 + 64 B, so a read flit carries 128 B on average, and XY routing sends all north-controller data along row 0 first. Options: 256-B flits (data mesh W = 2,048), 192-B or 384-B granules, YX routing for edge-injected flits. Measure in RTL, then put the chosen one in xcrysim (~2 h).
56. **xcrysim mesh model (noc_model = mesh) lacks the ejection port and multicast trees.** Hot spot: RTL 740 cycles, xcrysim 404; NOC.MCAST to 24 tiles: RTL 274, xcrysim 5,152 (it sends one copy per target). Model the ejection port and the multicast tree (~1 h).
57. **ZERO is one row per cycle** (256 cycles per acc tile in RTL, 1 in xcrysim). Either a clear bit per row (one cycle) or charge it in xcrysim.
58. **VREDSUM order.** The RTL reproduces numpy's pairwise order (8 partial sums, then a fixed tree) bit for bit. The spec says only "fixed tree order": write the order down.
59. **GELU at large |x| (fixed).** xcry_drain.v overflowed exp for x below about −88 (saturated FP8 to 448) and gave +0 where xcrysim gives −0; fixed. VGELU of the VPU uses x·sigmoid(2u); xcrysim's tanh form rounds 1 + tanh to 0 earlier, so very negative inputs differ in the last bits (absolute error ≤ 2e-6).
60. **VPU latency.** The prototype takes 2 cycles for a 1-cycle op (decode + execute) and VLD / VST of 64 FP32 elements 4–5 cycles (xcrysim 2); all lanes are combinational in one cycle. The product VPU needs pipelined transcendentals (xcrysim charges 4) and a register-file write port plan.
61. **DRAM address hashing.** The controller of a granule is offset[10:8] (8 x 256 B interleave), as xcrysim. Contiguous 2-KB blocks touch all 8 controllers; strided rows of 2 KB hit one. Consider an XOR hash of higher bits (~0.5 h in xcrysim).
62. **NoC acknowledgements.** The DMA completes on acknowledgements from the destination (a third, 8-bit mesh) so the semaphore comes after the data is visible. xcrysim assumes completion at the last byte sent. The difference is a few cycles per order; state it in the spec.
63. **STU.GDN overlap.** The prototype reads g, k, v, q of a token and writes o after the 3 dv cycles of arithmetic, and loads / stores S row by row (2 SRAM ports): T = 8 at 128 x 128 is 4,131 cycles against xcrysim's 3,088. Prefetch the next token during the rows and overlap the S load with the first token (~1 h). The prototype also has 5 multipliers per lane (W = 128 lanes x 5), the product should share them over the 3 cycles of a row (128 multipliers + 2 adder trees, as the W = 128 decision).
64. **FP16 state.** S of STU.GDN is FP16 in the examples: values below 6.1e-5 are FP16 subnormals and must round as numpy (fixed in the RTL during co-simulation). Check that the ISA text says FP16 with subnormals, not flush to zero.

## New from the RTL prototype, stage 2 (20i–20m; 11 December 2026)
Results in rtl/results/cosim_units_stage2.md and rtl/results/lint_cdc_20m.md. Numbers 68 onward (65–67 are 0.3.8).

68. **Core ops not in the prototype.** SEM.SIGNAL.R, BAR and the synchronous STU ops (STU.LD / ST / SCALE / RANK1 / DELTA / QRY) trap ILLEGAL in rtl/xcry_core.v. BAR and SIGNAL.R need a chip-level barrier / remote semaphore message on the request mesh (~1.5 h); the STU ops need the STU's register interface (~1 h).
69. **tileid CSR.** The RTL returns tile | NTILES << 8, xcrysim returns the tile number only. Pick one in the spec (recommended: with NTILES, so code does not hard-wire 24) and align xcrysim (~0.2 h).
70. **Core speed.** The prototype core is multi-cycle: ~2.4 cycles per instruction (random program: RTL 1,266 cycles, xcrysim 521). The chip examples are slower than xcrysim mostly for this reason (matmul 1.30×, GDN 1.36×, attention 1.92×, xcrysim with D-016). The product core needs a pipeline (CV32E40P / CVE2 class) with the Xcry decoder in its decode stage, or xcrysim should charge ~2 cycles per scalar instruction for a small core.
71. **FPGA fit (V80).** One 64 x 64 MX array maps to ~0.8 M LUTs (Yosys xcup mapping: ~195 LUTs + 80 flip-flops per PE, FP8 + MXFP4 x2); the XCV80 has 2.6 M LUTs. The 4-tile build therefore has MX0 on tiles 0 and 1 only (MXM). For 4 arrays: put the FP8 products on DSP58 (10,848 on the XCV80), or a 32 x 32 array mode for the FPGA (changes timing, not the ISA). Decide before the V80 work (~0.5 h study).
72. **AXI bridge throughput.** rtl/xcry_mc_axi.v keeps one AXI transaction per controller port in flight (write, then response; read, then data). HBM needs many outstanding transactions with IDs to come near 192 B/cycle per port; add 8–16 outstanding per port before measuring bandwidth on the V80 (~1 h).
73. **Vivado run.** fpga/build.tcl, v80_bd.tcl, xcry_v80.xdc are written but not run (no Vivado here). Names of the AVED shell cells (CIPS, AXI master on the PCIe BAR, HBM NoC) are parameters to check; first run the out-of-context synthesis for utilisation and timing at 100 MHz.
74. **Attention output 7 BF16 ulp.** In attn_decode_v03 the RTL and xcrysim agree to 1 ulp except OUT (up to 7 BF16 ulp, 58 bytes) and STAT (~1.6e-5): the exp approximations differ by ~1e-5 and that moves the FP8 rounding of P. Either make the RTL exp table identical to xcrysim's model or accept and state a tolerance for P in FP8.
75. **D-016 in the RTL drain.** rtl/xcry_drain.v computes a whole row in one cycle; D-016 shares exp and 1/x over 32 lanes (2 cycles per slow row). Add the sharing to the drain (with task 43's pipeline) and rerun the MXU co-simulation with epi_shared_cycles 2 (~1.5 h).
76. **FP8 weights in layout T.** Like task 51 for FP4: MX.LDW of FP8 weights stored N x K goes through the transpose buffer in the prototype (now supported, ~2x LDW time). The compiler should store FP8 weights K x N where it can.

## Time estimates for the open items (11 December 2026)
| Item | Work | Estimate |
|---|---|---|
| 22, 25, 28, 29, 30 | done in 0.3.5 | — |
| 37 | C2C, 37a–37c: agent prototype; board ~2 months; product ~22 person-weeks | ~4 h + outside |
| 34, 35, 38, 20a, 20c, 20d, 44 | done in 0.3.6 | — |
| 39–43 | done in 0.3.7 | — |
| 45 | done (D-015) | — |
| 46, 47, 48 | done in 0.3.8 | — |
| 67 | done (per-watt PDF version 2) | — |
| 32 | FP4 activation accuracy: needs a GPU run of Qwen3-Next with NVFP4 activations (outside this container) | ~2 h + GPU |
| 31 | Compiler, 31a–31i: agent prototype; product 4–6 people, 9–12 months | ~13.5 h |
| 20 | RTL prototype done (20a–20m); V80 bring-up ~3 weeks; product ~140 person-weeks | outside |
| 68–76 | RTL stage 2 findings: core ops, tileid, core pipeline, FPGA fit, AXI bridge, Vivado run, exp tolerance, D-016 drain, FP8 layout T | ~6 h + Vivado |
| 50–64 | RTL stage 1 findings: spec text, xcrysim models, two design studies (51, 55) | ~7 h |
| 12 | Serbian translation of the spec | ~2 h |
| 10 | Business plan: Duo memory size and agent count (EN, SR, RU) | ~1 h |
| 26, 7, 8, 9, 11 | Need outside input or a product decision | — |

## Need outside input (Uroš / partners)
7. SerDes IP for Samsung 14 nm: quote from the design service partner (item 22). Needed for task 37.
8. SerDes area next to LPDDR5X (Q-022): floorplan and synthesis (item 23). Needed for task 37.
9. Real quotes from 2–3 Korean DSPs (Semifive, Gaonchips, ADTechnology): not yet requested.

## Documents and business plan
10. Business plan v12 says the Duo card has 128 GB and serves about 136 agents at 8k; the model now gives 144 for a Duo with 256 GB. Check which memory size the Duo has and update the plan (EN, SR, RU).
11. D-48 Duo reaches 0.41× / 0.43× / 0.38× of the 2029 GPU (8k / 64k / tools); D-64 Duo 0.52×, D-96 Duo 0.77×, D-64 Quad 1.09×. Product decision: which chip size to aim for.
12. **Done 0.3.5:** Serbian translation of the ISA spec (CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.5_SR.pdf, isa/pdf/build_v035_sr.py).
