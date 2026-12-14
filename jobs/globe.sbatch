#!/bin/bash
# GLOBE stream on a folder of images: start the server once, run streams.globe, stop.
# Results are cached per prompt version and model commit; resubmitting the same folder
# only processes images that have no result yet (e.g. after a time-out).
#
# Run from the repo root on the head node:
#   sbatch jobs/globe.sbatch ~/globe_runs/images/osv5m_pilot50
#
#SBATCH --job-name=globe
# Only main-gpu: the A40 nodes are all there; itc-gpu has none (gave "BadConstraints").
#SBATCH --partition=main-gpu
#SBATCH --gres=gpu:1
# Always the same GPU type: an A40 and an L40 gave different answers for the same images
# (floating-point differences flip near-ties), so all evaluation runs use A40s.
#SBATCH --constraint=a40
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
# ~12 s per image: 4 h is ~1000 images. Larger folders: resubmit, the cache resumes.
#SBATCH --time=04:00:00
#SBATCH --output=/home/%u/globe_runs/logs/globe_%j.out

set -euo pipefail

IMAGE_DIR="$1"
REPO="$SLURM_SUBMIT_DIR"
MODEL_DIR="$HOME/models/GLOBE-Qwen2.5VL-7B"
VENV="$HOME/envs/vllm-env"
PROMPT="$REPO/prompts/globe_original_v1.txt"
SERVED_NAME="globe"
PORT=$((20000 + SLURM_JOB_ID % 10000))
MAX_PIXELS=1003520

# A new prompt or model version gets its own cache folder, so old results are never
# mixed with new ones. The commit is the first line of the file `hf download` stored.
COMMIT="$(head -n 1 "$MODEL_DIR/.cache/huggingface/download/config.json.metadata" | cut -c1-8)"
OUT_DIR="$HOME/globe_runs/cache/globe/$(basename "$PROMPT" .txt)_${COMMIT}"

# Nothing may leave the machine: no proxy, Hugging Face offline, no vLLM usage statistics.
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
# Batch jobs get a latin-1 locale; Python must print Greek, Cyrillic, etc., so force UTF-8.
export PYTHONUTF8=1

mkdir -p "$OUT_DIR"
source "$VENV/bin/activate"

echo "Job $SLURM_JOB_ID on $(hostname), port $PORT, GPU index ${CUDA_VISIBLE_DEVICES:-?}"
nvidia-smi --query-gpu=index,name,memory.total --format=csv,noheader
# Name of the GPU SLURM gave us (the first index in CUDA_VISIBLE_DEVICES), for the result files.
GPU_NAME="$(nvidia-smi --query-gpu=name --format=csv,noheader -i "${CUDA_VISIBLE_DEVICES%%,*}")"
echo "GPU used: $GPU_NAME"
echo "Images: $IMAGE_DIR"
echo "Results: $OUT_DIR"

# Prefix caching off: with it on, two identical requests gave different words.
vllm serve "$MODEL_DIR" \
    --served-model-name "$SERVED_NAME" \
    --host 127.0.0.1 \
    --port "$PORT" \
    --max-model-len 8192 \
    --gpu-memory-utilization 0.90 \
    --seed 0 \
    --no-enable-prefix-caching \
    --mm-processor-kwargs "{\"max_pixels\": $MAX_PIXELS}" \
    > "$OUT_DIR/vllm_server_${SLURM_JOB_ID}.log" 2>&1 &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT

# Usually ready in ~5 min, but on a busy day the shared file system (NFS) made startup
# take over 10 min (job 892997: 6 min to import vLLM, then the 15 GB weights). The loop
# stops as soon as the server answers, so a long limit costs nothing on a fast day.
echo "Waiting for the server (max 30 min)..."
READY=0
for _ in $(seq 1 360); do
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
    echo "Server not ready after 30 min; see $OUT_DIR/vllm_server_${SLURM_JOB_ID}.log"
    exit 1
fi
echo "Server ready."

# `python -m` needs the repo root as working directory to find the `streams` package.
cd "$REPO"
python -m streams.globe \
    --images "$IMAGE_DIR" \
    --out "$OUT_DIR" \
    --base-url "http://127.0.0.1:$PORT/v1" \
    --model-name "$SERVED_NAME" \
    --model-dir "$MODEL_DIR" \
    --max-pixels "$MAX_PIXELS" \
    --gpu-name "$GPU_NAME" \
    --prompt "$PROMPT"
