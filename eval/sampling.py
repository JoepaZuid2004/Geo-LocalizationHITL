"""Draw the benchmark images from the OSV-5M test split (eval/sampling_protocol.md, §3-4, §9).

Run on the laptop, from the repo root:

    uv run python -m eval.sampling --test-csv <test.csv> --pilot-manifest <manifest.csv> --out-dir <new folder>

It only reads test.csv (ids and coordinates) and never opens an image. Steps:

1. Truth country from the coordinates (Natural Earth, with overseas territories split
   off; see sdss/countries.py), continent from GeoNames.
2. Pool: per country at most 30 images, drawn at random, no two within 1 km. The 50
   pilot images and everything within 1 km of them are left out (they are validation data).
3. Validation: 100 images drawn at random from the pool.
4. Screening order: the rest of the pool, shuffled per continent.

Writes pool.csv, validation.csv, screening_order.csv and manifest_info.json.
screening_order.csv holds no coordinates or countries, because the annotator must not
see them while screening (§4.8); keep pool.csv closed during screening.
"""

import argparse
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import h3

from lookups.places import CITIES_FILE
from lookups.tables import COUNTRY_INFO
from sdss.countries import CountryShapes, load_country_shapes
from sdss.grid import distance_km

SEED = 0  # every draw gets its own generator with this seed (§9)
PER_COUNTRY = 30
MIN_DISTANCE_KM = 1.0
N_VALIDATION = 100
CONTINENTS = ("AF", "AS", "EU", "NA", "OC", "SA")  # GeoNames codes; Antarctica (AN) left out
# Resolution of the buckets in Spacing. Res-6 cells are several km across, far more than
# MIN_DISTANCE_KM, so two points within 1 km always lie in the same or neighbouring cells.
SPACING_RESOLUTION = 6


@dataclass(frozen=True)
class Image:
    """One row of test.csv, with its truth country and continent.

    truth_source: "polygon" (inside a Natural Earth country), "nearest" (just outside
                  every polygon, nearest country within a few km) or "osv_label" (no
                  polygon near: OSV-5M's own country label is used).
    """

    id: str
    lat: float
    lon: float
    osv_country: str
    truth_country: str
    truth_source: str
    truth_distance_km: float
    continent: str


