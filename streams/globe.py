"""GLOBE stream: ask a local GLOBE (vLLM) server where an image was taken.

Returns GLOBE's reasoning and its country/city prediction; no clues (see CLAUDE.md,
GLOBE pilot result). Runs on the HPC inside the vLLM environment, next to the server
(see jobs/globe.sbatch):

    python -m streams.globe --images DIR --out DIR --base-url http://127.0.0.1:PORT/v1 ...

Results are cached: an image that already has a result file in --out is skipped, so
every image is sent to GLOBE only once.
"""

import argparse
import base64
import hashlib
import json
import mimetypes
import re
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_PROMPT = REPO / "prompts" / "globe_original_v1.txt"
DEFAULT_COUNTRY_INFO = REPO / "data" / "geonames" / "countryInfo.txt"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}

# The GLOBE README uses temperature 0.6 and max_tokens 512. We use 0 for determinism
# and 2048 so long reasoning is not cut off before the answer (pilot: never cut off).
TEMPERATURE = 0.0
SEED = 0
MAX_TOKENS = 2048
# Taken from the model's generation_config.json; set explicitly so it is visible and logged.
REPETITION_PENALTY = 1.05
SYSTEM_PROMPT = "You are a helpful assistant."  # same as the GLOBE README

# Hard constraint: nothing derived from the image may leave the machine.
ALLOWED_URL_PREFIXES = ("http://127.0.0.1", "http://localhost")

# Spellings GLOBE uses that differ from the GeoNames country names (lower case).
# Extend when a run reports an unknown country name.
ALIASES = {
    "usa": "US", "united states of america": "US", "america": "US",
    "uk": "GB", "england": "GB", "scotland": "GB", "wales": "GB",
    "northern ireland": "GB", "great britain": "GB", "britain": "GB",
    "russian federation": "RU", "czech republic": "CZ", "swaziland": "SZ",
    "ivory coast": "CI", "cote d'ivoire": "CI", "côte d'ivoire": "CI",
    "korea": "KR", "republic of korea": "KR", "holland": "NL",
    "macedonia": "MK", "burma": "MM", "east timor": "TL", "timor-leste": "TL",
    "cape verde": "CV", "türkiye": "TR", "vatican city": "VA", "uae": "AE",
    "palestine": "PS", "dr congo": "CD", "drc": "CD",
}


@dataclass
class GlobeResult:
    """GLOBE's answer, parsed. `country` is ISO-2; None when GLOBE gave none or it is unknown."""

    reasoning: str | None
    country_name: str | None
    country: str | None
    city: str | None
    parse_ok: bool
    # Why parse_ok is False, so a reader of the output sees what went wrong.
    problems: list[str] = field(default_factory=list)


def normalise_country_name(name: str) -> str:
    """Lower case, trimmed, without a final full stop or a leading "the".

    GeoNames writes "The Netherlands" while GLOBE may write "Netherlands" (and the
    other way round for e.g. "The Gambia"), so both sides are compared without "the".
    """
    name = name.strip().strip(".").strip().lower()
    return name.removeprefix("the ").strip()


def load_country_names(country_info: Path = DEFAULT_COUNTRY_INFO) -> dict[str, str]:
    """Map normalised country names (GeoNames countryInfo.txt + ALIASES) to ISO-2 codes."""
    names = {normalise_country_name(alias): iso for alias, iso in ALIASES.items()}
    for line in country_info.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        fields = line.split("\t")
        names[normalise_country_name(fields[4])] = fields[0]
    return names


def country_to_iso(name: str | None, names: dict[str, str]) -> str | None:
    """Return the ISO-2 code for a country name, or None if it is empty or unknown."""
    if not name:
        return None
    return names.get(normalise_country_name(name))


def _last_value(label: str, text: str) -> str | None:
    """Return the value after the last `label:` line in text, or None.

    The last one is taken because the reasoning may also mention "country:" before
    the final answer. Template placeholders like "[city name]" count as no value.
    """
    matches = re.findall(rf"{label}:\s*(.+)", text, flags=re.IGNORECASE)
    if not matches:
        return None
    value = matches[-1].strip().strip("*").strip()
    if not value or (value.startswith("[") and value.endswith("]")):
        return None
    return value


def parse_globe_output(text: str, names: dict[str, str]) -> GlobeResult:
    """Parse GLOBE's raw output (<think>...</think><answer>country: .. city: ..</answer>)."""
    problems = []

    # `(?:</think>|$)` also accepts reasoning that was cut off before its closing tag.
    think = re.search(r"<think>(.*?)(?:</think>|$)", text, flags=re.DOTALL)
    reasoning = think.group(1).strip() if think else None
    if reasoning is None:
        problems.append("no <think> reasoning")

    answer = re.search(r"<answer>(.*?)(?:</answer>|$)", text, flags=re.DOTALL)
    if answer is None:
        problems.append("no <answer> tags")
    # The prompt asks for the two lines "somewhere in your response", so without
    # <answer> tags we still look for them in the whole text.
    answer_text = answer.group(1) if answer else text

    country_name = _last_value("country", answer_text)
    city = _last_value("city", answer_text)
    country = country_to_iso(country_name, names)
    if country_name is None:
        problems.append("no country")
    elif country is None:
        problems.append(f"unknown country name: {country_name}")
    if city is None:
        problems.append("no city")

    return GlobeResult(reasoning, country_name, country, city, parse_ok=not problems,
                       problems=problems)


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


