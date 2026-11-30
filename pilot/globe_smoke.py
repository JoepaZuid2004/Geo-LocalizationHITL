"""Send one image to a local GLOBE (vLLM) server and save the raw answer.

Pilot code (may be thrown away). Runs on the HPC inside ~/envs/vllm-env, started by a
job script in jobs/. It only ever talks to a server on the same machine.
With --schema, the server is forced to answer in JSON that matches the schema
(guided decoding).
"""

import argparse
import base64
import hashlib
import json
import math
import mimetypes
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from openai import OpenAI
from PIL import Image

# The GLOBE README uses temperature 0.6 and max_tokens 512. We use 0 for determinism
# and 2048 so long reasoning is not cut off before the answer.
TEMPERATURE = 0.0
SEED = 0
MAX_TOKENS = 2048
# Taken from the model's generation_config.json. vLLM would apply it silently;
# setting it here makes it visible in the code and in the saved output.
REPETITION_PENALTY = 1.05
SYSTEM_PROMPT = "You are a helpful assistant."  # same as the GLOBE README

# From the model's preprocessor_config.json: images are cut into 14x14 patches and
# 2x2 patches are merged into one token, so sides are rounded to multiples of 28.
RESIZE_FACTOR = 28
MIN_PIXELS = 3136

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


def model_input_size(width: int, height: int, max_pixels: int) -> tuple[int, int]:
    """Return the (width, height) the image is resized to before the model sees it.

    Same algorithm as Qwen2.5-VL's `smart_resize`. Boxes from the model are in pixels
    of this resized image, so we need it to map boxes back onto the original.
    """
    f = RESIZE_FACTOR
    h_bar = max(f, round(height / f) * f)
    w_bar = max(f, round(width / f) * f)
    if h_bar * w_bar > max_pixels:
        beta = math.sqrt((height * width) / max_pixels)
        h_bar = math.floor(height / beta / f) * f
        w_bar = math.floor(width / beta / f) * f
    elif h_bar * w_bar < MIN_PIXELS:
        beta = math.sqrt(MIN_PIXELS / (height * width))
        h_bar = math.ceil(height * beta / f) * f
        w_bar = math.ceil(width * beta / f) * f
    return w_bar, h_bar


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--prompt", type=Path, required=True)
    parser.add_argument("--schema", type=Path, help="JSON schema; enables guided decoding")
    parser.add_argument("--tag", default="", help="suffix for the output file, e.g. run1")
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

    with Image.open(args.image) as img:
        width, height = img.size
    input_width, input_height = model_input_size(width, height, args.max_pixels)

    extra_kwargs = {}
    if args.schema:
        schema = json.loads(args.schema.read_text(encoding="utf-8"))
        # Standard OpenAI format (not vLLM's own `guided_json`), so the same code
        # also works against a llama.cpp server later.
        extra_kwargs["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": args.schema.stem.replace(".", "_"), "schema": schema},
        }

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
        **extra_kwargs,
    )
    duration_s = time.time() - start
    choice = response.choices[0]
    output_text = choice.message.content

    # Guided decoding should give valid JSON, but a cut-off answer (max_tokens) won't be.
    parsed = None
    if args.schema:
        try:
            parsed = json.loads(output_text)
        except json.JSONDecodeError:
            parsed = None

    record = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "image": {
            "file": args.image.name,
            "sha256": sha256_file(args.image),
            "width": width,
            "height": height,
            "model_input_width": input_width,
            "model_input_height": input_height,
        },
        "model": {
            "dir": args.model_dir.name,
            "hf_commit": read_model_commit(args.model_dir),
            "served_name": args.model_name,
        },
        "prompt": {"file": args.prompt.name, "sha256": sha256_file(args.prompt)},
        "schema": (
            {"file": args.schema.name, "sha256": sha256_file(args.schema)} if args.schema else None
        ),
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
        "output_text": output_text,
        "json_valid": (parsed is not None) if args.schema else None,
        "parsed": parsed,
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    suffix = f"_{args.tag}" if args.tag else ""
    out_path = args.out_dir / f"{args.image.stem}_{args.prompt.stem}{suffix}.json"
    # ensure_ascii=False keeps non-Latin text (e.g. Greek signs) readable in the file.
    out_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    print(output_text)
    print(f"\nSaved to {out_path} ({duration_s:.1f} s, finish_reason={choice.finish_reason})")
    if args.schema:
        print(f"JSON valid: {parsed is not None}")
    if choice.finish_reason == "length":
        print("WARNING: output hit max_tokens and was cut off.")


if __name__ == "__main__":
    main()
