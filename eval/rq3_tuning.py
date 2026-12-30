"""Try the AI-layer parameters on the validation set (rq3_protocol.md, section 1).

Every combination of the grid gets a fused search map per image. The rule for choosing:
calibration first (the 50% and 90% regions hold the truth in about 50% and 90% of the
images), then the smallest 90% region. The distance error is shown, never used to choose.
This script only reports; a person changes sdss/parameters.py.

    uv run python -m eval.rq3_tuning --round 3 --truth C:\\Users\\joepb\\thesis_data\\validationpackage\\truth.csv \\
        --screening-log C:\\Users\\joepb\\thesis_data\\benchmark\\screening_log.csv \\
        --out C:\\Users\\joepb\\thesis_data\\rq3\\tuning_round3.csv
"""

import argparse
import csv
import json
import random
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from itertools import product
from pathlib import Path
from statistics import median

import h3
import numpy as np

from cases.streams import load_stream_config
from eval.rq3_export import World, mean_in_cell, read_truth, refuse_test_images
from sdss import parameters as p
from sdss.grid import cell_centre, cell_centres, cell_of, distance_km, distances_km
from sdss.layers import globe_layer

# Round -> all combinations of PLONK bandwidth (km), AI-layer minimum, GLOBE decay (km).
GRIDS = {1: list(product((100.0, 250.0, 500.0, 1000.0), (0.0001, 0.001, 0.01),
                         (250.0, 500.0, 1000.0))),
         2: list(product((750.0, 1000.0, 1500.0), (0.002, 0.003, 0.005, 0.01),
                         (250.0, 500.0, 1000.0)))}
GRIDS[3] = GRIDS[2]  # again, with the land layer (1 and 2 were run before it existed)
CURRENT = (p.PLONK_BANDWIDTH_KM, p.PLONK_MIN_VALUE, p.GLOBE_DECAY_KM)

MARGIN = 0.05  # how far a coverage may lie from its nominal level
FOLDS = 5
SEED = 0


# --- one image, all combinations --------------------------------------------------------

def plonk_densities(lats: list[float], lons: list[float], cell_lats: np.ndarray,
                    cell_lons: np.ndarray, bandwidths: list[float]) -> dict[float, np.ndarray]:
    """plonk_layer without a minimum, for several bandwidths from one distance table.

    Only for speed: 2,000 cells at a time stay in the processor's own memory. The samples
    are added in the same groups of 100, so the values are exactly those of plonk_layer.
    """
    sample_lats, sample_lons = np.asarray(lats, float), np.asarray(lons, float)
    density = {b: np.zeros(len(cell_lats)) for b in bandwidths}
    for first in range(0, len(cell_lats), 2000):
        block = slice(first, first + 2000)
        for start in range(0, len(sample_lats), 100):
            part = slice(start, start + 100)
            km = distances_km(cell_lats[block, None], cell_lons[block, None],
                              sample_lats[None, part], sample_lons[None, part])
            for b in bandwidths:
                density[b][block] += np.exp(-0.5 * (km / b) ** 2).sum(axis=1)
    return {b: values / values.max() for b, values in density.items()}



def measure(plonk: np.ndarray, globe: np.ndarray, land: np.ndarray, areas: np.ndarray,
            truth: int) -> dict:
    """Regions of the fused map, as sdss/fusion.py makes them, in numpy for speed.

    plonk, globe, land: layer values per cell; areas: km² per cell; truth: index of its cell.
    """
    scores = np.log(plonk) + np.log(globe) + np.log(land)
    share = np.exp(scores - scores.max())
    share /= share.sum()
    # Per distinct value: the total share of all cells that are strictly more likely.
    values, group = np.unique(-share, return_inverse=True)
    totals = np.bincount(group, weights=share, minlength=len(values))
    level = (np.cumsum(totals) - totals)[group]
    row = {"tops": np.flatnonzero(np.isclose(share, share.max(), rtol=1e-9, atol=0))}
    for label, mass in (("50", p.INNER_REGION), ("90", p.OUTER_REGION)):
        row[f"in{label}"] = bool(level[truth] < mass)
        row[f"area{label}"] = float(areas[level < mass].sum())
    return row


class Tuner:
    """The fixed data, and GLOBE's layers: few countries and cities, many combinations."""

    def __init__(self, grid: list[tuple]) -> None:
        self.grid = grid
        self.world = World()
        self.centres = cell_centres(self.world.cells)
        self.areas = np.array([h3.cell_area(c, unit="km^2") for c in self.world.cells])
        self.land = np.array([self.world.land.values[c] for c in self.world.cells])
        self.index = {cell: i for i, cell in enumerate(self.world.cells)}
        self.globe = lru_cache(maxsize=64)(self._globe)

    def _globe(self, country: str, city: str | None, decay: float) -> tuple[np.ndarray, dict]:
        w = self.world
        # minimum=0 here, applied per combination below: same result, one computation.
        layer = globe_layer(country, city, w.cells, w.cell_countries, w.shapes, w.gazetteer,
                            minimum=0.0, decay_km=decay)
        return np.array([layer.values[c] for c in w.cells]), layer.details

    def rows(self, image: dict, plonk: dict, globe: dict) -> list[dict]:
        w, result = self.world, globe["result"]
        lats, lons = plonk["samples"]["lat"], plonk["samples"]["lon"]
        truth = self.index[cell_of(image["lat"], image["lon"])]
        plonk_values = plonk_densities(lats, lons, *self.centres,
                                       sorted({bandwidth for bandwidth, _, _ in self.grid}))

        @lru_cache(maxsize=None)
        def point_in(cell: str) -> tuple[float, float]:
            return mean_in_cell(lats, lons, cell) or cell_centre(cell)

        rows = []
        for bandwidth, minimum, decay in self.grid:
            raw, details = self.globe(result["country"], result["city"], decay)
            globe_values = np.maximum(raw, minimum)
            found = measure(np.maximum(plonk_values[bandwidth], minimum), globe_values,
                            self.land, self.areas, truth)
            # The top-cell rule of rq3_export.fused_point: a tie goes to GLOBE.
            tops = found.pop("tops")
            top = w.cells[max(tops, key=lambda i: globe_values[i])]
            city = details["city_match"]
            lon, lat = (city["lon"], city["lat"]) if city and city["cell"] == top \
                else point_in(top)
            country = w.shapes.country_at(lat, lon)
            rows.append({"id": image["id"], "bandwidth_km": bandwidth, "minimum": minimum,
                         "decay_km": decay, **found,
                         "error_km": distance_km(image["lat"], image["lon"], lat, lon),
                         "country_correct": bool(country) and country.iso == image["country"]})
        return rows


