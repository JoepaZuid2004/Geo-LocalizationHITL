#!/bin/bash
# Set up a fresh rented GPU server (Ubuntu 26.04; NETWAYS could not start GPU servers with
# 24.04) for the AI reviewer, the AI streams, or
# both, so new images can be run live. The role decides what is installed:
#   reviewer  Gemma 4 12B                  (one A40, NETWAYS g2.xlarge)
#   streams   GLOBE and PLONK              (one A40, NETWAYS g2.xlarge)
#   all       all three on one big GPU     (RTX PRO 6000 with 96 GB, NETWAYS g3.xxlarge)
#   all-a40   all three on one A40, demos only: Gemma then runs with 8-bit weights
#
# Nothing is kept between sessions: each session starts from a new server and this script,
# and the server is deleted afterwards. On the server:
#   git clone https://github.com/JoepaZuid2004/Geo-LocalizationHITL.git
#   bash Geo-LocalizationHITL/jobs/rented_gpu_setup.sh ROLE   # run 1: NVIDIA driver, restart
#   bash Geo-LocalizationHITL/jobs/rented_gpu_setup.sh ROLE   # run 2: software and models
# Then start the models with rented_gpu_serve.sh ROLE.
#
# Same software versions and model commits as on the HPC. On another GPU type answers can
# differ from the evaluation; every result logs its GPU.

set -euo pipefail

# Never on the HPC: there the environments are made by hand (README) and this script's
# driver step would try sudo on a head node. The HPC is recognised by its SLURM commands.
if command -v sbatch > /dev/null 2>&1; then
    echo "This script is for a rented GPU server, not the HPC cluster (see README)."
    exit 1
fi

ROLE="${1:-}"
case "$ROLE" in
    reviewer | streams | all | all-a40) ;;
    *) echo "Usage: bash rented_gpu_setup.sh reviewer|streams|all|all-a40"; exit 1 ;;
esac
NEEDS_REVIEWER=false
NEEDS_STREAMS=false
[ "$ROLE" != streams ] && NEEDS_REVIEWER=true
[ "$ROLE" != reviewer ] && NEEDS_STREAMS=true

REPO="$(cd "$(dirname "$0")/.." && pwd)"
VLLM_ENV="$HOME/envs/vllm-env"
PLONK_ENV="$HOME/envs/plonk-env"
GEMMA_DIR="$HOME/models/gemma-4-12B-it"
GEMMA_COMMIT="43c9d014b231474fa7212dbb48a762566c2b255d"
GLOBE_DIR="$HOME/models/GLOBE-Qwen2.5VL-7B"
GLOBE_COMMIT="a8fa84641d7215d1626721b7d2c5a78c163a42cc"
VERSIONS="$HOME/setup_versions.txt"

# Run 1: a new server has no NVIDIA driver, so nvidia-smi fails. The driver only works after
# a restart, which is why the script stops here and must be run a second time.
if ! nvidia-smi > /dev/null 2>&1; then
    echo "Run 1 of 2: installing the NVIDIA driver..."
    sudo apt-get update
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y ubuntu-drivers-common
    # Picks the driver Ubuntu recommends for this GPU (Blackwell needs a recent one).
    sudo DEBIAN_FRONTEND=noninteractive ubuntu-drivers install
    echo
    echo "Driver installed. The server restarts now."
    echo "Wait about a minute, log in again and run this script once more."
    sudo reboot
    exit 0
fi

echo "Run 2 of 2. GPU found:"
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader

# vLLM compiles small GPU kernels at startup (Triton), which needs a C compiler; a bare
# cloud image has none ("Failed to find C compiler").
if ! command -v gcc > /dev/null 2>&1; then
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y build-essential
fi

# uv: the same package manager as in the project and on the HPC.
if ! command -v uv > /dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"

# vLLM serves GLOBE and Gemma. The versions of the HPC environment.
if [ ! -x "$VLLM_ENV/bin/vllm" ]; then
    echo "Installing vLLM (a few minutes)..."
    uv venv --python 3.12 "$VLLM_ENV"
    uv pip install --python "$VLLM_ENV/bin/python" vllm==0.34.0 torch==2.14.0 transformers==5.22.2
fi

# Fixed commits, so the weights are exactly those of the evaluation. If a download stops
# with "401" or "gated", log in once with: ~/envs/vllm-env/bin/hf auth login
if $NEEDS_REVIEWER && [ ! -f "$GEMMA_DIR/config.json" ]; then
    echo "Downloading Gemma 4 12B (about 24 GB)..."
    "$VLLM_ENV/bin/hf" download google/gemma-4-12B-it --revision "$GEMMA_COMMIT" \
        --local-dir "$GEMMA_DIR"
fi
if $NEEDS_STREAMS && [ ! -f "$GLOBE_DIR/config.json" ]; then
    echo "Downloading GLOBE (about 17 GB)..."
    "$VLLM_ENV/bin/hf" download globe-project/GLOBE-Qwen2.5VL-7B --revision "$GLOBE_COMMIT" \
        --local-dir "$GLOBE_DIR"
fi

PLONK_COMMIT="-"
if $NEEDS_STREAMS; then
    # PLONK has its own environment, as on the HPC: it needs Python 3.10.
    if [ ! -x "$PLONK_ENV/bin/python" ]; then
        echo "Installing PLONK..."
        uv venv --python 3.10 "$PLONK_ENV"
        uv pip install --python "$PLONK_ENV/bin/python" diff-plonk==0.4
    fi

    # Loading PLONK once downloads its weights and its image encoder (DINOv2), so later
    # runs work offline. The PLONK weights are not pinned to a commit (as on the HPC):
    # the commit is printed below and stored with every result.
    echo "Loading PLONK once (downloads its weights and DINOv2)..."
    "$PLONK_ENV/bin/python" -c "from plonk import PlonkPipeline; PlonkPipeline('nicolas-dufour/PLONK_YFCC')"
    PLONK_COMMIT="$(cat "$HOME/.cache/huggingface/hub/models--nicolas-dufour--PLONK_YFCC/refs/main")"

    # Can PLONK's PyTorch use this GPU? A new GPU type may need a newer PyTorch build.
    echo "Checking that PLONK's PyTorch can use the GPU..."
    "$PLONK_ENV/bin/python" -c "
import torch
assert torch.cuda.is_available(), 'PyTorch sees no GPU'
x = torch.ones(1000, device='cuda')
print('PLONK PyTorch', torch.__version__, 'works on', torch.cuda.get_device_name(0), '-', int(x.sum().item()))
"
fi

# One file with every version, for the record of this session.
{
    echo "role: $ROLE"
    echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "gpu: $(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader)"
    echo "repo: $(git -C "$REPO" rev-parse HEAD)"
    echo "vllm: $("$VLLM_ENV/bin/python" -c 'import vllm; print(vllm.__version__)')"
    if $NEEDS_REVIEWER; then echo "gemma: $GEMMA_COMMIT"; fi
    if $NEEDS_STREAMS; then
        echo "globe: $GLOBE_COMMIT"
        echo "plonk: $PLONK_COMMIT"
        echo "plonk env torch: $("$PLONK_ENV/bin/python" -c 'import torch; print(torch.__version__)')"
    fi
} > "$VERSIONS"

echo
echo "Setup done:"
cat "$VERSIONS"
echo "Start the models with: bash $REPO/jobs/rented_gpu_serve.sh $ROLE"
