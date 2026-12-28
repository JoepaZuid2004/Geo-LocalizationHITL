#!/bin/bash
# Start the AI reviewer (Gemma 4 12B) on the rented A40, after rented_gpu_setup.sh.
#
#   bash rented_gpu_serve.sh
#
# vLLM listens on 127.0.0.1 only, so it cannot be reached from the internet. The laptop
# reaches it through an SSH tunnel and sees it as http://127.0.0.1:8000, a local address,
# as the reviewer client requires.

set -euo pipefail

MODEL_DIR="$HOME/models/gemma-4-12B-it"
VENV="$HOME/envs/vllm-env"
SERVED_NAME="reviewer"
PORT=8000
LOG="$HOME/vllm_server.log"

# Nothing may leave the server: Hugging Face offline, no vLLM usage statistics.
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1

if curl -sf "http://127.0.0.1:$PORT/health" > /dev/null; then
    echo "The reviewer is already running."
    exit 0
fi

source "$VENV/bin/activate"

# The same settings as jobs/reviewer_smoke.sbatch on the HPC (prefix caching off for
# identical repeated answers). nohup keeps the server running after you log out.
nohup vllm serve "$MODEL_DIR" \
    --served-model-name "$SERVED_NAME" \
    --host 127.0.0.1 \
    --port "$PORT" \
    --max-model-len 16384 \
    --gpu-memory-utilization 0.90 \
    --seed 0 \
    --no-enable-prefix-caching \
    --limit-mm-per-prompt '{"image": 1, "audio": 0}' \
    > "$LOG" 2>&1 &
SERVER_PID=$!

echo "Starting the reviewer (usually 2-5 min)..."
for _ in $(seq 1 180); do
    if curl -sf "http://127.0.0.1:$PORT/health" > /dev/null; then
        echo "Reviewer ready on port $PORT."
        echo "GPU: $(nvidia-smi --query-gpu=name --format=csv,noheader)"
        echo "Now open the SSH tunnel on the laptop."
        exit 0
    fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        echo "The server stopped; see the end of $LOG:"
        tail -20 "$LOG"
        exit 1
    fi
    sleep 5
done
echo "Not ready after 15 min; see $LOG"
exit 1
