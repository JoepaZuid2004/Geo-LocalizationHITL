"""Where case data lives: read from config.local.toml in the repo root (gitignored).

Case images, claims, sources and the case database are sensitive and stay out of the
repo (CLAUDE.md, Hard constraints), so their folder is set per machine:

    # config.local.toml
    case_dir = "C:/Users/me/thesis_data/cases"

TOML rather than YAML because Python reads TOML with its standard library (tomllib),
so no extra dependency is needed.

The environment variable GEOHITL_CONFIG points to another config file instead. The tests
use it (tests/conftest.py), so they never read or write the real case data on this
machine and give the same result on a fresh clone.
"""

import os
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONFIG_FILE = Path(os.environ.get("GEOHITL_CONFIG") or REPO / "config.local.toml")


def case_dir(config_file: Path = CONFIG_FILE) -> Path:
    """The folder that holds cases.sqlite and one sub-folder per case."""
    if not config_file.exists():
        raise FileNotFoundError(f"{config_file} not found; create it with a line like "
                                'case_dir = "C:/Users/me/thesis_data/cases"')
    with config_file.open("rb") as f:
        folder = Path(tomllib.load(f)["case_dir"]).expanduser()
    if folder.resolve().is_relative_to(REPO):
        # A folder inside the repo could end up in git with sensitive case data.
        raise ValueError(f"case_dir {folder} lies inside the repository; choose a folder "
                         "outside it")
    return folder
