#!/bin/bash
# Reviewer smoke test: start Gemma 4 12B, ask it about each summarised image 3 times, stop.
#
# Run from the repo root on the head node:
#   sbatch jobs/reviewer_smoke.sbatch
#
#SBATCH --job-name=reviewer-smoke
#SBATCH --partition=main-gpu
#SBATCH --gres=gpu:1
# Same GPU type as the streams and the evaluation (see jobs/globe.sbatch).
#SBATCH --constraint=a40
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
# Startup can take up to 30 min on a busy day; 15 answers take a few minutes.
#SBATCH --time=01:00:00
#SBATCH --output=/home/%u/globe_runs/logs/reviewer_smoke_%j.out

set -euo pipefail

REPO="$SLURM_SUBMIT_DIR"
MODEL_DIR="$HOME/models/gemma-4-12B-it"
VENV="$HOME/envs/vllm-env"
PROMPT="$REPO/prompts/reviewer_v1.txt"
SERVED_NAME="reviewer"
PORT=$((20000 + SLURM_JOB_ID % 10000))
IMAGE_DIR="$HOME/globe_runs/images/benchmark_validation"
SUMMARY_DIR="$HOME/globe_runs/reviewer_smoke/summaries"
OUT_DIR="$HOME/globe_runs/reviewer_smoke/out_${SLURM_JOB_ID}"

# Nothing may leave the machine: no proxy, Hugging Face offline, no vLLM usage statistics.
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
export PYTHONUTF8=1

mkdir -p "$OUT_DIR"
source "$VENV/bin/activate"

echo "Job $SLURM_JOB_ID on $(hostname), port $PORT"
GPU_NAME="$(nvidia-smi --query-gpu=name --format=csv,noheader -i "${CUDA_VISIBLE_DEVICES%%,*}")"
echo "GPU used: $GPU_NAME"

# Prefix caching off, as for GLOBE: with it on, identical requests gave different words.
# One image and no audio per request; 16k tokens is far more than one summary needs.
vllm serve "$MODEL_DIR" \
    --served-model-name "$SERVED_NAME" \
    --host 127.0.0.1 \
    --port "$PORT" \
    --max-model-len 16384 \
    --gpu-memory-utilization 0.90 \
    --seed 0 \
    --no-enable-prefix-caching \
    --limit-mm-per-prompt '{"image": 1, "audio": 0}' \
    > "$OUT_DIR/vllm_server.log" 2>&1 &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT

echo "Waiting for the server (max 30 min)..."
READY=0
for _ in $(seq 1 360); do
    if curl -sf "http://127.0.0.1:$PORT/health" > /dev/null; then
        READY=1
        break
    fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        echo "Server stopped unexpectedly; see $OUT_DIR/vllm_server.log"
        exit 1
    fi
    sleep 5
done
if [ "$READY" -ne 1 ]; then
    echo "Server not ready after 30 min; see $OUT_DIR/vllm_server.log"
    exit 1
fi
echo "Server ready."

cd "$REPO"
python -m pilot.reviewer_smoke \
    --images "$IMAGE_DIR" \
    --summaries "$SUMMARY_DIR" \
    --out "$OUT_DIR" \
    --base-url "http://127.0.0.1:$PORT/v1" \
    --model-name "$SERVED_NAME" \
    --model-dir "$MODEL_DIR" \
    --gpu-name "$GPU_NAME" \
    --prompt "$PROMPT"
