# TCO po agentu: hibrid prema transformeru (12. dec 2026, TASKS 82)

`CRYODYNE_K1_TCO_po_agentu.pdf`: CAPEX, OPEX i 3-godišnji TCO po agentu, TTFT, tok/s, tok/J i mJ po tokenu za
K1 na 14 nm (D-48 Duo, D-64 Duo, D-64 Quad, C2, C5 D-96), GPU iz 2029 (600 W i Max-Q 300 W), FuriosaAI RNGD (2 kartice)
i Positron Asimov, za Qwen3-Next (hibrid) i isti model sa svim slojevima pune atencije (transformer).

- Model: `cd step2 && python3 agent_tco.py` (18 simulacija, ~10 min na 4 jezgra prvi put; keš
  `results/agent_tco_agents.json`, tabele `results/agent_tco.csv` i `results/agent_tco_sens.csv`).
- PDF: `CRYODYNE_FONTS=<Inter dir> python3 docs/agent_tco/build.py`.

Izvori za konkurente:
- FuriosaAI RNGD: https://furiosa.ai/rngd ; https://gpusmith.com/hardware/gpus/furiosaai-rngd (512 TF FP8, 48 GB HBM3
  1,5 TB/s, 256 MB SRAM, 180 W; cena ~10.000 USD neformalno sa Hot Chips 2024, nije zvanična).
- Positron Asimov: https://www.theregister.com/2026/02/04/positron_hbm_no_need/ ; https://positron.ai/asimov
  (niz 512×512 na 2 GHz, 864 GB LPDDR5X ~3 TB/s, 400 W po čipu; TFLOPS i cena nisu objavljeni).
