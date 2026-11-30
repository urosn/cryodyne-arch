#!/usr/bin/env bash
# CRYODYNE korak 1c: roj agenata na GPU-u (vLLM). Pokretanje na iznajmljenoj masini:
#   bash run_agent_swarm.sh                 # podrazumevani model i tri scenarija
#   MODEL=<ime> MTP=0 bash run_agent_swarm.sh
# Trajanje (procena): instalacija 10-20 min, preuzimanje modela 10-30 min, merenje 1-2 h.
# Za RTX PRO 6000 (96 GB) Qwen3-Next 80B mora u FP8 ili 4 bita; BF16 (~160 GB) ne staje.
set -euo pipefail
cd "$(dirname "$0")"
MODEL="${MODEL:-Qwen/Qwen3-Next-80B-A3B-Instruct-FP8}"   # PROVERITI ime na Hugging Face na dan merenja
MTP="${MTP:-1}"; KV="${KV:-fp8}"; MAXLEN="${MAXLEN:-98304}"
STAMP="$(date +%Y-%m-%d)_$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1 | tr ' ' '_')"
OUT="results/${STAMP}_agent_swarm"; mkdir -p "$OUT"
pip install -q "vllm>=0.11" aiohttp transformers
nvidia-smi > "$OUT/nvidia-smi.txt"; pip freeze > "$OUT/pip-freeze.txt"

SPEC=()
if [ "$MTP" = "1" ]; then SPEC=(--speculative-config '{"method": "qwen3_next_mtp", "num_speculative_tokens": 3}'); fi
vllm serve "$MODEL" --enable-prefix-caching --kv-cache-dtype "$KV" --max-model-len "$MAXLEN" \
     --gpu-memory-utilization 0.92 "${SPEC[@]}" > "$OUT/server.log" 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' EXIT
for i in $(seq 1 180); do curl -sf localhost:8000/v1/models >/dev/null && break; sleep 10; done
curl -sf localhost:8000/v1/models >/dev/null || { echo "server nije krenuo, vidi $OUT/server.log"; exit 1; }

C="python3 agent_swarm_vllm.py --model $MODEL --out $OUT/agent_swarm.csv"
$C --tag 8k      --s0 8192  --new 2048 --ns 8,16,32,48,64,96,128,160,192,256
$C --tag 64k     --s0 65536 --new 2048 --ns 8,16,24,32,48,64,96,128
$C --tag 64k_own --s0 65536 --new 2048 --private-prefix --ns 4,8,16,24,32,48
$C --tag alati512 --s0 8192 --new 512 --ns 16,32,64,128,192,256,384
grep -iE "prefix cache hit|speculative|acceptance" "$OUT/server.log" | tail -20 > "$OUT/server_summary.txt" || true
tar czf "${OUT}.tar.gz" "$OUT" && echo "Posalji fajl: ${OUT}.tar.gz"
