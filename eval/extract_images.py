"""Copy the images listed in an id file out of the OSV-5M zip shards, one .jpg per id.

Run on the HPC, from the repo root (standard library only, so no project environment):

    python3 -m eval.extract_images --zip-dir ~/data/osv5m/images/test --ids validation.csv --out-dir <new folder>

--ids is any CSV with an "id" column: validation.csv or screening_order.csv from
eval/sampling.py. The images are taken straight from the zips, so the 210k test images
never have to be unpacked. The output folder gets extract_info.json, which records the
hash of the id file and any id that was not found.
"""

import argparse
import csv
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path


def index_zips(zip_dir: Path) -> dict[str, tuple[Path, str]]:
    """Map image id (file name without extension) to (zip file, path inside the zip)."""
    index = {}
    for zip_path in sorted(zip_dir.glob("*.zip")):
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".jpg"):
                    index[Path(name).stem] = (zip_path, name)
    return index


def read_ids(path: Path) -> list[str]:
    """The "id" column of a CSV file, in file order, without duplicates."""
    with path.open(newline="", encoding="utf-8") as f:
        ids = [row["id"] for row in csv.DictReader(f)]
    return list(dict.fromkeys(ids))  # dict keeps the first occurrence and the order


def extract(ids: list[str], index: dict[str, tuple[Path, str]], out_dir: Path) -> list[str]:
    """Write <id>.jpg for every id found in the index; return the ids not found."""
    missing = [image_id for image_id in ids if image_id not in index]
    by_zip: dict[Path, list[str]] = {}
    for image_id in ids:
        if image_id in index:
            by_zip.setdefault(index[image_id][0], []).append(image_id)
    # Each zip is opened once and all its images are read from it, which is much faster
    # than reopening a 2 GB zip for every image.
    for zip_path, zip_ids in sorted(by_zip.items()):
        with zipfile.ZipFile(zip_path) as zf:
            for image_id in zip_ids:
                (out_dir / f"{image_id}.jpg").write_bytes(zf.read(index[image_id][1]))
    return missing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--zip-dir", type=Path, required=True, help="folder with the test *.zip files")
    parser.add_argument("--ids", type=Path, required=True, help="CSV with an 'id' column")
    parser.add_argument("--out-dir", type=Path, required=True, help="a new or empty folder")
    args = parser.parse_args()

    # The stream jobs process every .jpg in a folder, so leftovers from another list
    # would silently end up in the run.
    if args.out_dir.exists() and any(args.out_dir.iterdir()):
        raise SystemExit(f"{args.out_dir} is not empty; choose a new folder.")

    ids = read_ids(args.ids)
    print(f"{len(ids)} ids in {args.ids.name}; indexing the zips...")
    index = index_zips(args.zip_dir)
    print(f"{len(index)} images in the zips; extracting...")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    missing = extract(ids, index, args.out_dir)

    info = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "ids_file": args.ids.name,
        "ids_sha256": hashlib.sha256(args.ids.read_bytes()).hexdigest(),
        "zip_files": sorted(path.name for path in args.zip_dir.glob("*.zip")),
        "requested": len(ids),
        "extracted": len(ids) - len(missing),
        "missing": missing,
    }
    (args.out_dir / "extract_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"Extracted {info['extracted']} of {len(ids)} images to {args.out_dir}")
    if missing:
        print(f"NOT FOUND in the zips: {len(missing)} ids (listed in extract_info.json)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
