"""Where a case gets its PLONK and GLOBE results: the cache, or a live run.

The case session always reads stream results from cache files (the format of
streams/plonk.py and streams/globe.py). That works the same for every source:

- images that were run on the HPC; their results are in the cache folders.
- a new image: the frozen stream scripts run on it, on a rented GPU server over SSH
  (cases/remote_stream.py) or with a command on this machine. The results go to the live
  folder, never to the cache folders: the evaluation reads only those, and live results
  can differ from the HPC's. Nothing in streams/ changes.

Configured in config.local.toml (paths per machine). A cache is one folder or a list of
folders, searched in order:

    [streams]
    plonk_cache = "C:/Users/me/thesis_data/plonk/PLONK_YFCC_4f358d09_n1000"
    globe_cache = "C:/Users/me/thesis_data/globe/globe_original_v1_a8fa8464"
    # Optional: results of live runs, in its subfolders plonk and globe; searched last.
    live_folder = "C:/Users/me/thesis_data/demo"
    # Optional: the rented GPU server that runs new images (change it per server).
    server = "ubuntu@1.2.3.4"
    # Or, on a machine with the models; {images} = a folder with the one image,
    # {out} = the stream's subfolder of the live folder:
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
from cases.remote_stream import StreamError, run_streams

STREAMS = ("plonk", "globe")


@dataclass(frozen=True)
class StreamConfig:
    caches: dict[str, list[Path]]      # stream -> cache folders, searched in order
    commands: dict[str, str | None]    # stream -> live command template, or None
    live_folder: Path | None = None    # results of live runs, one subfolder per stream
    server: str | None = None          # "user@address" of the rented GPU server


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
    commands = {s: section.get(f"{s}_command") for s in STREAMS}
    live_folder, server = section.get("live_folder"), section.get("server")
    if (server or any(commands.values())) and not live_folder:
        raise ValueError(f"{config_file.name}: live runs need a live_folder in [streams] "
                         "(see cases/streams.py)")
    return StreamConfig(caches={s: _folders(section[f"{s}_cache"]) for s in STREAMS},
                        commands=commands, server=server,
                        live_folder=Path(live_folder).expanduser() if live_folder else None)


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
        try:
            subprocess.run(args, check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            raise StreamError(f"the live run failed: {error}") from error


def stream_results(image: Path, config: StreamConfig, live: bool = True) -> dict[str, Path]:
    """The PLONK and GLOBE result files for an image: from the cache, else a live run.

    live: False for the evaluation: only the cache folders, no live results or runs.
    Raises LookupError naming the streams that have no result and no way to run, and
    StreamError when a live run fails.
    """
    image_sha = sha256_bytes(image.read_bytes())
    live_folder = config.live_folder if live else None

    def find(stream: str) -> Path | None:
        folders = config.caches[stream] + ([live_folder / stream] if live_folder else [])
        return find_in_caches(folders, image_sha, image.stem)

    missing = [s for s in STREAMS if find(s) is None]
    if missing and live_folder:
        if config.server:
            run_streams(image, missing, config.server, live_folder)
        else:
            for stream in missing:
                if config.commands[stream]:
                    run_live(config.commands[stream], image, live_folder / stream)
    found = {s: find(s) for s in STREAMS}
    missing = [s for s in STREAMS if found[s] is None]
    if missing:
        raise LookupError(f"no cached {' and '.join(s.upper() for s in missing)} result for this image, "
                          "and no live run configured (config.local.toml, [streams])")
    return found
