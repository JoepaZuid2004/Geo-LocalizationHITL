"""Smoke test: send one image to a local GLOBE (vLLM) server and save the raw answer.

Pilot code (may be thrown away). Runs on the HPC inside ~/envs/vllm-env, started by
jobs/globe_smoke.sbatch. It only ever talks to a server on the same machine.
"""

import argparse
import base64
import hashlib
import json
import mimetypes
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from openai import OpenAI

# The GLOBE README uses temperature 0.6 and max_tokens 512. We use 0 for determinism
# and 2048 so long reasoning is not cut off before the <answer> tag.
TEMPERATURE = 0.0
SEED = 0
MAX_TOKENS = 2048
# Taken from the model's generation_config.json. vLLM would apply it silently;
# setting it here makes it visible in the code and in the saved output.
REPETITION_PENALTY = 1.05
SYSTEM_PROMPT = "You are a helpful assistant."  # same as the GLOBE README

# Hard constraint: nothing derived from the image may leave the machine.
ALLOWED_URL_PREFIXES = ("http://127.0.0.1", "http://localhost")


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hash of a file's bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_model_commit(model_dir: Path) -> str | None:
    """Return the Hugging Face commit hash that `hf download` stored, or None."""
    # `hf download --local-dir` keeps one .metadata file per file; line 1 is the commit.
    meta = model_dir / ".cache" / "huggingface" / "download" / "config.json.metadata"
    if not meta.exists():
        return None
    return meta.read_text(encoding="utf-8").splitlines()[0].strip()


def image_to_data_url(path: Path) -> str:
    """Encode an image file as a base64 data URL, the format the chat API accepts."""
    mime, _ = mimetypes.guess_type(path.name)
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime or 'image/jpeg'};base64,{encoded}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--prompt", type=Path, required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--max-pixels", type=int, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    if not args.base_url.startswith(ALLOWED_URL_PREFIXES):
        raise SystemExit(f"Refusing non-local endpoint: {args.base_url}")

    # strip() so a trailing newline in the file doesn't change what the model sees;
    # the hash is taken over the file itself, so it identifies the prompt version.
    prompt_text = args.prompt.read_text(encoding="utf-8").strip()

    client = OpenAI(api_key="EMPTY", base_url=args.base_url, timeout=300)

    start = time.time()
    response = client.chat.completions.create(
        model=args.model_name,
        temperature=TEMPERATURE,
        seed=SEED,
        max_tokens=MAX_TOKENS,
        extra_body={"repetition_penalty": REPETITION_PENALTY},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image_to_data_url(args.image)}},
                    {"type": "text", "text": prompt_text},
                ],
            },
        ],
    )
    duration_s = time.time() - start
    choice = response.choices[0]

    record = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "image": {"file": args.image.name, "sha256": sha256_file(args.image)},
        "model": {
            "dir": args.model_dir.name,
            "hf_commit": read_model_commit(args.model_dir),
            "served_name": args.model_name,
        },
        "prompt": {"file": args.prompt.name, "sha256": sha256_file(args.prompt)},
        "settings": {
            "system_prompt": SYSTEM_PROMPT,
            "temperature": TEMPERATURE,
            "seed": SEED,
            "max_tokens": MAX_TOKENS,
            "repetition_penalty": REPETITION_PENALTY,
            "max_pixels": args.max_pixels,
        },
        "software": {"vllm": version("vllm"), "openai": version("openai")},
        "finish_reason": choice.finish_reason,
        "usage": {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
        },
        "duration_s": round(duration_s, 2),
        "output_text": choice.message.content,
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.out_dir / f"{args.image.stem}_globe_original_v1.json"
    # ensure_ascii=False keeps non-Latin text (e.g. Greek signs) readable in the file.
    out_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    print(choice.message.content)
    print(f"\nSaved to {out_path} ({duration_s:.1f} s, finish_reason={choice.finish_reason})")
    if choice.finish_reason == "length":
        print("WARNING: output hit max_tokens and was cut off.")


if __name__ == "__main__":
    main()
