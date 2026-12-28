#!/bin/bash
# Set up a fresh rented A40 server (Ubuntu 24.04) for the AI reviewer.
#
# Nothing is kept between sessions: each session starts from a new server and this script,
# and the server is deleted afterwards. Run it twice on the server:
#   bash rented_gpu_setup.sh   # run 1: installs the NVIDIA driver and restarts the server
#   bash rented_gpu_setup.sh   # run 2: installs vLLM and downloads Gemma (about 15 min)
# Then start the reviewer with rented_gpu_serve.sh.
#
# Same software versions and model commit as on the HPC, so the reviewer behaves the same.

set -euo pipefail

MODEL_REPO="google/gemma-4-12B-it"
MODEL_COMMIT="43c9d014b231474fa7212dbb48a762566c2b255d"
MODEL_DIR="$HOME/models/gemma-4-12B-it"
VENV="$HOME/envs/vllm-env"

# Run 1: a new server has no NVIDIA driver, so nvidia-smi fails. The driver only works after
# a restart, which is why the script stops here and must be run a second time.
if ! nvidia-smi > /dev/null 2>&1; then
    echo "Run 1 of 2: installing the NVIDIA driver..."
    sudo apt-get update
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y ubuntu-drivers-common
    # Picks the driver Ubuntu recommends for this GPU.
    sudo DEBIAN_FRONTEND=noninteractive ubuntu-drivers install
    echo
    echo "Driver installed. The server restarts now."
    echo "Wait about a minute, log in again and run this script once more."
    sudo reboot
    exit 0
fi

echo "Run 2 of 2. GPU found:"
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader

# uv: the same package manager as in the project and on the HPC.
if ! command -v uv > /dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"

# The versions of the HPC environment (~/envs/vllm-env there).
if [ ! -x "$VENV/bin/vllm" ]; then
    echo "Installing vLLM (a few minutes)..."
    uv venv --python 3.12 "$VENV"
    uv pip install --python "$VENV/bin/python" vllm==0.34.0 torch==2.14.0 transformers==5.22.2
fi

# A fixed commit, so the weights are exactly those of the evaluation. If this stops with
# "401" or "gated", log in once with: ~/envs/vllm-env/bin/hf auth login
if [ ! -f "$MODEL_DIR/config.json" ]; then
    echo "Downloading Gemma 4 12B (about 24 GB)..."
    "$VENV/bin/hf" download "$MODEL_REPO" --revision "$MODEL_COMMIT" --local-dir "$MODEL_DIR"
fi

echo
echo "Setup done."
echo "  vLLM:  $("$VENV/bin/python" -c 'import vllm; print(vllm.__version__)')"
echo "  model: $MODEL_DIR (commit $MODEL_COMMIT)"
echo "Start the reviewer with: bash rented_gpu_serve.sh"
