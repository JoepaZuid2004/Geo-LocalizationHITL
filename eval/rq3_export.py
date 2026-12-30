"""Write the RQ3 measures to one CSV file, one row per image, for the statistics in R.

Implements sections 2, 3.1, 3.2 and 5 of rq3_protocol.md: this script computes the
measures from the cached stream outputs, R does the medians, tests and intervals. The
models are not run.

Sources in the column names: plonk (the raw first sample), plonktop (secondary: the
top-cell rule on the PLONK layer), globe, fused. A value that does not exist (GLOBE named
no country) is left empty, which R reads as NA.

    uv run python -m eval.rq3_export --truth C:\\Users\\joepb\\thesis_data\\validationpackage\\truth.csv \\
        --screening-log C:\\Users\\joepb\\thesis_data\\benchmark\\screening_log.csv \\
        --out C:\\Users\\joepb\\thesis_data\\rq3\\validation.csv

Until the parameters are frozen no result on a test image may exist, so the script stops
when the truth file holds one, unless --test-run is given.

In R, read the ids as text (they are too long for a number):
    read.csv("validation.csv", colClasses = c(id = "character"))
"""

import argparse
import csv
import json
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import shapefile  # the pyshp package

from cases.streams import load_stream_config
from lookups.places import Gazetteer
from sdss.candidates import largest_place_per_cell
from sdss.countries import (ISO_FIELD, NATURAL_EARTH_FILE, CountryShapes, load_country_shapes)
from sdss.fusion import Surface, fuse
from sdss.grid import (CellCountries, all_cells, cell_centre, cell_of, cells_area_km2,
                       distance_km, load_cell_countries)
from sdss.layers import Layer, globe_layer, land_layer, plonk_layer, top_cell
from sdss.parameters import INNER_REGION, OUTER_REGION, parameter_hash

THRESHOLDS_KM = (1, 25, 200, 750, 2500)
REGIONS = {"50": INNER_REGION, "90": OUTER_REGION}
Point = tuple[float, float]  # (lon, lat)


# --- points (protocol, section 2) -----------------------------------------------------

def mean_in_cell(lats: list[float], lons: list[float], cell: str) -> Point | None:
    """The mean of the samples that lie in `cell`, or None if there are none."""
    centre_lon, _ = cell_centre(cell)
    # Longitudes relative to the cell centre: in a cell on the ±180° meridian the plain
    # mean of 179.9 and -179.9 would be 0, on the other side of the world.
    inside = [(lat, (lon - centre_lon + 180) % 360 - 180) for lat, lon in zip(lats, lons)
              if cell_of(lat, lon) == cell]
    if not inside:
        return None
    lon = centre_lon + sum(offset for _, offset in inside) / len(inside)
    return (lon + 180) % 360 - 180, sum(lat for lat, _ in inside) / len(inside)


def top_cells(surface: Surface) -> list[str]:
    """The cells with the highest value; more than one means a tie."""
    best = max(surface.probabilities.values())
    # isclose: equal scores can differ in the last digit after the logs.
    return sorted(c for c, p in surface.probabilities.items()
                  if math.isclose(p, best, rel_tol=1e-9))


def fused_point(surface: Surface, lats: list[float], lons: list[float],
                globe: Layer | None) -> tuple[Point, bool]:
    """The top-cell rule, and whether the top was a tie (which goes to GLOBE)."""
    tops = top_cells(surface)
    # max() keeps the first of equal cells, so the choice is always the same.
    top = max(tops, key=lambda cell: globe.values[cell]) if globe else tops[0]
    city = globe.details["city_match"] if globe else None
    if city and city["cell"] == top:
        return (city["lon"], city["lat"]), len(tops) > 1
    return mean_in_cell(lats, lons, top) or cell_centre(top), len(tops) > 1


def load_label_points(path: Path = NATURAL_EARTH_FILE) -> dict[str, Point]:
    """ISO-2 -> Natural Earth's label point: GLOBE's point when its city is not found."""
    with shapefile.Reader(str(path)) as reader:
        rows = [record.as_dict() for record in reader.iterRecords()]
    return {row[ISO_FIELD]: (row["LABEL_X"], row["LABEL_Y"]) for row in rows
            if row[ISO_FIELD] != "-99"}


