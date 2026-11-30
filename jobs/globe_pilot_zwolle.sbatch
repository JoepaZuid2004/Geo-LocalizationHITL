#!/bin/bash
# Pilot on one image: determinism (original prompt twice) and JSON + boxes (schema prompt).
# The model is loaded once and serves all three requests.
#
# Run from the repo root on the head node:
#   sbatch jobs/globe_pilot_zwolle.sbatch ~/globe_runs/images/zwolle.jpg
#
#SBATCH --job-name=globe_zwolle
#SBATCH --partition=itc-gpu,main-gpu
#SBATCH --gres=gpu:1
# Turing-generation nodes: no native BF16 (ctit084, ctit085) or only 8 GB VRAM (ctit088).
#SBATCH --exclude=ctit084,ctit085,ctit088
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=00:30:00
#SBATCH --output=/home/%u/globe_runs/logs/pilot_zwolle_%j.out

set -euo pipefail

IMAGE="$1"
# File name without folder and extension, e.g. "zwolle"; the Python script names outputs this way.
STEM="$(basename "${IMAGE%.*}")"
REPO="$SLURM_SUBMIT_DIR"
MODEL_DIR="$HOME/models/GLOBE-Qwen2.5VL-7B"
VENV="$HOME/envs/vllm-env"
OUT_DIR="$HOME/globe_runs/pilot_zwolle"
SERVED_NAME="globe"
PORT=$((20000 + SLURM_JOB_ID % 10000))
MAX_PIXELS=1003520

unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1

mkdir -p "$OUT_DIR"
source "$VENV/bin/activate"

echo "Job $SLURM_JOB_ID on $(hostname), port $PORT"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader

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

# Arguments shared by every request, kept in one place.
COMMON=(--image "$IMAGE" --base-url "http://127.0.0.1:$PORT/v1" --model-name "$SERVED_NAME"
        --model-dir "$MODEL_DIR" --max-pixels "$MAX_PIXELS" --out-dir "$OUT_DIR")

echo "=== Run 1: original prompt ==="
python "$REPO/pilot/globe_smoke.py" "${COMMON[@]}" \
    --prompt "$REPO/prompts/globe_original_v1.txt" --tag run1

echo "=== Run 2: original prompt again (determinism) ==="
python "$REPO/pilot/globe_smoke.py" "${COMMON[@]}" \
    --prompt "$REPO/prompts/globe_original_v1.txt" --tag run2

echo "=== Determinism check: run 1 vs run 2 ==="
python - "$OUT_DIR/${STEM}_globe_original_v1_run1.json" "$OUT_DIR/${STEM}_globe_original_v1_run2.json" <<'EOF'
import json, sys
# Only output_text is compared: timestamps and durations always differ.
a, b = (json.load(open(p, encoding="utf-8"))["output_text"] for p in sys.argv[1:3])
print("IDENTICAL" if a == b else "DIFFERENT")
EOF

echo "=== Run 3: schema prompt with guided decoding ==="
python "$REPO/pilot/globe_smoke.py" "${COMMON[@]}" \
    --prompt "$REPO/prompts/globe_schema_v1.txt" \
    --schema "$REPO/prompts/globe_schema_v1.schema.json" --tag run1

echo "=== Boxes ==="
python "$REPO/pilot/draw_boxes.py" \
    --result "$OUT_DIR/${STEM}_globe_schema_v1_run1.json" \
    --image "$IMAGE" \
    --out "$OUT_DIR/${STEM}_boxes.png"
