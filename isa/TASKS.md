# K1 / Xcry: remaining tasks after 0.3.4 (11 December 2026)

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
20. RTL: drain epilogue (OSM, NORM, scale), DMA and SRAM, then FPGA synthesis on the Alveo V80.
21. **Done:** spec PDF 0.3.2 (isa/pdf/build_v032.py, appendix B; results in isa/pdf/results_v032.json).

## New from 0.3.3 (11 December 2026)
22. **D-010 costs agents:** with the recurrent prefill factor measured at 3 passes (10.3 instead of 8.3) the D-48 Duo serves 136 agents at 8k instead of 144 (64k: 72, tools: 320, unchanged). Recover with task 24 or by sharing the inverse (task 23).
23. **Done 0.3.4:** layer −15 % (83,062 vs 97,738 cycles at 512 tokens; CHANGES_v0.3.4.md). Was: Split GDN head, share the inverse: on two tiles each tile now repeats K K^T and the inverse, so a head is only 26 % faster and the layer 6 % (95,039 vs 101,440 cycles at 512 tokens). Compute the inverse for alternate chunks on each tile and exchange Tb / Tbg over the NoC.
24. **DECIDED (D-011):** keep the FP8 + FP4 x2 PE (96.6 µm²) in the area model. Was: Area model: step2 uses 96.6 µm² per PE (FP8 + FP4 x2); the FP8 cell of D-010 synthesises to 75.2 µm², about −36 mm² per die. Update PHYS in step2/revd_22nm.py and the cost per agent (decision: which PE the model assumes).
25. **Advice given (not decided):** cap by workload, none by default. Fused prefill cap (swarm_sim pf_batch_tokens): 2,048 tokens per pass gives 152 agents at 8k but 264 instead of 320 with tools. Scheduler policy to choose per workload.
26. Accumulator storage needs a memory compiler quote (two-port, 2,048-bit wide, 64 deep): 19–36 mm² per die is a range, not a number.
27. **Done 0.3.4:** BANK_SKEW, conflicts −52 %, head −3.4 %. Was: Bank pass for the GDN prefill: 6,508 conflict cycles (+6 %) at 512 tokens; apply xcc/banks.py to gdn_prefill layouts.
28. FP4 at double rate in the ISA (follows D-011): the area model keeps a cell that multiplies FP4 twice as fast, but ISA 0.3.x says FP4 runs at the FP8 rate and the agent model uses k1_fp4x2 = False. Specify FP4 x FP4 at 2x (MX.MM with both operands FP4), simulate it, and rerun the agents with k1_fp4x2 = True.
29. Credit semaphore for the shared-inverse receive slots (task 23): safe in simulation by construction; RTL needs an explicit free signal from the partner.
30. Bank pass for the other kernels: attention prefill (1,252 conflict cycles), GQA and the split half head use the unskewed or untuned layouts.

## Need outside input (Uroš / partners)
7. SerDes IP for Samsung 14 nm: quote from the design service partner (item 22).
8. SerDes area next to LPDDR5X (Q-022): floorplan and synthesis (item 23).
9. Real quotes from 2–3 Korean DSPs (Semifive, Gaonchips, ADTechnology): not yet requested.

## Documents and business plan
10. Business plan v12 says the Duo card has 128 GB and serves about 136 agents at 8k; the model now gives 144 for a Duo with 256 GB. Check which memory size the Duo has and update the plan (EN, SR, RU).
11. D-48 Duo reaches 0.41× / 0.43× / 0.38× of the 2029 GPU (8k / 64k / tools); D-64 Duo 0.52×, D-96 Duo 0.77×, D-64 Quad 1.09×. Product decision: which chip size to aim for.
12. Serbian translation of the ISA spec, if needed (draft 0.2 was in Serbian).
