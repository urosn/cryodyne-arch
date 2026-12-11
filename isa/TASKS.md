# K1 / Xcry: remaining tasks after 0.3.2 (11 December 2026)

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
13. NoC width: DECIDED 11 Dec 2026 (D-009), links and controller ports 192 B/cycle. Open: router and wire area in the area model; rerun the agent model with the mesh model.
14. **BF16 in the array: DECIDED (D-010).** No BF16 in the cell; 16-bit operands as FP8 hi/lo in 3 passes (mx_16bit_passes: 3). Follow-up for 0.3.3: MX.ST residual mode and BF16 split on the VPU in the ISA, simulator and compiler.
15. **Accumulator storage in the area model**: 6 MB per chip (2 × 256 × 64 FP32 per array), ~10–20 mm², not counted yet.
16. Prefill batching across agents: MoE weights (1.6 GB per layer) dominate a 512-token prefill (90 % of 91 ms). Model the batch size in swarm_sim.
17. Split a GDN head over two tiles (rows of the state are independent): ~−30 % layer time on 24 tiles.
18. Attention: GQA with 8 query heads per K/V load (M = 512 rows per weight load), K/V streamed from LPDDR5X, longer contexts than SRAM holds.
19. Bank conflicts in the simulator timing (counter xcry_hpm7), not only in the compiler's cost model.
20. RTL: drain epilogue (OSM, NORM, scale), DMA and SRAM, then FPGA synthesis on the Alveo V80.
21. **Done:** spec PDF 0.3.2 (isa/pdf/build_v032.py, appendix B; results in isa/pdf/results_v032.json).

## Need outside input (Uroš / partners)
7. SerDes IP for Samsung 14 nm: quote from the design service partner (item 22).
8. SerDes area next to LPDDR5X (Q-022): floorplan and synthesis (item 23).
9. Real quotes from 2–3 Korean DSPs (Semifive, Gaonchips, ADTechnology): not yet requested.

## Documents and business plan
10. Business plan v12 says the Duo card has 128 GB and serves about 136 agents at 8k; the model now gives 144 for a Duo with 256 GB. Check which memory size the Duo has and update the plan (EN, SR, RU).
11. D-48 Duo reaches 0.41× / 0.43× / 0.38× of the 2029 GPU (8k / 64k / tools); D-64 Duo 0.52×, D-96 Duo 0.77×, D-64 Quad 1.09×. Product decision: which chip size to aim for.
12. Serbian translation of the ISA spec, if needed (draft 0.2 was in Serbian).