def sha256_file(path: Path) -> str:
    """SHA-256 of a file, read in chunks so large files fit in memory."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_continents(country_info: Path = COUNTRY_INFO) -> dict[str, str]:
    """ISO-2 code -> GeoNames continent code (AF, AS, EU, NA, OC, SA, AN)."""
    continents = {}
    for line in country_info.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        fields = line.split("\t")
        continents[fields[0]] = fields[8]  # column 8 is "Continent"
    return continents


def read_rows(path: Path) -> list[dict]:
    """The rows of a CSV file (test.csv or a manifest) as dicts."""
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def locate(rows: list[dict], shapes: CountryShapes,
           continents: dict[str, str]) -> tuple[list[Image], Counter]:
    """Give every row its truth country and continent.

    Returns the images that have both, plus a count of why the others were dropped.
    """
    images, dropped = [], Counter()
    for row in rows:
        lat, lon = float(row["latitude"]), float(row["longitude"])
        osv_country = row["country"]
        match = shapes.country_at(lat, lon)
        if match is not None:
            truth = match.iso
            source = "polygon" if match.distance_km == 0 else "nearest"
            km = match.distance_km
        elif osv_country:
            truth, source, km = osv_country, "osv_label", float("nan")
        else:
            dropped["no country"] += 1
            continue
        continent = continents.get(truth)
        if continent not in CONTINENTS:
            dropped[f"continent {continent or 'unknown'}"] += 1
            continue
        images.append(Image(row["id"], lat, lon, osv_country, truth, source, km, continent))
    return images, dropped


class Spacing:
    """Remembers chosen points, to keep new ones at least min_km away from all of them.

    Comparing with every chosen point would be slow, so points are kept in buckets (H3
    cells); a new point is only compared with the points in its own and bordering cells.
    """

    def __init__(self, min_km: float = MIN_DISTANCE_KM) -> None:
        self.min_km = min_km
        self.buckets: dict[str, list[tuple[float, float]]] = defaultdict(list)

    def add(self, lat: float, lon: float) -> None:
        self.buckets[h3.latlng_to_cell(lat, lon, SPACING_RESOLUTION)].append((lat, lon))

    def is_free(self, lat: float, lon: float) -> bool:
        """True if no remembered point lies within min_km."""
        cell = h3.latlng_to_cell(lat, lon, SPACING_RESOLUTION)
        for nearby in h3.grid_disk(cell, 1):  # the cell itself and its neighbours
            for other_lat, other_lon in self.buckets.get(nearby, []):
                if distance_km(lat, lon, other_lat, other_lon) < self.min_km:
                    return False
        return True


def draw_pool(images: list[Image], blocked: list[tuple[float, float]],
              per_country: int = PER_COUNTRY, min_km: float = MIN_DISTANCE_KM,
              seed: int = SEED) -> tuple[list[Image], int]:
    """At most per_country images per country, at random, no two within min_km.

    blocked: (lat, lon) of images that are already used elsewhere (the pilot); pool
             images must keep the same distance from them.
    Returns the pool and the number of images skipped for being too close.
    """
    by_country: dict[str, list[Image]] = defaultdict(list)
    for image in images:
        by_country[image.truth_country].append(image)

    spacing = Spacing(min_km)
    for lat, lon in blocked:
        spacing.add(lat, lon)

    rng = random.Random(seed)
    pool, too_close = [], 0
    # Countries and ids are sorted first, so the draw depends only on the seed, never on
    # the order of test.csv. Countries are handled in alphabetical order, so near a border
    # the alphabetically first country gets the image when two lie within min_km.
    for country in sorted(by_country):
        candidates = sorted(by_country[country], key=lambda image: image.id)
        rng.shuffle(candidates)
        chosen = 0
        for image in candidates:
            if chosen == per_country:
                break
            if not spacing.is_free(image.lat, image.lon):
                too_close += 1
                continue
            spacing.add(image.lat, image.lon)
            pool.append(image)
            chosen += 1
    return pool, too_close


def draw_validation(pool: list[Image], n: int = N_VALIDATION, seed: int = SEED) -> list[Image]:
    """n images at random from the pool (§3, validation set)."""
    candidates = sorted(pool, key=lambda image: image.id)
    return random.Random(seed).sample(candidates, n)


def screening_order(images: list[Image], seed: int = SEED) -> dict[str, list[Image]]:
    """Per continent, the order in which its images are screened (§4.2).

    Each continent gets its own generator, so a change in one continent's images never
    changes the order of another continent.
    """
    by_continent: dict[str, list[Image]] = defaultdict(list)
    for image in images:
        by_continent[image.continent].append(image)
    order = {}
    for continent in sorted(by_continent):
        candidates = sorted(by_continent[continent], key=lambda image: image.id)
        random.Random(seed).shuffle(candidates)
        order[continent] = candidates
    return order


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--test-csv", type=Path, required=True, help="OSV-5M test.csv")
    parser.add_argument("--pilot-manifest", type=Path, required=True,
                        help="manifest.csv of the 50 GLOBE pilot images")
    parser.add_argument("--out-dir", type=Path, required=True, help="a new or empty folder")
    args = parser.parse_args()

    # A leftover file from an earlier draw could be mistaken for part of this one.
    if args.out_dir.exists() and any(args.out_dir.iterdir()):
        raise SystemExit(f"{args.out_dir} is not empty; choose a new folder.")

    rows = read_rows(args.test_csv)
    pilot = read_rows(args.pilot_manifest)
    pilot_ids = {row["id"] for row in pilot}
    missing_pilot = pilot_ids - {row["id"] for row in rows}
    if missing_pilot:
        raise SystemExit(f"{len(missing_pilot)} pilot ids are not in test.csv: wrong file?")
    print(f"{len(rows)} rows in test.csv; {len(pilot_ids)} pilot images left out")

    shapes = load_country_shapes()
    print("Finding the country of every image (takes a minute)...")
    images, dropped = locate([row for row in rows if row["id"] not in pilot_ids],
                             shapes, load_continents())
    blocked = [(float(row["latitude"]), float(row["longitude"])) for row in pilot]
    pool, too_close = draw_pool(images, blocked)
    validation = draw_validation(pool)
    validation_ids = {image.id for image in validation}
    test = [image for image in pool if image.id not in validation_ids]
    order = screening_order(test)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    write_csv(args.out_dir / "pool.csv",
              [asdict(image) | {"set": "validation" if image.id in validation_ids else "test"}
               for image in sorted(pool, key=lambda image: image.id)])
    write_csv(args.out_dir / "validation.csv", [asdict(image) for image in validation])
    write_csv(args.out_dir / "screening_order.csv",
              [{"continent": continent, "rank": rank, "id": image.id}
               for continent, items in order.items() for rank, image in enumerate(items, 1)])

    mismatches = Counter(f"{image.osv_country}->{image.truth_country}" for image in images
                         if image.osv_country != image.truth_country)
    pool_per_country = Counter(image.truth_country for image in pool)
    info = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "protocol": "eval/sampling_protocol.md",
        "source": "OSV-5M test split (CC BY-SA 4.0)",
        "test_csv_sha256": sha256_file(args.test_csv),
        "pilot_manifest_sha256": sha256_file(args.pilot_manifest),
        "natural_earth_sha256": shapes.sha256,
        "country_info_sha256": sha256_file(COUNTRY_INFO),
        "places_sha256": sha256_file(CITIES_FILE),  # splits off overseas territories
        "versions": {"shapely": version("shapely"), "h3": version("h3")},
        "parameters": {"seed": SEED, "per_country": PER_COUNTRY,
                       "min_distance_km": MIN_DISTANCE_KM, "n_validation": N_VALIDATION},
        "counts": {
            "rows": len(rows),
            "pilot_left_out": len(pilot_ids),
            "dropped": dict(dropped),
            "located": len(images),
            "truth_source": dict(Counter(image.truth_source for image in images)),
            "osv_label_mismatches": sum(mismatches.values()),
            "skipped_too_close": too_close,
            "pool": len(pool),
            "validation": len(validation),
            "screening": len(test),
        },
        "osv_label_mismatches": dict(mismatches.most_common()),
        "per_continent": {
            continent: {
                "countries": len({i.truth_country for i in pool if i.continent == continent}),
                "pool": sum(1 for i in pool if i.continent == continent),
                "validation": sum(1 for i in validation if i.continent == continent),
                "screening": len(order.get(continent, [])),
            } for continent in CONTINENTS
        },
        "pool_per_country": dict(sorted(pool_per_country.items())),
    }
    (args.out_dir / "manifest_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")

    print(f"Located {len(images)} images; dropped: {dict(dropped) or 'none'}")
    print(f"Truth source: {info['counts']['truth_source']}; "
          f"OSV label differs for {sum(mismatches.values())}")
    print(f"Pool {len(pool)} ({too_close} skipped as too close), validation {len(validation)}, "
          f"screening {len(test)}")
    print("Continent  countries  pool  validation  screening")
    for continent, c in info["per_continent"].items():
        print(f"{continent:9}  {c['countries']:9}  {c['pool']:4}  {c['validation']:10}  "
              f"{c['screening']:9}")
    print(f"Written to {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
