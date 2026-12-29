#!/bin/bash
# Start the models of one role on the rented GPU, after rented_gpu_setup.sh ROLE:
#   reviewer  Gemma 4 12B on port 8000
#   streams   GLOBE on port 8001 (PLONK is not a server: it is started per image)
#   all       both, on one big GPU
#   all-a40   both on one A40, demos only: Gemma with 8-bit (FP8) weights to make room
#
#   bash Geo-LocalizationHITL/jobs/rented_gpu_serve.sh ROLE
#
# The servers listen on 127.0.0.1 only, so they cannot be reached from the internet. The
# laptop reaches the reviewer through an SSH tunnel and sees it as http://127.0.0.1:8000,
# a local address, as the reviewer client requires. GLOBE is used on the server itself.

set -euo pipefail

ROLE="${1:-}"
# The share of GPU memory each server may take. On its own A40 (48 GB) Gemma gets 0.90,
# as on the HPC; GLOBE gets 0.75 (~36 GB for its 17 GB of weights) so ~12 GB stays free
# for PLONK. Together on 96 GB: Gemma 0.40 (~38 GB), GLOBE 0.25 (~24 GB), PLONK the rest.
# All three on one A40 (45 GB usable) only fit with Gemma's weights in 8 bits (~13 GB
# instead of 24; vLLM converts them while loading, on the A40 through its Marlin kernels)
# and a shorter longest input (8,192 tokens; a review input is ~1,500-3,000): Gemma 0.42
# and GLOBE 0.42 (~19 GB each), ~7 GB left for PLONK. Demos only: the evaluation uses the
# 16-bit weights, and 8-bit answers can differ.
REVIEWER_LEN=16384
REVIEWER_QUANTISATION=()
case "$ROLE" in
    reviewer) REVIEWER_SHARE=0.90; GLOBE_SHARE="" ;;
    streams)  REVIEWER_SHARE="";   GLOBE_SHARE=0.75 ;;
    all)      REVIEWER_SHARE=0.40; GLOBE_SHARE=0.25 ;;
    all-a40)  REVIEWER_SHARE=0.42; GLOBE_SHARE=0.42
              REVIEWER_LEN=8192;   REVIEWER_QUANTISATION=(--quantization fp8) ;;
    *) echo "Usage: bash rented_gpu_serve.sh reviewer|streams|all|all-a40"; exit 1 ;;
esac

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

# Started one after the other: vLLM checks that its share of the GPU is still free.
# Other settings as on the HPC; prefix caching off for identical repeated answers.
if [ -n "$REVIEWER_SHARE" ]; then
    if curl -sf "http://127.0.0.1:$REVIEWER_PORT/health" > /dev/null; then
        echo "The reviewer is already running."
    else
        nohup vllm serve "$GEMMA_DIR" \
            --served-model-name reviewer \
            --host 127.0.0.1 \
            --port "$REVIEWER_PORT" \
            --max-model-len "$REVIEWER_LEN" \
            "${REVIEWER_QUANTISATION[@]}" \
            --gpu-memory-utilization "$REVIEWER_SHARE" \
            --seed 0 \
            --no-enable-prefix-caching \
            --limit-mm-per-prompt '{"image": 1, "audio": 0}' \
            > "$HOME/vllm_reviewer.log" 2>&1 &
        wait_for "The reviewer" "$REVIEWER_PORT" $! "$HOME/vllm_reviewer.log"
    fi
fi

if [ -n "$GLOBE_SHARE" ]; then
    if curl -sf "http://127.0.0.1:$GLOBE_PORT/health" > /dev/null; then
        echo "GLOBE is already running."
    else
        nohup vllm serve "$GLOBE_DIR" \
            --served-model-name globe \
            --host 127.0.0.1 \
            --port "$GLOBE_PORT" \
            --max-model-len 8192 \
            --gpu-memory-utilization "$GLOBE_SHARE" \
            --seed 0 \
            --no-enable-prefix-caching \
            --mm-processor-kwargs "{\"max_pixels\": $MAX_PIXELS}" \
            > "$HOME/vllm_globe.log" 2>&1 &
        wait_for "GLOBE" "$GLOBE_PORT" $! "$HOME/vllm_globe.log"
    fi
fi

echo
nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader
echo "Running. Now open the SSH tunnel on the laptop."