def globe_point(country: str, layer: Layer, labels: dict[str, Point],
                shapes: CountryShapes) -> Point | None:
    """GLOBE's raw prediction: its city, else the label point of its country."""
    city = layer.details["city_match"]
    if city:
        return city["lon"], city["lat"]
    if country in labels:
        return labels[country]
    # Territories Natural Earth merges into their parent (French Guiana) have no label.
    geometry = shapes.geometry_of(country)
    if geometry is None:
        return None
    inside = geometry.representative_point()
    return inside.x, inside.y


# --- measures (section 3) ---------------------------------------------------------------

def truth_rank(surface: Surface, cell: str) -> float:
    """The position of the cell in the ranking (1 = top); equal cells share their mean."""
    value = surface.probabilities[cell]
    higher = equal = 0
    for p in surface.probabilities.values():
        if math.isclose(p, value, rel_tol=1e-9):
            equal += 1
        elif p > value:
            higher += 1
    return higher + (equal + 1) / 2


def point_measures(name: str, point: Point | None, country: str | None,
                   truth: Point, truth_country: str) -> dict:
    """Section 3.1 for one source; empty values without a point."""
    error = distance_km(truth[1], truth[0], point[1], point[0]) if point else None
    return {f"{name}_lat": round(point[1], 5) if point else None,
            f"{name}_lon": round(point[0], 5) if point else None,
            f"{name}_country": country,
            f"{name}_error_km": round(error, 3) if point else None,
            **{f"{name}_within_{km}": error <= km if point else None for km in THRESHOLDS_KM},
            # A point at sea has no country: a wrong answer, not a missing one.
            f"{name}_country_correct": country == truth_country if point else None}


def surface_measures(name: str, surface: Surface | None, truth_cell: str) -> dict:
    """Section 3.2 for one prediction surface; empty values without a surface."""
    row = {}
    for label, mass in REGIONS.items():
        region = surface.region(mass) if surface else None
        row[f"{name}_area{label}_km2"] = round(cells_area_km2(region)) if surface else None
        row[f"{name}_in{label}"] = truth_cell in region if surface else None
    row[f"{name}_truth_rank"] = truth_rank(surface, truth_cell) if surface else None
    return row


# --- one image ----------------------------------------------------------------------------

class World:
    """The fixed data, loaded once per process."""

    def __init__(self) -> None:
        self.cells: list[str] = all_cells()
        self.cell_countries: CellCountries = load_cell_countries()
        self.shapes: CountryShapes = load_country_shapes()
        self.gazetteer = Gazetteer()
        self.labels = load_label_points()
        self.land: Layer = land_layer(self.cells, self.cell_countries,
                                      largest_place_per_cell(self.gazetteer.places()))


