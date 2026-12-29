#!/bin/bash
# Start the AI reviewer (Gemma 4 12B) and GLOBE side by side on the rented GPU, after
# rented_gpu_setup.sh. PLONK is not a server: it is started per image.
#
#   bash Geo-LocalizationHITL/jobs/rented_gpu_serve.sh
#
# Both servers listen on 127.0.0.1 only, so they cannot be reached from the internet. The
# laptop reaches the reviewer through an SSH tunnel and sees it as http://127.0.0.1:8000,
# a local address, as the reviewer client requires. GLOBE (port 8001) is used on the server.

set -euo pipefail

VLLM_ENV="$HOME/envs/vllm-env"
GEMMA_DIR="$HOME/models/gemma-4-12B-it"
GLOBE_DIR="$HOME/models/GLOBE-Qwen2.5VL-7B"
REVIEWER_PORT=8000
GLOBE_PORT=8001
# GLOBE's image size, as on the HPC (jobs/globe.sbatch).
MAX_PIXELS=1003520

# Nothing may leave the server: Hugging Face offline, no vLLM usage statistics.
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1

source "$VLLM_ENV/bin/activate"

# Wait until a server answers; stop with its log if it crashes.
wait_for() {
    local name="$1" port="$2" pid="$3" log="$4"
    echo "Starting $name (usually 2-5 min)..."
    for _ in $(seq 1 180); do
        if curl -sf "http://127.0.0.1:$port/health" > /dev/null; then
            echo "$name ready on port $port."
            return 0
        fi
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "$name stopped; see the end of $log:"
            tail -20 "$log"
            exit 1
        fi
        sleep 5
    done
    echo "$name not ready after 15 min; see $log"
    exit 1
}

# Each server gets a fixed share of the 96 GB, started one after the other: vLLM checks
# that its share is still free. Gemma 0.40 (~38 GB: 24 GB weights plus room for long
# inputs), GLOBE 0.25 (~24 GB: 17 GB weights); the rest (~33 GB) is left for PLONK.
# Other settings as on the HPC; prefix caching off for identical repeated answers.
if curl -sf "http://127.0.0.1:$REVIEWER_PORT/health" > /dev/null; then
    echo "The reviewer is already running."
else
    nohup vllm serve "$GEMMA_DIR" \
        --served-model-name reviewer \
        --host 127.0.0.1 \
        --port "$REVIEWER_PORT" \
        --max-model-len 16384 \
        --gpu-memory-utilization 0.40 \
        --seed 0 \
        --no-enable-prefix-caching \
        --limit-mm-per-prompt '{"image": 1, "audio": 0}' \
        > "$HOME/vllm_reviewer.log" 2>&1 &
    wait_for "The reviewer" "$REVIEWER_PORT" $! "$HOME/vllm_reviewer.log"
fi

if curl -sf "http://127.0.0.1:$GLOBE_PORT/health" > /dev/null; then
    echo "GLOBE is already running."
else
    nohup vllm serve "$GLOBE_DIR" \
        --served-model-name globe \
        --host 127.0.0.1 \
        --port "$GLOBE_PORT" \
        --max-model-len 8192 \
        --gpu-memory-utilization 0.25 \
        --seed 0 \
        --no-enable-prefix-caching \
        --mm-processor-kwargs "{\"max_pixels\": $MAX_PIXELS}" \
        > "$HOME/vllm_globe.log" 2>&1 &
    wait_for "GLOBE" "$GLOBE_PORT" $! "$HOME/vllm_globe.log"
fi

echo
nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader
echo "Both models are running. Now open the SSH tunnel on the laptop."
