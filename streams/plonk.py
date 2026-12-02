"""PLONK stream: let a local PLONK model draw plausible locations for an image.

PLONK (Dufour et al.) is a generative model: per image it draws N locations, like darts
thrown at a world map. All samples are equal; where they cluster is where PLONK thinks
the photo was taken. The SDSS turns them into a density per H3 cell later.

Runs on the HPC inside ~/envs/plonk-env (Python 3.10), started by jobs/plonk.sbatch:

    python -m streams.plonk --images DIR --out DIR

Results are cached like GLOBE's: an image that already has a result file is skipped.
torch, PIL and plonk are imported inside the functions that need them, so the rest of
this module (and its tests) also works on a laptop without those packages.
"""

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

# Small helpers shared with the GLOBE stream; they move to a common module when the
# shared output format of the streams is settled.
from streams.globe import IMAGE_SUFFIXES, _package_version, sha256_file

MODEL_ID = "nicolas-dufour/PLONK_YFCC"
# 10,000 took ~53 s per image on an A40 (time grows with the number of samples);
# 1,000 (~5 s) is enough for the 50% / 90% regions the SDSS needs.
DEFAULT_N_SAMPLES = 1_000
# Classifier-free guidance 2: the value the PLONK paper uses for location prediction.
CFG = 2.0
SEED = 0
# Samples are drawn in chunks of this size; fixed, because the chunking decides how the
# random numbers are used, so changing it changes the samples.
CHUNK_SIZE = 1_000
# The sampler's default number of integration steps (riemannian_flow_sampler), logged.
NUM_STEPS = 250
# 4 decimals of a degree is ~11 m: far finer than any H3 cell we use, and keeps files small.
DECIMALS = 4


def format_samples(pairs: list[list[float]]) -> dict[str, list[float]]:
    """Turn PLONK's [lat, lon] pairs (degrees) into {"lat": [...], "lon": [...]}.

    Separate named lists rule out mixing up the order (PLONK gives lat, lon; GeoJSON
    uses lon, lat). Raises ValueError for values outside the valid ranges, which would
    also catch a swapped order for most samples.
    """
    lats, lons = [], []
    for lat, lon in pairs:
        if math.isnan(lat) or math.isnan(lon):
            raise ValueError("PLONK returned NaN coordinates")
        if not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError(f"coordinate out of range: lat={lat}, lon={lon}")
        lats.append(round(lat, DECIMALS))
        lons.append(round(lon, DECIMALS))
    return {"lat": lats, "lon": lons}


def read_hf_commit(model_id: str, hub_dir: Path | None = None) -> str | None:
    """Return the commit of a model in the Hugging Face cache (refs/main), or None."""
    hub_dir = hub_dir or Path.home() / ".cache" / "huggingface" / "hub"
    ref = hub_dir / f"models--{model_id.replace('/', '--')}" / "refs" / "main"
    return ref.read_text(encoding="utf-8").strip() if ref.exists() else None


def load_pipeline():
    """Load PLONK on the GPU (or CPU if there is none). Needs plonk-env."""
    from plonk import PlonkPipeline

    return PlonkPipeline(MODEL_ID)


def sample_locations(pipeline, image_path: Path, n_samples: int) -> list[list[float]]:
    """Draw n_samples [lat, lon] locations (degrees) for one image."""
    import torch
    from PIL import Image

    with Image.open(image_path) as img:
        image = img.convert("RGB")
    # A fresh generator per image: an image's samples then do not depend on which
    # images were processed before it in the same job.
    generator = torch.Generator(device=pipeline.device).manual_seed(SEED)
    pairs = []
    for start in range(0, n_samples, CHUNK_SIZE):
        size = min(CHUNK_SIZE, n_samples - start)
        # One image + batch_size: PLONK embeds the image once and draws `size` samples.
        chunk = pipeline(image, batch_size=size, cfg=CFG, generator=generator)
        pairs.extend(chunk.tolist())
    return pairs


def run_one(pipeline, image: Path, out_path: Path, args: argparse.Namespace) -> None:
    """Sample one image and write the full record (provenance + samples) to out_path."""
    start = time.time()
    samples = format_samples(sample_locations(pipeline, image, args.n_samples))
    duration_s = time.time() - start

    record = {
        "stream": "plonk",
        "image": {"file": image.name, "sha256": sha256_file(image)},
        "model": {"id": MODEL_ID, "hf_commit": read_hf_commit(MODEL_ID),
                  "image_encoder": "dinov2_vitl14_reg (torch.hub facebookresearch/dinov2)"},
        "settings": {"n_samples": args.n_samples, "cfg": CFG, "seed": SEED,
                     "chunk_size": CHUNK_SIZE, "num_steps": NUM_STEPS,
                     "scheduler": "sigmoid(start=-7, end=3, tau=1.0)", "decimals": DECIMALS},
        "software": {"diff-plonk": _package_version("diff-plonk"),
                     "torch": _package_version("torch")},
        # The GPU type can change sampled values (seen with GLOBE), so it is provenance.
        "hardware": {"gpu": args.gpu_name},
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "duration_s": round(duration_s, 2),
        "samples": samples,
    }
    # Write to a temporary file first, then rename: a killed job leaves no half file
    # that the cache would treat as done.
    tmp = out_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record), encoding="utf-8")
    tmp.replace(out_path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--images", type=Path, required=True, help="folder with images")
    parser.add_argument("--out", type=Path, required=True, help="folder for result files (cache)")
    parser.add_argument("--n-samples", type=int, default=DEFAULT_N_SAMPLES)
    parser.add_argument("--gpu-name", help="GPU the model runs on, logged only")
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    images = sorted(p for p in args.images.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
    todo = [p for p in images if not (args.out / f"{p.stem}.json").exists()]
    print(f"{len(images)} images, {len(images) - len(todo)} cached, {len(todo)} to do", flush=True)
    if not todo:
        return 0

    pipeline = load_pipeline()
    done = failed = 0
    for n, image in enumerate(todo, start=1):
        try:
            run_one(pipeline, image, args.out / f"{image.stem}.json", args)
        except Exception as error:  # one bad image must not stop the whole batch
            failed += 1
            print(f"[{n}/{len(todo)}] {image.name}: FAILED: {error}", flush=True)
            continue
        done += 1
        print(f"[{n}/{len(todo)}] {image.name}: ok", flush=True)

    print(f"Done: {done} new, {failed} failed. Results in {args.out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
