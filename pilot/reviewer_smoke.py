"""Reviewer smoke test, step 2 (HPC): ask the reviewer model about a few images, 3 times each.

For every image with a summary (from pilot/reviewer_summaries.py) the reviewer gets the
system prompt, the image and the summary, three times in a row. The script reports:

- identical:   are the three answers byte-identical? (hard requirement: determinism)
- sections:    are all five headings there, in order?
- strong:      did it use "strength: strong"? (not allowed: only the journalist sets that)
- area line:   is there an "Area to check: ..., ..." line?

Whether its "possibly overlooked" features are really in the image is checked by hand.
Runs in the vLLM environment (standard library only), next to the server:

    python -m pilot.reviewer_smoke --images DIR --summaries DIR --out DIR --base-url ...
"""

import argparse
import base64
import json
import mimetypes
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from streams.globe import ALLOWED_URL_PREFIXES, read_model_commit, sha256_file

REPO = Path(__file__).resolve().parent.parent
DEFAULT_PROMPT = REPO / "prompts" / "reviewer_v1.txt"
REPEATS = 3

TEMPERATURE = 0.0
SEED = 0
MAX_TOKENS = 1500
# Gemma 4's own reasoning step is switched off: the answer sections already ask for the
# reasons, and a hidden reasoning step makes answers longer and slower.
CHAT_TEMPLATE_KWARGS = {"enable_thinking": False}

SECTIONS = ["## Known so far", "## Possibly overlooked", "## Suggested evidence",
            "## Next check", "## Best guess"]


def ask_reviewer(image: Path, summary: str, system_prompt: str, base_url: str,
                 model_name: str, timeout_s: int = 300) -> dict:
    """Send system prompt + image + summary to the local server; return its JSON response."""
    if not base_url.startswith(ALLOWED_URL_PREFIXES):
        raise ValueError(f"Refusing non-local endpoint: {base_url}")
    mime, _ = mimetypes.guess_type(image.name)
    image_b64 = base64.b64encode(image.read_bytes()).decode("ascii")
    body = {
        "model": model_name,
        "temperature": TEMPERATURE,
        "seed": SEED,
        "max_tokens": MAX_TOKENS,
        "chat_template_kwargs": CHAT_TEMPLATE_KWARGS,
        "messages": [
            {"role": "system", "content": system_prompt},
            # Image before text, as the Gemma 4 model card recommends.
            {"role": "user", "content": [
                {"type": "image_url",
                 "image_url": {"url": f"data:{mime or 'image/jpeg'};base64,{image_b64}"}},
                {"type": "text", "text": summary},
            ]},
        ],
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    # No proxy, ever: the request must stay on this machine (see streams/globe.py).
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout_s) as response:
        return json.load(response)


def strip_thought(text: str) -> str:
    """Remove Gemma 4's empty thought block, which it emits even with thinking off."""
    return re.sub(r"<\|channel>thought.*?<channel\|>", "", text, flags=re.DOTALL).strip()


def format_checks(text: str) -> dict:
    """The automatic format checks of one answer."""
    positions = [text.find(heading) for heading in SECTIONS]
    return {
        "sections_in_order": all(pos >= 0 for pos in positions) and positions == sorted(positions),
        "missing_sections": [h for h, pos in zip(SECTIONS, positions) if pos < 0],
        "uses_strong": bool(re.search(r"strength:\s*strong", text, flags=re.IGNORECASE)),
        "area_line": bool(re.search(r"^Area to check:\s*\S.*,\s*\S", text,
                                    flags=re.MULTILINE | re.IGNORECASE)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--images", type=Path, required=True, help="folder with the images")
    parser.add_argument("--summaries", type=Path, required=True, help="folder with <id>.txt")
    parser.add_argument("--out", type=Path, required=True, help="folder for the answers")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--model-dir", type=Path, required=True, help="to log its commit")
    parser.add_argument("--gpu-name", help="logged only")
    parser.add_argument("--prompt", type=Path, default=DEFAULT_PROMPT)
    parser.add_argument("--repeats", type=int, default=REPEATS,
                        help="runs per image; 2 is enough to see whether answers repeat")
    args = parser.parse_args()

    system_prompt = args.prompt.read_text(encoding="utf-8").strip()
    args.out.mkdir(parents=True, exist_ok=True)
    report = []
    for summary_file in sorted(args.summaries.glob("*.txt")):
        image = args.images / f"{summary_file.stem}.jpg"
        summary = summary_file.read_text(encoding="utf-8").strip()
        answers = []
        for run in range(1, args.repeats + 1):
            start = time.time()
            response = ask_reviewer(image, summary, system_prompt, args.base_url,
                                    args.model_name)
            duration_s = time.time() - start
            choice = response["choices"][0]
            raw = choice["message"]["content"] or ""
            answer = strip_thought(raw)
            answers.append(raw)
            record = {
                "image": {"file": image.name, "sha256": sha256_file(image)},
                "summary_sha256": sha256_file(summary_file),
                "model": {"dir": args.model_dir.name, "hf_commit": read_model_commit(args.model_dir),
                          "served_name": args.model_name},
                "prompt": {"file": args.prompt.name, "sha256": sha256_file(args.prompt)},
                "settings": {"temperature": TEMPERATURE, "seed": SEED, "max_tokens": MAX_TOKENS,
                             "chat_template_kwargs": CHAT_TEMPLATE_KWARGS},
                "hardware": {"gpu": args.gpu_name},
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "run": run,
                "duration_s": round(duration_s, 2),
                "finish_reason": choice.get("finish_reason"),
                "usage": response.get("usage"),
                "raw_output": raw,
                "answer": answer,
                "checks": format_checks(answer),
            }
            out_file = args.out / f"{summary_file.stem}_run{run}.json"
            out_file.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"{summary_file.stem} run {run}: {duration_s:.1f} s, "
                  f"{(response.get('usage') or {}).get('completion_tokens')} tokens, "
                  f"finish={choice.get('finish_reason')}", flush=True)

        checks = format_checks(strip_thought(answers[0]))
        report.append({"image": summary_file.stem,
                       "identical": len(set(answers)) == 1,
                       **checks})

    print("\nimage              identical  sections  strong  area_line")
    for row in report:
        print(f"{row['image']:<18} {str(row['identical']):<10} {str(row['sections_in_order']):<9} "
              f"{str(row['uses_strong']):<7} {row['area_line']}")
    (args.out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nAnswers and report.json in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