def ask_globe(image: Path, prompt_text: str, base_url: str, model_name: str,
              timeout_s: int = 300) -> dict:
    """Send one image + prompt to the local GLOBE server; return its JSON response."""
    if not base_url.startswith(ALLOWED_URL_PREFIXES):
        raise ValueError(f"Refusing non-local endpoint: {base_url}")

    mime, _ = mimetypes.guess_type(image.name)
    image_b64 = base64.b64encode(image.read_bytes()).decode("ascii")
    body = {
        "model": model_name,
        "temperature": TEMPERATURE,
        "seed": SEED,
        "max_tokens": MAX_TOKENS,
        "repetition_penalty": REPETITION_PENALTY,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "image_url",
                 "image_url": {"url": f"data:{mime or 'image/jpeg'};base64,{image_b64}"}},
                {"type": "text", "text": prompt_text},
            ]},
        ],
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    # An empty ProxyHandler means: never send this through a proxy, even if
    # HTTP_PROXY is set (on the HPC it is, for downloads).
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout_s) as response:
        return json.load(response)


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def run_one(image: Path, out_path: Path, args: argparse.Namespace,
            names: dict[str, str], prompt_text: str) -> GlobeResult:
    """Ask GLOBE about one image and write the full record (provenance + result) to out_path."""
    start = time.time()
    response = ask_globe(image, prompt_text, args.base_url, args.model_name)
    duration_s = time.time() - start

    choice = response["choices"][0]
    raw_output = choice["message"]["content"] or ""
    result = parse_globe_output(raw_output, names)
    if choice.get("finish_reason") == "length":
        result.parse_ok = False
        result.problems.append("output cut off at max_tokens")

    record = {
        "stream": "globe",
        "image": {"file": image.name, "sha256": sha256_file(image)},
        "model": {"dir": args.model_dir.name, "hf_commit": read_model_commit(args.model_dir),
                  "served_name": args.model_name, "server_reports": response.get("model")},
        "prompt": {"file": args.prompt.name, "sha256": sha256_file(args.prompt)},
        "settings": {"system_prompt": SYSTEM_PROMPT, "temperature": TEMPERATURE, "seed": SEED,
                     "max_tokens": MAX_TOKENS, "repetition_penalty": REPETITION_PENALTY,
                     "max_pixels": args.max_pixels},
        "software": {"vllm": _package_version("vllm")},
        # Different GPU types gave different answers for the same image and settings
        # (A40 vs L40: country changed in 9 of 50 pilot images), so the GPU is provenance.
        "hardware": {"gpu": args.gpu_name},
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "duration_s": round(duration_s, 2),
        "finish_reason": choice.get("finish_reason"),
        "usage": response.get("usage"),
        "raw_output": raw_output,
        "result": asdict(result),
    }
    # Write to a temporary file first and rename it when complete: a job that is
    # killed mid-write then leaves no half file that the cache would treat as done.
    tmp = out_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out_path)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--images", type=Path, required=True, help="folder with images")
    parser.add_argument("--out", type=Path, required=True, help="folder for result files (cache)")
    parser.add_argument("--base-url", required=True, help="local server, e.g. http://127.0.0.1:8000/v1")
    parser.add_argument("--model-name", required=True, help="name the server serves the model under")
    parser.add_argument("--model-dir", type=Path, required=True, help="model folder, to log its commit")
    parser.add_argument("--max-pixels", type=int, required=True, help="server setting, logged only")
    parser.add_argument("--gpu-name", help="GPU the server runs on, logged only")
    parser.add_argument("--prompt", type=Path, default=DEFAULT_PROMPT)
    parser.add_argument("--country-info", type=Path, default=DEFAULT_COUNTRY_INFO)
    args = parser.parse_args()

    names = load_country_names(args.country_info)
    # strip() so a trailing newline in the file doesn't change what the model sees;
    # the logged hash is taken over the file itself, so it identifies the prompt version.
    prompt_text = args.prompt.read_text(encoding="utf-8").strip()
    args.out.mkdir(parents=True, exist_ok=True)

    images = sorted(p for p in args.images.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
    done = skipped = failed = not_parsed = 0
    for n, image in enumerate(images, start=1):
        out_path = args.out / f"{image.stem}.json"
        if out_path.exists():
            skipped += 1
            continue
        try:
            result = run_one(image, out_path, args, names, prompt_text)
        except Exception as error:  # one bad image must not stop the whole batch
            failed += 1
            print(f"[{n}/{len(images)}] {image.name}: FAILED: {error}", flush=True)
            continue
        done += 1
        if not result.parse_ok:
            not_parsed += 1
        status = "ok" if result.parse_ok else f"parse problems: {result.problems}"
        print(f"[{n}/{len(images)}] {image.name}: {result.country} / {result.city} ({status})",
              flush=True)

    print(f"Done: {done} new, {skipped} cached, {failed} failed, "
          f"{not_parsed} with parse problems. Results in {args.out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
