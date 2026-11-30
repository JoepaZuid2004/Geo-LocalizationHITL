#!/bin/bash
# Smoke test: start GLOBE on one GPU, send one image, save the answer, stop.
#
# Run from the repo root on the head node:
#   sbatch jobs/globe_smoke.sbatch /path/to/image.jpg
# Before the first run, create the log folder once:
#   mkdir -p ~/globe_runs/logs
#
#SBATCH --job-name=globe_smoke
#SBATCH --partition=itc-gpu,main-gpu
#SBATCH --gres=gpu:1
# Turing-generation nodes: no native BF16 (ctit084, ctit085) or only 8 GB VRAM (ctit088).
#SBATCH --exclude=ctit084,ctit085,ctit088
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=00:30:00
#SBATCH --output=/home/%u/globe_runs/logs/smoke_%j.out

# Stop at the first error, on unset variables, and on errors inside pipes.
set -euo pipefail

IMAGE="$1"
REPO="$SLURM_SUBMIT_DIR"
MODEL_DIR="$HOME/models/GLOBE-Qwen2.5VL-7B"
VENV="$HOME/envs/vllm-env"
OUT_DIR="$HOME/globe_runs/smoke"
SERVED_NAME="globe"
# Other users' jobs may share this node; a port derived from the job id avoids clashes.
PORT=$((20000 + SLURM_JOB_ID % 10000))
# ~1 megapixel (1280 image tokens of 28x28 px). GLOBE's default allows ~12.8 MP,
# which would not fit in the 8192-token context.
MAX_PIXELS=1003520

# Nothing may leave the machine: no proxy (so no internet), Hugging Face offline,
# and vLLM's anonymous usage statistics switched off.
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
# Batch jobs get a latin-1 locale; Python must print Greek, Cyrillic, etc., so force UTF-8.
export PYTHONUTF8=1

mkdir -p "$OUT_DIR"
source "$VENV/bin/activate"

echo "Job $SLURM_JOB_ID on $(hostname), port $PORT"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader

# --trust-remote-code (in the GLOBE README) is left out: vLLM supports Qwen2.5-VL
# natively, so no code from the model folder needs to run.
vllm serve "$MODEL_DIR" \
    --served-model-name "$SERVED_NAME" \
    --host 127.0.0.1 \
    --port "$PORT" \
    --max-model-len 8192 \
    --gpu-memory-utilization 0.90 \
    --seed 0 \
    --mm-processor-kwargs "{\"max_pixels\": $MAX_PIXELS}" \
    > "$OUT_DIR/vllm_server_${SLURM_JOB_ID}.log" 2>&1 &
SERVER_PID=$!
# Always stop the server when this script ends, also after an error.
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT

echo "Waiting for the server (max 10 min)..."
READY=0
for _ in $(seq 1 120); do
    if curl -sf "http://127.0.0.1:$PORT/health" > /dev/null; then
        READY=1
        break
    fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        echo "Server stopped unexpectedly; see $OUT_DIR/vllm_server_${SLURM_JOB_ID}.log"
        exit 1
    fi
    sleep 5
done
if [ "$READY" -ne 1 ]; then
    echo "Server not ready after 10 min; see $OUT_DIR/vllm_server_${SLURM_JOB_ID}.log"
    exit 1
fi
echo "Server ready."

python "$REPO/pilot/globe_smoke.py" \
    --image "$IMAGE" \
    --prompt "$REPO/prompts/globe_original_v1.txt" \
    --base-url "http://127.0.0.1:$PORT/v1" \
    --model-name "$SERVED_NAME" \
    --model-dir "$MODEL_DIR" \
    --max-pixels "$MAX_PIXELS" \
    --out-dir "$OUT_DIR"
