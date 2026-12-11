# Performance per watt: 14 nm and the levers (11 Dec 2026)

`CRYODYNE_K1_perf_per_watt.pdf`: D-48 Duo, D-64 Duo and D-64 Quad on Samsung 14 nm, every lever that could
restore a lead in agents per watt over the 2029 GPU, a check of the GPU assumptions (price, Max-Q 300 W) and
combined scenarios C1-C5.

- Model: `cd step2 && python3 node14_levers.py` (36 swarm runs, ~20 min on 4 cores the first time;
  cache in `results/node14_agents.json`, table in `results/node14_levers.csv`).
- New swarm_sim options: `k1_sparse`, `gpu_sparse`, `sparse_wbytes` (2:4 weight sparsity); defaults change nothing.
- PDF: `CRYODYNE_FONTS=<Inter dir> python3 docs/perf_per_watt/build.py` (uses `isa/pdf/swiss.py`).