def image_row(image: dict, plonk: dict, globe: dict, world: World) -> dict:
    """All measures for one image.

    image: id, set, lat, lon, country (the truth) and continent.
    plonk, globe: the cached stream outputs.
    """
    truth = (image["lon"], image["lat"])
    lats, lons = plonk["samples"]["lat"], plonk["samples"]["lon"]
    result = globe["result"]
    p_layer = plonk_layer(lats, lons, world.cells)
    g_layer = globe_layer(result["country"], result["city"], world.cells, world.cell_countries,
                          world.shapes, world.gazetteer)
    # The land layer is in all three, so a difference between them comes from the streams.
    surfaces = {"plonk": fuse([world.land, p_layer], world.cells),
                "globe": fuse([world.land, g_layer], world.cells) if g_layer else None,
                "fused": fuse([x for x in (world.land, p_layer, g_layer) if x], world.cells)}
    fused, tie = fused_point(surfaces["fused"], lats, lons, g_layer)
    peak = top_cell(p_layer, world.land)
    points = {"plonk": (lons[0], lats[0]),
              "plonktop": mean_in_cell(lats, lons, peak) or cell_centre(peak),
              "globe": globe_point(result["country"], g_layer, world.labels, world.shapes)
              if g_layer else None,
              "fused": fused}

    def country_of(point: Point | None) -> str | None:
        match = world.shapes.country_at(point[1], point[0]) if point else None
        return match.iso if match else None

    countries = {name: country_of(point) for name, point in points.items()}
    countries["globe"] = result["country"]  # GLOBE names its country itself

    row = {"id": image["id"], "set": image["set"], "continent": image["continent"],
           "truth_country": image["country"], "truth_lat": truth[1], "truth_lon": truth[0]}
    for name, point in points.items():
        row |= point_measures(name, point, countries[name], truth, image["country"])
    for name, surface in surfaces.items():
        row |= surface_measures(name, surface, cell_of(truth[1], truth[0]))
    # Section 5: (dis)agreement, on the raw predictions.
    p, g = points["plonk"], points["globe"]
    row["country_agreement"] = countries["plonk"] == countries["globe"] if g_layer else None
    row["disagreement_km"] = round(distance_km(p[1], p[0], g[1], g[0]), 3) if g else None
    row["fused_tie"] = tie
    row["globe_city_found"] = bool(g_layer and g_layer.details["city_match"])
    row["plonk_seconds"], row["globe_seconds"] = plonk["duration_s"], globe["duration_s"]
    row["parameter_hash"] = parameter_hash()[:12]
    return row


# --- all images -----------------------------------------------------------------------------

def read_truth(path: Path) -> list[dict]:
    """The images with their true location (the validation package's truth.csv)."""
    with path.open(newline="", encoding="utf-8") as f:
        return [{"id": r["id"], "set": r["set"], "continent": r["continent"],
                 "country": r["country"], "lat": float(r["latitude"]),
                 "lon": float(r["longitude"])} for r in csv.DictReader(f)]


def refuse_test_images(images: list[dict], screening_log: Path) -> None:
    """Stop if any image was screened for the test set."""
    with screening_log.open(newline="", encoding="utf-8") as f:
        screened = {row["id"] for row in csv.DictReader(f)}
    found = [image["id"] for image in images if image["id"] in screened]
    if found:
        raise SystemExit(f"{len(found)} test images in the truth file (e.g. {found[0]}): no "
                         "results on test images before the parameters are frozen (--test-run)")


def r_value(value) -> str:
    """A value as R reads it: TRUE / FALSE, and empty for a missing one."""
    if value is None:
        return ""
    return str(value).upper() if isinstance(value, bool) else str(value)


_world: World | None = None  # per process, set by _start


def _start() -> None:
    global _world
    _world = World()


def _run(job: tuple[dict, Path, Path]) -> dict:
    image, plonk_file, globe_file = job
    return image_row(image, json.loads(plonk_file.read_text(encoding="utf-8")),
                     json.loads(globe_file.read_text(encoding="utf-8")), _world)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--truth", type=Path, required=True, help="CSV with the true locations")
    parser.add_argument("--screening-log", type=Path, required=True, help="lists the test images")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6, help="processes at the same time")
    parser.add_argument("--test-run", action="store_true",
                        help="allow test images: only after the parameter freeze")
    args = parser.parse_args()

    images = read_truth(args.truth)
    if not args.test_run:
        refuse_test_images(images, args.screening_log)
    # Only the HPC cache folders: never the live folder of a demo.
    caches = load_stream_config().caches
    jobs = [(image, *(caches[s][0] / f"{image['id']}.json" for s in ("plonk", "globe")))
            for image in images]
    missing = [str(path) for job in jobs for path in job[1:] if not path.exists()]
    if missing:
        raise SystemExit(f"{len(missing)} cached results missing, e.g. {missing[0]}")

    rows = []
    with ProcessPoolExecutor(args.workers, initializer=_start) as pool:
        for n, row in enumerate(pool.map(_run, jobs), start=1):  # keeps the input order
            rows.append(row)
            if n % 25 == 0 or n == len(jobs):
                print(f"{n} of {len(jobs)} images", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(rows[0])
        writer.writerows([r_value(value) for value in row.values()] for row in rows)
    print(f"{len(rows)} rows, {len(rows[0])} columns written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
