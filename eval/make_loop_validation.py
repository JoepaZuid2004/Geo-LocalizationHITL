"""Build the folder for screening the loop validation set (sampling_protocol.md §3).

The 150 validation images have few clues (about 8% of random images have one), so they
cannot show how the loop and the AI reviewer work on images like the RQ4 test images.
The loop validation set is screened with the same rules as the test set, from:

1. the existing validation images (50 pilot + 100 random), first, in a seeded random
   order per continent: they already have stream outputs;
2. then, for Africa, Asia, Europe and North America only, the test-pool images that
   were never screened, from the END of each continent's screening order backwards.
   The front of the order stays free, so the test set could still be extended by
   screening on from where it stopped. Oceania has no unscreened images left, and
   South America's last few are kept for such an extension.

The folder works with the existing tools (quota and cap from the protocol):

    uv run python -m eval.make_loop_validation --benchmark-dir C:\\Users\\joepb\\thesis_data\\benchmark \\
        --pilot-dir C:\\Users\\joepb\\Downloads\\osv5m_pilot50 --out C:\\Users\\joepb\\thesis_data\\loop_validation
    uv run python -m eval.screening_app --benchmark-dir C:\\Users\\joepb\\thesis_data\\loop_validation --quota 8 --cap 2

The images are copied, so the folder stands on its own; it lives outside the repo.
"""

import argparse
import json
import random
import shutil
from collections import defaultdict
from pathlib import Path

from eval.sampling import CONTINENTS, SEED, load_continents, read_rows, sha256_file, write_csv

NEW_IMAGE_CONTINENTS = ("AF", "AS", "EU", "NA")


def existing_order(validation: list[dict], seed: int = SEED) -> dict[str, list[str]]:
    """Continent -> the existing validation ids in a seeded random order.

    validation: rows with "id" and "continent". Ids are sorted first, so the order
    depends only on the seed, never on the order of the input files.
    """
    by_continent = defaultdict(list)
    for row in validation:
        by_continent[row["continent"]].append(row["id"])
    order = {}
    for continent in CONTINENTS:
        ids = sorted(by_continent[continent])
        random.Random(seed).shuffle(ids)  # its own generator per continent (§9)
        order[continent] = ids
    return order


def unscreened_from_the_end(screening_order: list[dict], screened: set[str],
                            continents=NEW_IMAGE_CONTINENTS) -> dict[str, list[str]]:
    """Continent -> test-pool ids never screened, last rank first."""
    order = {}
    for continent in continents:
        rows = [r for r in screening_order
                if r["continent"] == continent and r["id"] not in screened]
        rows.sort(key=lambda r: int(r["rank"]), reverse=True)
        order[continent] = [r["id"] for r in rows]
    return order


def combined_order(existing: dict[str, list[str]],
                   new: dict[str, list[str]]) -> list[dict]:
    """screening_order.csv rows: per continent the existing images first, then the new."""
    rows = []
    for continent in CONTINENTS:
        ids = existing.get(continent, []) + new.get(continent, [])
        rows += [{"continent": continent, "rank": rank, "id": image_id}
                 for rank, image_id in enumerate(ids, start=1)]
    return rows


def pilot_rows(manifest: list[dict], continents: dict[str, str]) -> list[dict]:
    """The pilot images with a continent. Their country is OSV-5M's label (the pilot
    was drawn one per country before the Natural Earth truth rule existed); it is only
    used for the country cap."""
    return [{"id": row["id"], "lat": row["latitude"], "lon": row["longitude"],
             "truth_country": row["country"], "continent": continents[row["country"]],
             "source": "pilot"} for row in manifest]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--benchmark-dir", type=Path, required=True,
                        help="folder with pool.csv, validation.csv, screening_order.csv, "
                             "screening_log.csv, screening_images and validation_images")
    parser.add_argument("--pilot-dir", type=Path, required=True,
                        help="folder with the 50 pilot images and their manifest.csv")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    bench, out = args.benchmark_dir, args.out
    if (out / "screening_log.csv").exists():
        raise SystemExit(f"{out} already has a screening log: not rebuilding it")

    random_rows = [{"id": r["id"], "lat": r["lat"], "lon": r["lon"],
                    "truth_country": r["truth_country"], "continent": r["continent"],
                    "source": "random"} for r in read_rows(bench / "validation.csv")]
    pilot = pilot_rows(read_rows(args.pilot_dir / "manifest.csv"), load_continents())
    screened = {r["id"] for r in read_rows(bench / "screening_log.csv")}
    new = unscreened_from_the_end(read_rows(bench / "screening_order.csv"), screened)
    order = combined_order(existing_order(pilot + random_rows), new)

    new_ids = {image_id for ids in new.values() for image_id in ids}
    pool_rows = [{"id": r["id"], "lat": r["lat"], "lon": r["lon"],
                  "truth_country": r["truth_country"], "continent": r["continent"],
                  "source": "pool"}
                 for r in read_rows(bench / "pool.csv") if r["id"] in new_ids]
    countries = pilot + random_rows + pool_rows

    images = out / "screening_images"
    images.mkdir(parents=True, exist_ok=True)
    sources = {"pilot": args.pilot_dir, "random": bench / "validation_images",
               "pool": bench / "screening_images"}
    for row in countries:
        shutil.copy2(sources[row["source"]] / f"{row['id']}.jpg", images / f"{row['id']}.jpg")

    write_csv(out / "screening_order.csv", order)
    write_csv(out / "pool.csv", countries)  # "pool.csv": the name the screening app reads
    counts = defaultdict(int)
    for row in order:
        counts[row["continent"]] += 1
    info = {"seed": SEED, "new_image_continents": list(NEW_IMAGE_CONTINENTS),
            "images_per_continent": dict(counts),
            "inputs_sha256": {name: sha256_file(bench / name) for name in
                              ("validation.csv", "screening_order.csv", "screening_log.csv",
                               "pool.csv")}}
    (out / "loop_validation_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"{len(order)} images in the order: {dict(counts)}; written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
