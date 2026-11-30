#!/bin/bash
# GLOBE pilot on a folder of images (e.g. the 50 OSV-5M images): per image the original
# prompt (baseline prediction) and schema v2 (clues + boxes), plus box images.
# The model is loaded once for all images.
#
# Run from the repo root on the head node:
#   sbatch jobs/globe_pilot50.sbatch ~/globe_runs/images/osv5m_pilot50
#
#SBATCH --job-name=globe_pilot50
#SBATCH --partition=itc-gpu,main-gpu
#SBATCH --gres=gpu:1
# Turing-generation nodes: no native BF16 (ctit084, ctit085) or only 8 GB VRAM (ctit088).
#SBATCH --exclude=ctit084,ctit085,ctit088
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=02:00:00
#SBATCH --output=/home/%u/globe_runs/logs/pilot50_%j.out

set -euo pipefail

IMAGE_DIR="$1"
REPO="$SLURM_SUBMIT_DIR"
MODEL_DIR="$HOME/models/GLOBE-Qwen2.5VL-7B"
VENV="$HOME/envs/vllm-env"
# One folder per job, so a new run never overwrites an earlier one.
OUT_DIR="$HOME/globe_runs/pilot50_${SLURM_JOB_ID}"
SERVED_NAME="globe"
PORT=$((20000 + SLURM_JOB_ID % 10000))
MAX_PIXELS=1003520

unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
# Batch jobs get a latin-1 locale; Python must print Greek, Cyrillic, etc., so force UTF-8.
export PYTHONUTF8=1

mkdir -p "$OUT_DIR"
# Keep the ground truth next to the results, so the folder is complete on its own.
cp "$IMAGE_DIR"/manifest*.* "$OUT_DIR"/ 2>/dev/null || true
source "$VENV/bin/activate"

echo "Job $SLURM_JOB_ID on $(hostname), port $PORT, GPU index ${CUDA_VISIBLE_DEVICES:-?}"
nvidia-smi --query-gpu=index,name,memory.total --format=csv,noheader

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
    > "$OUT_DIR/vllm_server.log" 2>&1 &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT

echo "Waiting for the server (max 10 min)..."
READY=0
for _ in $(seq 1 120); do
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
    echo "Server not ready after 10 min; see $OUT_DIR/vllm_server.log"
    exit 1
fi
echo "Server ready."

COMMON=(--base-url "http://127.0.0.1:$PORT/v1" --model-name "$SERVED_NAME"
        --model-dir "$MODEL_DIR" --max-pixels "$MAX_PIXELS" --out-dir "$OUT_DIR")

N=0
FAILED=0
for IMAGE in "$IMAGE_DIR"/*.jpg; do
    N=$((N + 1))
    STEM="$(basename "${IMAGE%.*}")"
    echo "=== Image $N: $STEM ==="
    # `|| ...` keeps the loop going when one image fails, instead of stopping the job;
    # the failure is counted and visible in the log.
    python "$REPO/pilot/globe_smoke.py" "${COMMON[@]}" --image "$IMAGE" \
        --prompt "$REPO/prompts/globe_original_v1.txt" \
        || { echo "FAILED: $STEM original"; FAILED=$((FAILED + 1)); }
    python "$REPO/pilot/globe_smoke.py" "${COMMON[@]}" --image "$IMAGE" \
        --prompt "$REPO/prompts/globe_schema_v2.txt" \
        --schema "$REPO/prompts/globe_schema_v2.schema.json" \
        || { echo "FAILED: $STEM schema_v2"; FAILED=$((FAILED + 1)); }
    python "$REPO/pilot/draw_boxes.py" \
        --result "$OUT_DIR/${STEM}_globe_schema_v2.json" \
        --image "$IMAGE" \
        --out-dir "$OUT_DIR/boxes/$STEM" \
        || { echo "FAILED: $STEM boxes"; FAILED=$((FAILED + 1)); }
done

echo "Done: $N images, $FAILED failed steps. All output in $OUT_DIR"
