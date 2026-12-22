"""The true location of a benchmark image, shown after the final verdict.

Only for the journalist sessions and test runs on benchmark images, so the result can be
discussed right away (CLAUDE.md: the human gives the final verdict; the truth comes after
it, so it cannot influence it). Switched on per machine in config.local.toml:

    show_truth = true
    truth_files = ["C:/Users/me/thesis_data/benchmark/pool.csv",
                   "C:/Users/me/Downloads/osv5m_pilot50/manifest.csv"]

A truth file is a CSV with an `id` column (the image's file name without extension, as
in the stream caches) and `lat`/`lon` or `latitude`/`longitude`.
"""

import csv
import tomllib
from dataclasses import dataclass
from pathlib import Path

from shapely.geometry import Point

from cases.config import CONFIG_FILE
from sdss.shapes import distance_between_km


@dataclass(frozen=True)
class Truth:
    image_id: str
    lat: float
    lon: float


def truth_settings(config_file: Path = CONFIG_FILE) -> tuple[bool, list[Path]]:
    """(show_truth, truth files) from config.local.toml; off when not set."""
    with config_file.open("rb") as f:
        config = tomllib.load(f)
    return (bool(config.get("show_truth", False)),
            [Path(p).expanduser() for p in config.get("truth_files", [])])


def find_truth(image_id: str, files: list[Path]) -> Truth | None:
    """The true location of one image, from the first truth file that has it."""
    for path in files:
        if not path.exists():
            continue
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                if row.get("id") == image_id:
                    lat = row.get("lat") or row.get("latitude")
                    lon = row.get("lon") or row.get("longitude")
                    return Truth(image_id, float(lat), float(lon))
    return None


def distance_to_km(truth: Truth, geometry) -> float:
    """Distance from the true location to a shape; 0 if it lies inside."""
    return distance_between_km(Point(truth.lon, truth.lat), geometry)
