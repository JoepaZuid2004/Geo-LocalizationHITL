"""Build the validation package: images, truth and cached stream outputs of the 150 validation images.

Run on the laptop, from the repo root:

    uv run python -m eval.make_validation_package --test-csv <test.csv> \
        --validation-csv <validation.csv> --pilot-manifest <manifest.csv> \
        --images <folder> --images <folder> --globe <folder> --plonk <folder> --out-dir <new folder>

Validation = the 50 GLOBE pilot images + the 100 random validation images (sampling
protocol §3). Test images and their outputs never go in: they stay closed until all
parameters are fixed and the single test run is done.

Writes images/, globe/, plonk/, truth.csv, README.md, package_info.json and sha256sums.txt.
Stops without writing anything if an image or output is missing, or if an output was made
from a different image file than the one being packaged.
"""

import argparse
import csv
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from eval.sampling import load_continents, locate, read_rows, sha256_file, write_csv
from sdss.countries import load_country_shapes

README_TEMPLATE = Path(__file__).with_name("validation_package_readme.md")
TRUTH_COLUMNS = ("id", "set", "latitude", "longitude", "country", "continent", "city",
                 "osv_country", "truth_source")


def validation_ids(validation_csv: Path, pilot_manifest: Path) -> dict[str, str]:
    """Image id -> set name ("pilot" or "random"), pilot images first."""
    ids = {row["id"]: "pilot" for row in read_rows(pilot_manifest)}
    for row in read_rows(validation_csv):
        if row["id"] in ids:
            raise SystemExit(f"{row['id']} is both a pilot and a random validation image")
        ids[row["id"]] = "random"
    return ids


def truth_rows(ids: dict[str, str], test_csv: Path, validation_csv: Path) -> list[dict]:
    """One truth row per id, with the truth country found the same way for both sets.

    The random set's truth was already found by eval/sampling.py; finding it again here and
    comparing proves both sets use the same rule (Natural Earth polygon, not OSV's label).
    """
    test = {row["id"]: row for row in read_rows(test_csv) if row["id"] in ids}
    missing = set(ids) - set(test)
    if missing:
        raise SystemExit(f"{len(missing)} ids not in test.csv, e.g. {sorted(missing)[:3]}")

    located, dropped = locate([test[i] for i in ids], load_country_shapes(), load_continents())
    if dropped:
        raise SystemExit(f"Some images got no country or continent: {dict(dropped)}")
    by_id = {image.id: image for image in located}

    for row in read_rows(validation_csv):
        image = by_id[row["id"]]
        if (image.truth_country, image.continent) != (row["truth_country"], row["continent"]):
            raise SystemExit(f"{row['id']}: truth differs from validation.csv; was "
                             "sdss/countries.py or a data file changed since the draw?")

    rows = []
    for image_id, set_name in ids.items():
        image = by_id[image_id]
        rows.append({
            "id": image_id,
            "set": set_name,
            "latitude": test[image_id]["latitude"],  # as in test.csv, no rounding
            "longitude": test[image_id]["longitude"],
            "country": image.truth_country,
            "continent": image.continent,
            "city": test[image_id]["city"],
            "osv_country": image.osv_country,
            "truth_source": image.truth_source,
        })
    return rows


def find_images(ids: dict[str, str], folders: list[Path]) -> dict[str, Path]:
    """Image id -> its .jpg, looked up in the given folders."""
    found = {}
    for folder in folders:
        for path in folder.glob("*.jpg"):
            if path.stem in ids:
                found[path.stem] = path
    missing = set(ids) - set(found)
    if missing:
        raise SystemExit(f"{len(missing)} images not found, e.g. {sorted(missing)[:3]}")
    return found


