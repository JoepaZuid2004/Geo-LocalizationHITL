"""The call to the AI reviewer: image + summary + the journalist's messages, one answer.

The reviewer runs on a GPU under our control (the HPC, or a rented A40 for the sessions)
behind vLLM's OpenAI-compatible server. From the laptop it is reached through an SSH
tunnel, so the address is always local (http://127.0.0.1:...); any other address is
refused, so nothing derived from the image can go to an outside API (CLAUDE.md, Hard
constraints). Standard library only, like streams/globe.py.

Configured in config.local.toml (no [reviewer] section: the interface shows the panel
as not connected):

    [reviewer]
    base_url = "http://127.0.0.1:8000/v1"
    model_name = "reviewer"               # the name vLLM serves it under
    model = "google/gemma-4-12B-it"
    model_commit = "43c9d014b231474fa7212dbb48a762566c2b255d"
    prompt = "prompts/reviewer_v1.txt"    # relative to the repo, or absolute

Each call is independent: the reviewer gets no earlier answers, only the summary of the
case as it stands and the journalist's messages so far. That keeps every answer
reproducible from what is in the audit trail.
"""

import base64
import hashlib
import json
import mimetypes
import time
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from cases.config import CONFIG_FILE, REPO
from streams.globe import ALLOWED_URL_PREFIXES

TEMPERATURE = 0.0
SEED = 0
MAX_TOKENS = 1500
# Gemma 4's own reasoning step is off: the sections already ask for the reasons, and
# hidden reasoning makes answers slower (as in the smoke test).
CHAT_TEMPLATE_KWARGS = {"enable_thinking": False}
SETTINGS = {"temperature": TEMPERATURE, "seed": SEED, "max_tokens": MAX_TOKENS,
            "chat_template_kwargs": CHAT_TEMPLATE_KWARGS}


@dataclass(frozen=True)
class ReviewerConfig:
    base_url: str
    model_name: str
    model: str
    model_commit: str | None
    prompt: Path


def load_reviewer_config(config_file: Path = CONFIG_FILE) -> ReviewerConfig | None:
    """The [reviewer] section of config.local.toml, or None if there is none."""
    if not config_file.exists():
        return None
    with config_file.open("rb") as f:
        section = tomllib.load(f).get("reviewer")
    if not section:
        return None
    prompt = Path(section.get("prompt", "prompts/reviewer_v1.txt"))
    return ReviewerConfig(section["base_url"], section["model_name"], section["model"],
                          section.get("model_commit"),
                          prompt if prompt.is_absolute() else REPO / prompt)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def plan(config: ReviewerConfig) -> dict:
    """The reviewer's plan for the audit trail (hadPlan): model, prompt and settings.
    A changed prompt or setting gives a new plan id."""
    prompt_sha = hashlib.sha256(config.prompt.read_bytes()).hexdigest()
    settings_sha = sha256_text(json.dumps(SETTINGS, sort_keys=True))
    return {"id": f"plan:reviewer@{prompt_sha[:12]}-{settings_sha[:12]}",
            "model": config.model, "model_commit": config.model_commit,
            "prompt": config.prompt.name, "prompt_sha256": prompt_sha, "settings": SETTINGS}


# The last line of the input: whether there is a message to answer. Code knows this for
# certain; when the prompt left it to the model, it often wrote "No message" while there
# was one (8 of 32 test images with reviewer_v2, 29 of 32 with reviewer_v3).
REPLY = 'Under "Answer to the journalist", reply to the journalist\'s last message.'
NO_REPLY = 'Under "Answer to the journalist", write "- No message."'


def user_text(summary: str, messages: list[str]) -> str:
    """The text the reviewer reads after the image: the summary, the journalist's messages
    in the order they were sent, and whether to reply (see REPLY)."""
    if not messages:
        return "\n".join([summary, "", NO_REPLY])
    lines = [summary, "", "Messages from the journalist (in order, the last one is new):"]
    lines += [f"- {message}" for message in messages]
    return "\n".join([*lines, "", REPLY])


def request_body(config: ReviewerConfig, system_prompt: str, image: Path, text: str) -> dict:
    mime, _ = mimetypes.guess_type(image.name)
    image_b64 = base64.b64encode(image.read_bytes()).decode("ascii")
    return {
        "model": config.model_name,
        **SETTINGS,
        "messages": [
            {"role": "system", "content": system_prompt},
            # Image before text, as the Gemma 4 model card recommends.
            {"role": "user", "content": [
                {"type": "image_url",
                 "image_url": {"url": f"data:{mime or 'image/jpeg'};base64,{image_b64}"}},
                {"type": "text", "text": text},
            ]},
        ],
    }


def ask(config: ReviewerConfig, image: Path, text: str, timeout_s: int = 300) -> dict:
    """One call. Returns {"answer", "finish_reason", "usage", "duration_s"}."""
    if not config.base_url.startswith(ALLOWED_URL_PREFIXES):
        raise ValueError(f"refusing a non-local reviewer endpoint: {config.base_url}")
    system_prompt = config.prompt.read_text(encoding="utf-8").strip()
    request = urllib.request.Request(
        config.base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(request_body(config, system_prompt, image, text)).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    # No proxy, ever: the request must go through the local tunnel only.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    start = time.time()
    with opener.open(request, timeout=timeout_s) as response:
        reply = json.load(response)
    choice = reply["choices"][0]
    return {"answer": choice["message"]["content"] or "",
            "finish_reason": choice.get("finish_reason"), "usage": reply.get("usage"),
            "duration_s": round(time.time() - start, 2)}