# --- choosing (protocol, section 1) -------------------------------------------------------

def summarise(rows: list[dict]) -> dict:
    """One combination over a set of images."""
    n = len(rows)
    return {"cover50": sum(r["in50"] for r in rows) / n,
            "cover90": sum(r["in90"] for r in rows) / n,
            "area50": median(r["area50"] for r in rows),
            "area90": median(r["area90"] for r in rows),
            "error_km": median(r["error_km"] for r in rows),
            "country": sum(r["country_correct"] for r in rows) / n}


def miss(summary: dict) -> float:
    """The larger of the two distances between coverage and nominal level."""
    return max(abs(summary["cover50"] - p.INNER_REGION),
               abs(summary["cover90"] - p.OUTER_REGION))


def choose(table: dict[tuple, dict]) -> tuple | None:
    """The calibrated combination with the smallest 90% region; None if none qualifies."""
    # The tiny extra keeps exactly 5 points inside despite rounding (0.55 - 0.5 > 0.05).
    fits = [c for c in table if miss(table[c]) <= MARGIN + 1e-9]
    return min(fits, key=lambda c: (table[c]["area90"], table[c]["area50"], c)) if fits else None


def closest(table: dict[tuple, dict]) -> tuple:
    """The combination nearest to both nominal levels, for when none qualifies."""
    return min(table, key=lambda c: (round(miss(table[c]), 9), table[c]["area90"], c))


def tabulate(by_combination: dict[tuple, dict[str, dict]], ids: list[str]) -> dict[tuple, dict]:
    return {c: summarise([rows[i] for i in ids]) for c, rows in by_combination.items()}


def folds(ids: list[str], k: int = FOLDS, seed: int = SEED) -> list[list[str]]:
    """The images in k random parts of (almost) equal size, always the same ones."""
    shuffled = sorted(ids)
    random.Random(seed).shuffle(shuffled)
    return [shuffled[i::k] for i in range(k)]


# --- all images ----------------------------------------------------------------------------

_tuner: Tuner | None = None  # per process, set by _start


def _start(grid: list[tuple]) -> None:
    global _tuner
    _tuner = Tuner(grid)


def _run(job: tuple[dict, Path, Path]) -> list[dict]:
    image, plonk_file, globe_file = job
    return _tuner.rows(image, json.loads(plonk_file.read_text(encoding="utf-8")),
                       json.loads(globe_file.read_text(encoding="utf-8")))


def line(combination: tuple, s: dict, note: str = "") -> str:
    bandwidth, minimum, decay = combination
    return (f"{bandwidth:>9.0f} {minimum:>8} {decay:>6.0f} | {s['cover50']:>5.0%} {s['cover90']:>5.0%}"
            f" | {s['area50'] / 1e6:>7.2f} {s['area90'] / 1e6:>7.2f} | {s['error_km']:>6.0f}"
            f" {s['country']:>5.0%} {note}")


def report(by_combination: dict[tuple, dict[str, dict]], ids: list[str]) -> None:
    table = tabulate(by_combination, ids)
    chosen = choose(table)
    print(f"\n{len(ids)} images. Areas in million km2; best calibrated first.")
    print("bandwidth  minimum  decay | in50  in90 |  area50  area90 | err km country")
    for c in sorted(table, key=lambda c: miss(table[c])):
        note = "  <- chosen" if c == chosen else "  (current)" if c == CURRENT else ""
        print(line(c, table[c], note))
    print(f"\nChosen by the rule: {chosen or 'none qualifies'}"
          + ("" if chosen else f"; closest: {closest(table)}"))

    print(f"\n{FOLDS}-fold check: chosen on the other parts, measured on this one")
    for part in folds(ids):
        others = tabulate(by_combination, [i for i in ids if i not in set(part)])
        choice = choose(others)
        print(line(choice or closest(others), tabulate(by_combination, part)[choice or closest(others)],
                   "" if choice else "  (none qualified: closest)"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--screening-log", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--round", type=int, choices=GRIDS, required=True)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()

    images = read_truth(args.truth)
    refuse_test_images(images, args.screening_log)  # tuning never sees a test image
    caches = load_stream_config().caches
    jobs = [(image, *(caches[s][0] / f"{image['id']}.json" for s in ("plonk", "globe")))
            for image in images]
    grid = GRIDS[args.round]
    with ProcessPoolExecutor(args.workers, initializer=_start, initargs=(grid,)) as pool:
        rows = [row for part in pool.map(_run, jobs) for row in part]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    by_combination: dict[tuple, dict[str, dict]] = {c: {} for c in grid}
    for row in rows:
        by_combination[row["bandwidth_km"], row["minimum"], row["decay_km"]][row["id"]] = row
    report(by_combination, [image["id"] for image in images])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
