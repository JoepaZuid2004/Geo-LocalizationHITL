"""Run PLONK and GLOBE for one new image on the rented GPU server, over SSH.

For demos (README, "Running the models on a rented GPU"): the server has the models, the
app runs on the laptop. The image goes to a folder of its own on the server, the frozen
stream scripts run on it, the result files come back into the live folder, and the
server's folder is deleted, also when something failed.

SSH runs without questions (BatchMode), as nobody can type a passphrase behind the app: a
key with a passphrase must be loaded in the ssh-agent first. Log in by hand once per new
server, so SSH knows it.
"""

import hashlib
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

REPO_DIR = "~/Geo-LocalizationHITL"
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png")  # what the stream scripts read
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
TIMEOUT_S = 300
SSH_FAILED = 255  # ssh's own exit code; any other code comes from the command it ran
SEND_LOG = "sent_images.log"

# Offline, so no model library contacts the internet while it handles an image.
ENVIRONMENT = "HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 DO_NOT_TRACK=1"
GPU_NAME = '"$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"'
# The same settings as the HPC jobs (jobs/plonk.sbatch, jobs/globe.sbatch).
COMMANDS = {
    "plonk": "~/envs/plonk-env/bin/python -m streams.plonk --n-samples 1000",
    "globe": "~/envs/vllm-env/bin/python -m streams.globe --base-url http://127.0.0.1:8001/v1 "
             "--model-name globe --model-dir ~/models/GLOBE-Qwen2.5VL-7B --max-pixels 1003520",
}


class StreamError(RuntimeError):
    """A live run failed; the message can be shown to the user."""


def program(name: str) -> str:
    """ssh or scp. On Windows always Windows' own: the one that comes with Git cannot use
    the Windows ssh-agent."""
    windows = Path(os.environ.get("SystemRoot", "")) / "System32" / "OpenSSH" / f"{name}.exe"
    return str(windows) if windows.is_file() else name


def run(args: list[str]) -> None:
    """Run ssh or scp; StreamError with the last lines of its output if it fails."""
    try:
        done = subprocess.run([program(args[0]), *SSH_OPTIONS, *args[1:]], timeout=TIMEOUT_S,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except FileNotFoundError as error:
        raise StreamError(f"{args[0]} is not installed on this computer") from error
    except subprocess.TimeoutExpired as error:
        raise StreamError(f"no answer from the server within {TIMEOUT_S} s") from error
    if done.returncode:
        output = "\n".join((done.stdout + done.stderr).strip().splitlines()[-5:])
        problem = "the server could not be reached" if done.returncode == SSH_FAILED \
            else "the run on the server failed"
        raise StreamError(f"{problem}: {output}")


def run_streams(image: Path, streams: list[str], server: str, live_folder: Path,
                run=run) -> None:
    """Run `streams` on the server; the results go to <live_folder>/<stream>/<id>.json.

    server: "user@address".
    run: runs one ssh or scp command, replaceable in tests.
    """
    if not re.fullmatch(r"\w[\w.-]*@\w[\w.-]*", server):
        raise ValueError(f'server must look like "ubuntu@1.2.3.4", not {server!r}')
    suffix = image.suffix.lower()
    if suffix not in IMAGE_SUFFIXES:
        raise ValueError(f"the streams read {', '.join(IMAGE_SUFFIXES)} images, not {suffix!r}")
    # Named after its content, never after the user's file name: that name could tell
    # something about the case, or contain characters the server's shell would act on.
    data = image.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    name = sha256[:16]
    remote = f"live/{name}"  # relative to the home folder, for ssh and scp alike

    live_folder.mkdir(parents=True, exist_ok=True)
    with (live_folder / SEND_LOG).open("a", encoding="utf-8") as log:  # what, where, when
        log.write(f"{datetime.now(timezone.utc).isoformat()} {server} "
                  f"image sha256={sha256} bytes={len(data)}\n")
    try:
        run(["ssh", server, f"mkdir -p {remote}/images"])
        run(["scp", str(image), f"{server}:{remote}/images/{name}{suffix}"])
        for stream in streams:
            run(["ssh", server,
                 f"cd {REPO_DIR} && {ENVIRONMENT} {COMMANDS[stream]} --images ~/{remote}/images "
                 f"--out ~/{remote}/{stream} --gpu-name {GPU_NAME}"])
            folder = live_folder / stream
            folder.mkdir(exist_ok=True)
            # Under another name until it is complete: a broken copy is never read.
            part = folder / f"{name}.part"
            run(["scp", f"{server}:{remote}/{stream}/{name}.json", str(part)])
            part.replace(folder / f"{name}.json")
    except StreamError:
        try:
            run(["ssh", server, f"rm -rf {remote}"])
        except StreamError:
            pass  # the first error says what went wrong
        raise
    run(["ssh", server, f"rm -rf {remote}"])
