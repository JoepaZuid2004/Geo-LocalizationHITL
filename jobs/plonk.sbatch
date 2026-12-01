#!/bin/bash
# PLONK stream on a folder of images: draw N locations per image, cache the results.
# Resubmitting the same folder only processes images that have no result yet.
#
# Run from the repo root on the head node:
#   sbatch jobs/plonk.sbatch ~/globe_runs/images/osv5m_pilot50
#
#SBATCH --job-name=plonk
# Only main-gpu: the A40 nodes are all there; itc-gpu has none (gave "BadConstraints").
#SBATCH --partition=main-gpu
#SBATCH --gres=gpu:1
# Same GPU type as GLOBE: GPU type can change sampled values, so all runs use A40s.
#SBATCH --constraint=a40
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=01:00:00
#SBATCH --output=/home/%u/globe_runs/logs/plonk_%j.out

set -euo pipefail

IMAGE_DIR="$1"
REPO="$SLURM_SUBMIT_DIR"
VENV="$HOME/envs/plonk-env"
N_SAMPLES=10000

# A new model version or sample count gets its own cache folder. refs/main in the
# Hugging Face cache holds the commit of the downloaded PLONK weights.
COMMIT="$(cut -c1-8 "$HOME/.cache/huggingface/hub/models--nicolas-dufour--PLONK_YFCC/refs/main")"
OUT_DIR="$HOME/globe_runs/cache/plonk/PLONK_YFCC_${COMMIT}_n${N_SAMPLES}"

# Nothing may leave the machine: no proxy, Hugging Face offline. PLONK and DINOv2 were
# downloaded in advance on the head node; torch.hub falls back to its cache when offline.
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 DO_NOT_TRACK=1
export PYTHONUTF8=1

mkdir -p "$OUT_DIR"
source "$VENV/bin/activate"

echo "Job $SLURM_JOB_ID on $(hostname), GPU index ${CUDA_VISIBLE_DEVICES:-?}"
GPU_NAME="$(nvidia-smi --query-gpu=name --format=csv,noheader -i "${CUDA_VISIBLE_DEVICES%%,*}")"
echo "GPU used: $GPU_NAME"
echo "Images: $IMAGE_DIR"
echo "Results: $OUT_DIR"

# `python -m` needs the repo root as working directory to find the `streams` package.
cd "$REPO"
python -m streams.plonk \
    --images "$IMAGE_DIR" \
    --out "$OUT_DIR" \
    --n-samples "$N_SAMPLES" \
    --gpu-name "$GPU_NAME"