def check_outputs(ids: dict[str, str], images: dict[str, Path], globe: Path, plonk: Path) -> None:
    """Stop if an output is missing, unusable, or made from another image file.

    Both streams store the sha256 of the image they read, so a renamed or re-encoded
    image would show up here as a mismatch.
    """
    problems = []
    for image_id in ids:
        image_hash = sha256_file(images[image_id])
        for stream, folder in (("globe", globe), ("plonk", plonk)):
            path = folder / f"{image_id}.json"
            if not path.exists():
                problems.append(f"{image_id}: no {stream} output")
                continue
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["image"]["sha256"] != image_hash:
                problems.append(f"{image_id}: {stream} output was made from another image file")
            if record["hardware"]["gpu"] != "NVIDIA A40":
                problems.append(f"{image_id}: {stream} ran on {record['hardware']['gpu']}")
            if stream == "plonk" and len(record["samples"]["lat"]) != 1000:
                problems.append(f"{image_id}: plonk has {len(record['samples']['lat'])} samples")
    if problems:
        raise SystemExit("Not packaged:\n  " + "\n  ".join(problems))


def repo_commit() -> str:
    """The git commit of the code that built the package ("+changes" if uncommitted)."""
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                            check=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True,
                           check=True).stdout.strip()
    return commit + ("+changes" if dirty else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--test-csv", type=Path, required=True, help="OSV-5M test.csv")
    parser.add_argument("--validation-csv", type=Path, required=True,
                        help="validation.csv from eval/sampling.py")
    parser.add_argument("--pilot-manifest", type=Path, required=True,
                        help="manifest.csv of the 50 GLOBE pilot images")
    parser.add_argument("--images", type=Path, action="append", required=True,
                        help="folder with validation .jpg files (give it once per folder)")
    parser.add_argument("--globe", type=Path, required=True, help="GLOBE output folder")
    parser.add_argument("--plonk", type=Path, required=True, help="PLONK output folder")
    parser.add_argument("--out-dir", type=Path, required=True, help="a new or empty folder")
    args = parser.parse_args()

    # A leftover file from an earlier build could be mistaken for part of this one.
    if args.out_dir.exists() and any(args.out_dir.iterdir()):
        raise SystemExit(f"{args.out_dir} is not empty; choose a new folder.")

    # Everything is checked before the first file is written, so a failed build leaves
    # no half-filled package behind.
    ids = validation_ids(args.validation_csv, args.pilot_manifest)
    print(f"{len(ids)} validation images; finding the truth country of each...")
    truth = truth_rows(ids, args.test_csv, args.validation_csv)
    images = find_images(ids, args.images)
    check_outputs(ids, images, args.globe, args.plonk)

    # Files are copied by id, never whole folders: the output folders also receive the
    # test outputs, and those must not end up in this package.
    for sub in ("images", "globe", "plonk"):
        (args.out_dir / sub).mkdir(parents=True)
    for image_id in ids:
        shutil.copy2(images[image_id], args.out_dir / "images" / f"{image_id}.jpg")
        shutil.copy2(args.globe / f"{image_id}.json", args.out_dir / "globe" / f"{image_id}.json")
        shutil.copy2(args.plonk / f"{image_id}.json", args.out_dir / "plonk" / f"{image_id}.json")
    write_csv(args.out_dir / "truth.csv", [{c: row[c] for c in TRUTH_COLUMNS} for row in truth])
    shutil.copy2(README_TEMPLATE, args.out_dir / "README.md")

    info = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "built_by": "eval/make_validation_package.py",
        "repo_commit": repo_commit(),
        "images": {"pilot": sum(s == "pilot" for s in ids.values()),
                   "random": sum(s == "random" for s in ids.values())},
        "inputs_sha256": {
            "test_csv": sha256_file(args.test_csv),
            "validation_csv": sha256_file(args.validation_csv),
            "pilot_manifest": sha256_file(args.pilot_manifest),
        },
        "output_folders": {"globe": args.globe.name, "plonk": args.plonk.name},
    }
    (args.out_dir / "package_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")

    # Same format as the `sha256sum` tool, so the receiver can check the files with
    # `sha256sum -c sha256sums.txt` without any of this code.
    files = sorted(p for p in args.out_dir.rglob("*") if p.is_file())
    lines = [f"{sha256_file(p)}  {p.relative_to(args.out_dir).as_posix()}" for p in files]
    (args.out_dir / "sha256sums.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Packaged {len(ids)} images ({info['images']['pilot']} pilot, "
          f"{info['images']['random']} random) with GLOBE and PLONK outputs in {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
