#!/bin/bash
# Pilot on one image: determinism (each prompt twice) and JSON + boxes (schema v1 vs v2).
# The model is loaded once and serves all six requests.
#
# Run from the repo root on the head node:
#   sbatch jobs/globe_pilot_one_image.sbatch ~/globe_runs/images/<image>.jpg
#
#SBATCH --job-name=globe_pilot
#SBATCH --partition=itc-gpu,main-gpu
#SBATCH --gres=gpu:1
# Turing-generation nodes: no native BF16 (ctit084, ctit085) or only 8 GB VRAM (ctit088).
#SBATCH --exclude=ctit084,ctit085,ctit088
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=00:30:00
#SBATCH --output=/home/%u/globe_runs/logs/pilot_%j.out

set -euo pipefail

IMAGE="$1"
# File name without folder and extension, e.g. "zwolle"; the Python script names outputs this way.
STEM="$(basename "${IMAGE%.*}")"
REPO="$SLURM_SUBMIT_DIR"
MODEL_DIR="$HOME/models/GLOBE-Qwen2.5VL-7B"
VENV="$HOME/envs/vllm-env"
# One folder per job, so a new run never overwrites an earlier one.
OUT_DIR="$HOME/globe_runs/pilot/${STEM}_${SLURM_JOB_ID}"
SERVED_NAME="globe"
PORT=$((20000 + SLURM_JOB_ID % 10000))
MAX_PIXELS=1003520

unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
# Batch jobs get a latin-1 locale; Python must print Greek, Cyrillic, etc., so force UTF-8.
export PYTHONUTF8=1

mkdir -p "$OUT_DIR"
source "$VENV/bin/activate"

# nvidia-smi lists every GPU in the node; CUDA_VISIBLE_DEVICES is the one SLURM gave us.
echo "Job $SLURM_JOB_ID on $(hostname), port $PORT, GPU index ${CUDA_VISIBLE_DEVICES:-?}"
nvidia-smi --query-gpu=index,name,memory.total --format=csv,noheader

# Prefix caching reuses stored results for a repeated prompt start; that changes the
# calculation path and made two identical requests give different words. Off for now.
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

# Arguments shared by every request, kept in one place.
COMMON=(--image "$IMAGE" --base-url "http://127.0.0.1:$PORT/v1" --model-name "$SERVED_NAME"
        --model-dir "$MODEL_DIR" --max-pixels "$MAX_PIXELS" --out-dir "$OUT_DIR")

# Compare only output_text of two result files: timestamps and durations always differ.
check_same() {
    python - "$1" "$2" <<'EOF'
import json, sys
a, b = (json.load(open(p, encoding="utf-8"))["output_text"] for p in sys.argv[1:3])
print("IDENTICAL" if a == b else "DIFFERENT")
EOF
}

# Run one prompt twice (run1, run2) and check whether both answers are the same.
# Arguments: prompt name, then optionally the schema file.
run_twice() {
    local name="$1"
    local schema_args=()
    if [ $# -ge 2 ]; then
        schema_args=(--schema "$2")
    fi
    for tag in run1 run2; do
        echo "=== $name, $tag ==="
        python "$REPO/pilot/globe_smoke.py" "${COMMON[@]}" \
            --prompt "$REPO/prompts/$name.txt" "${schema_args[@]}" --tag "$tag"
    done
    echo "=== Determinism $name: $(check_same "$OUT_DIR/${STEM}_${name}_run1.json" "$OUT_DIR/${STEM}_${name}_run2.json") ==="
}

run_twice globe_original_v1
run_twice globe_schema_v1 "$REPO/prompts/globe_schema_v1.schema.json"
run_twice globe_schema_v2 "$REPO/prompts/globe_schema_v2.schema.json"

for name in globe_schema_v1 globe_schema_v2; do
    echo "=== Boxes $name ==="
    python "$REPO/pilot/draw_boxes.py" \
        --result "$OUT_DIR/${STEM}_${name}_run1.json" \
        --image "$IMAGE" \
        --out-dir "$OUT_DIR/boxes_${name}"
done

echo "Done. All output in $OUT_DIR"
