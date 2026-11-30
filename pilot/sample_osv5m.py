"""Pick pilot images from the OSV-5M test split: N different countries, one image each.

Pilot code (may be thrown away). Reads test.csv and takes only the chosen images out of
the zip shards, so the 210k test images never have to be unpacked.
Writes the images plus manifest.csv (the ground truth) and manifest_info.json (how it was made).

The chosen images are used to make design decisions, so they count as validation data
and must be excluded from the final test set.
"""

import argparse
import csv
import hashlib
import json
import random
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

REQUIRED_COLUMNS = ["id", "latitude", "longitude", "country"]
# Copied to the manifest when present; useful for checking clues later.
OPTIONAL_COLUMNS = ["region", "sub-region", "city", "drive_side"]


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hash of a file, read in chunks so large files fit in memory."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def index_zips(zip_dir: Path) -> dict[str, tuple[Path, str]]:
    """Map image id (file name without extension) to (zip file, path inside the zip)."""
    index = {}
    for zip_path in sorted(zip_dir.glob("*.zip")):
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".jpg"):
                    index[Path(name).stem] = (zip_path, name)
    return index


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--osv5m-dir", type=Path, required=True,
                        help="folder with test.csv and images/test/*.zip")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--n", type=int, default=50, help="number of countries (= images)")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    csv_path = args.osv5m_dir / "test.csv"
    zip_dir = args.osv5m_dir / "images" / "test"
    # The GPU job processes every .jpg in the folder, so leftovers from an earlier
    # draw would silently end up in the pilot.
    if args.out_dir.exists() and any(args.out_dir.iterdir()):
        raise SystemExit(f"{args.out_dir} is not empty; choose a new folder.")

    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        print(f"Columns in test.csv: {reader.fieldnames}")
        missing = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise SystemExit(f"test.csv lacks required columns {missing}; adapt this script.")
        optional = [c for c in OPTIONAL_COLUMNS if c in reader.fieldnames]
        rows_by_country = defaultdict(list)
        for row in reader:
            rows_by_country[row["country"]].append(row)
    print(f"{sum(len(r) for r in rows_by_country.values())} rows, "
          f"{len(rows_by_country)} countries")

    print("Indexing zip files...")
    index = index_zips(zip_dir)
    print(f"{len(index)} images in the zips")

    # Sorting first makes the draw depend only on the seed, not on file order.
    rng = random.Random(args.seed)
    countries = sorted(rows_by_country)
    rng.shuffle(countries)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    # Walk the shuffled countries until n have an image; a country without any
    # image in the zips is skipped and the next one takes its place.
    for country in countries:
        if len(manifest) == args.n:
            break
        candidates = sorted(rows_by_country[country], key=lambda r: r["id"])
        rng.shuffle(candidates)
        row = next((r for r in candidates if r["id"] in index), None)
        if row is None:
            print(f"  {country}: no image found in the zips, skipped")
            continue
        zip_path, member = index[row["id"]]
        out_file = args.out_dir / f"{row['id']}.jpg"
        with zipfile.ZipFile(zip_path) as zf:
            out_file.write_bytes(zf.read(member))
        entry = {"id": row["id"], "file": out_file.name,
                 "latitude": row["latitude"], "longitude": row["longitude"],
                 "country": country}
        entry.update({c: row[c] for c in optional})
        entry["source_zip"] = zip_path.name
        manifest.append(entry)
        print(f"  {country}: {out_file.name}")

    with (args.out_dir / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(manifest[0].keys()))
        writer.writeheader()
        writer.writerows(manifest)

    info = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "purpose": "GLOBE pilot; validation data, exclude from the test set",
        "source": "OSV-5M test split (CC BY-SA 4.0)",
        "test_csv_sha256": sha256_file(csv_path),
        "seed": args.seed,
        "n_requested": args.n,
        "n_selected": len(manifest),
    }
    (args.out_dir / "manifest_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"Saved {len(manifest)} images and manifest.csv to {args.out_dir}")


if __name__ == "__main__":
    main()
