#!/usr/bin/env bash
# CRYODYNE korak 1 - jedna skripta koja sve pokrece na iznajmljenom GPU serveru.
# Upotreba:   bash run_step1.sh            (sve)
#             bash run_step1.sh --no-e2e   (bez preuzimanja modela od 16 GB)
# Rezultat:   cryodyne_step1_results_<datum>.tar.gz  -> posalji tu arhivu nazad.
set -euo pipefail
cd "$(dirname "$0")"
LOG=step1_log.txt
exec > >(tee -a "$LOG") 2>&1
echo "=== CRYODYNE korak 1, pocetak: $(date -u) ==="

nvidia-smi || { echo "GRESKA: nema NVIDIA GPU-a ili drajvera."; exit 1; }

# 1. Python okruzenje (odvojeno od sistema)
python3 -m venv .venv
source .venv/bin/activate
pip install -q --upgrade pip wheel
pip install -q torch pyyaml "transformers>=4.56" accelerate einops datasets
# Optimizovani kerneli. Ako se neki ne instalira, merenje ide dalje i belezi 'nedostupno'.
# Ako nema gotovog paketa, mamba-ssm se prevodi iz izvora; to se ograničava na 30 min da ne bi trošilo iznajmljeno vreme.
MAX_JOBS=$(nproc) timeout 30m pip install -q causal-conv1d mamba-ssm --no-build-isolation \
  || echo "UPOZORENJE: mamba-ssm nije instaliran (ili prevođenje > 30 min) - Mamba-2 prefill se preskače"
pip install -q flash-linear-attention || echo "UPOZORENJE: flash-linear-attention nije instaliran"
python3 -c "import torch;print('torch',torch.__version__,'cuda',torch.version.cuda,torch.cuda.get_device_name(0))"

# 2. Merenje slojeva na stvarnim dimenzijama (ne preuzima tezine)
python3 bench_layers.py --workloads workloads.yaml --out results

# 2b. Preciznost rekurentnog stanja, sinteticki deo (Q-002; ne preuzima nista, nekoliko minuta)
python3 exponent_entropy.py --synthetic --out results || true
python3 state_precision.py --synthetic --out results \
  || echo "UPOZORENJE: sinteticko merenje preciznosti stanja nije uspelo - pogledaj log"

# 3. Ceo mali model + trag izvrsavanja za Chakra (preuzima ~16 GB sa Hugging Face-a)
if [[ "${1:-}" != "--no-e2e" ]]; then
  python3 e2e_small.py --model nvidia/Nemotron-H-8B-Base-8K --out results \
    || echo "UPOZORENJE: e2e merenje nije uspelo - pogledaj log"
  # 3a. Kodiranje eksponenata (Q-016, po uzoru na LEXI): KV FP8, stanje FP16, aktivacije BF16 (~5 min)
  timeout 20m python3 exponent_entropy.py --model nvidia/Nemotron-H-8B-Base-8K --tokens 4096 --out results \
    || echo "UPOZORENJE: merenje eksponenata nije uspelo - pogledaj log"
  # 3b. Preciznost stanja na pravom modelu (FP32 model ~32 GB; samo na GPU-u sa >= 40 GB)
  if python3 -c "import torch,sys;sys.exit(0 if torch.cuda.get_device_properties(0).total_memory>40e9 else 1)"; then
    timeout 45m python3 state_precision.py --model nvidia/Nemotron-H-8B-Base-8K --out results \
      || echo "UPOZORENJE: merenje preciznosti stanja na modelu nije uspelo (ili > 45 min) - pogledaj log"
  else
    echo "PRESKOCENO: preciznost stanja na modelu trazi GPU sa >= 40 GB"
  fi
fi

# 4. Pakovanje
nvidia-smi -q > results/nvidia_smi.txt
pip freeze > results/pip_freeze.txt
OUT="cryodyne_step1_results_$(date +%Y%m%d_%H%M).tar.gz"
tar czf "$OUT" results "$LOG"
echo "=== Gotovo: $OUT ($(du -h "$OUT" | cut -f1)). Preuzmi je i posalji nazad. ==="
