"""Where a case gets its PLONK and GLOBE results: the cache, or a live run that fills it.

The case session always reads stream results from cache files (the format of
streams/plonk.py and streams/globe.py). That works the same for every source:

- images that were run on the HPC; their results are in the cache folders.
- images run on a rented GPU for a demo (README): their results are in folders of their
  own, so they are never mixed with the HPC results the evaluation reads.
- later: a new image on a GPU machine. The configured command runs the frozen stream
  script on that one image and writes into the first cache folder; then the result is
  read from there like any other. Nothing in streams/ changes.

Configured in config.local.toml (paths per machine). A cache is one folder or a list of
folders, searched in order:

    [streams]
    plonk_cache = ["C:/Users/me/thesis_data/plonk/PLONK_YFCC_4f358d09_n1000",
                   "C:/Users/me/thesis_data/demo/plonk"]
    globe_cache = "C:/Users/me/thesis_data/globe/globe_original_v1_a8fa8464"
    # Optional, on a machine with the models; {images} = a folder with the one image,
    # {out} = the first cache folder above:
    # plonk_command = "/home/me/envs/plonk-env/bin/python -m streams.plonk --images {images} --out {out}"
    # globe_command = "/home/me/envs/vllm-env/bin/python -m streams.globe --images {images} --out {out} --base-url http://127.0.0.1:8000/v1 ..."

A cached result is matched on the image's SHA-256, not its file name, so a renamed or
uploaded copy of the same image still finds its result, and a different image with the
same name never does.
"""

import hashlib
import json
import shlex
import shutil
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from cases.config import CONFIG_FILE

STREAMS = ("plonk", "globe")


@dataclass(frozen=True)
class StreamConfig:
    caches: dict[str, list[Path]]      # stream -> cache folders, searched in order
    commands: dict[str, str | None]    # stream -> live command template, or None


def _folders(value: str | list[str]) -> list[Path]:
    """One folder or a list of folders, as written in the config."""
    values = [value] if isinstance(value, str) else value
    return [Path(v).expanduser() for v in values]


def load_stream_config(config_file: Path = CONFIG_FILE) -> StreamConfig:
    """The [streams] section of config.local.toml."""
    with config_file.open("rb") as f:
        section = tomllib.load(f).get("streams")
    if not section:
        raise ValueError(f"{config_file.name} has no [streams] section with the cache folders "
                         "(see cases/streams.py)")
    return StreamConfig(caches={s: _folders(section[f"{s}_cache"]) for s in STREAMS},
                        commands={s: section.get(f"{s}_command") for s in STREAMS})


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def find_cached(cache: Path, image_sha256: str, name_hint: str | None = None) -> Path | None:
    """The result file in `cache` for the image with this hash, or None.

    Tries <name_hint>.json first (the usual case: the cache is named after the image);
    otherwise reads every result file's image hash.
    """
    if not cache.is_dir():
        return None
    candidates = [cache / f"{name_hint}.json"] if name_hint else []
    candidates += sorted(cache.glob("*.json"))
    for path in candidates:
        if not path.exists():
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue  # not a result file (or a half-written one)
        if record.get("image", {}).get("sha256") == image_sha256:
            return path
    return None


def find_in_caches(caches: list[Path], image_sha256: str,
                   name_hint: str | None = None) -> Path | None:
    """The result file for this image in the first of `caches` that has one, or None."""
    for cache in caches:
        path = find_cached(cache, image_sha256, name_hint)
        if path is not None:
            return path
    return None


def run_live(command: str, image: Path, out: Path) -> None:
    """Run a stream's command on one image; it writes its result into `out`.

    The stream scripts work on a folder of images, so the image is copied alone into a
    temporary folder. The command runs without a shell (shlex splits it), so nothing in a
    file name can be read as a shell command.
    """
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy2(image, Path(folder) / image.name)
        args = [part.format(images=folder, out=str(out)) for part in shlex.split(command)]
        subprocess.run(args, check=True)


def stream_results(image: Path, config: StreamConfig) -> dict[str, Path]:
    """The PLONK and GLOBE result files for an image: from the cache, else a live run.

    Raises LookupError naming the streams that have no result and no live command.
    """
    image_sha = sha256_bytes(image.read_bytes())
    found, missing = {}, []
    for stream in STREAMS:
        caches = config.caches[stream]
        path = find_in_caches(caches, image_sha, image.stem)
        if path is None and config.commands[stream]:
            run_live(config.commands[stream], image, caches[0])
            path = find_cached(caches[0], image_sha, image.stem)
        if path is None:
            missing.append(stream)
        else:
            found[stream] = path
    if missing:
        raise LookupError(f"no cached {' and '.join(missing).upper()} result for this image, "
                          "and no live command configured (config.local.toml, [streams])")
    return found
