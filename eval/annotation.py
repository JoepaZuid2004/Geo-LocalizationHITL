"""Annotation logic (eval/sampling_protocol.md §6 and §10): the Tier A and B clues of the
accepted images, one row per clue, plus free-text observations per image. The browser
page is in eval/annotation_app.py.

Rules implemented here:
- Only images whose final screening row is ACCEPT are annotated, in screening-log order.
- The tier and the route follow from the clue type, so they cannot be entered wrongly.
- Values of lookup clues are checked against the lookup tables: in the RQ4 simulation they
  go straight into the lookups, and a typo ("Greek", "Croatia") would silently match
  nothing. Values of external clues are free text.
- Both files are append-only. A corrected clue is a new row with the same clue_id; a
  removed clue is a new row with status "deleted". The last row per clue counts.

Summary (run after annotating, from the repo root):

    uv run python -m eval.annotation --benchmark-dir C:\\Users\\joepb\\thesis_data\\benchmark
"""

import argparse
import csv
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from lookups.clues import CLUE_TYPES, clue_to_countries
from lookups.tables import LookupTables

# Clue type -> tier, following the two tables in protocol §5 (one type per table row).
TIERS = {
    # Tier A: identifying
    "country_name": "A", "place_name": "A", "phone_code": "A", "web_domain": "A",
    "plate_country_code": "A", "flag": "A", "landmark": "A", "postcode": "A",
    # Tier B: narrowing
    "script": "B", "language": "B", "driving_side": "B", "plate_format": "B",
    "road_markings": "B", "road_sign_style": "B", "road_furniture": "B",
    "utility_poles": "B", "brand": "B", "currency": "B",
}
LEGIBILITY = ("clear", "partly")
DRIVING_SIDES = ("LEFT", "RIGHT")
# LATIN is not in text_signals.json (too widespread to narrow anything), so the lookup
# leaves it neutral; it is offered anyway so a Latin sign can be recorded as read.
LATIN = "LATIN"

CLUE_FIELDS = ["time_utc", "annotator", "image_id", "clue_id", "object_id", "tier", "type",
               "value", "text", "legibility", "route", "status"]
IMAGE_FIELDS = ["time_utc", "annotator", "image_id", "observations"]


def route_of(clue_type: str) -> str:
    """'lookup' if the SDSS has a table for the type, else 'external' (protocol §6)."""
    return "lookup" if clue_type in CLUE_TYPES else "external"


def script_options(tables: LookupTables) -> list[str]:
    """The script names the annotator may choose: the lookup table's plus LATIN."""
    return sorted(tables.scripts) + [LATIN]


def check_value(clue_type: str, value: str, tables: LookupTables) -> str:
    """Return the value as it will be stored, or raise ValueError with a readable reason."""
    value = value.strip()
    if clue_type == "script":
        value = value.upper()
        if value not in script_options(tables):
            raise ValueError(f"unknown script {value!r}; choose one from the list")
    elif clue_type == "driving_side":
        value = value.upper()
        if value not in DRIVING_SIDES:
            raise ValueError("driving side must be LEFT or RIGHT")
    elif clue_type == "country_name":
        value = value.upper()
        if value not in tables.countries:
            raise ValueError(f"unknown country code {value!r}; choose one from the list")
    elif clue_type == "phone_code" and value:
        # An empty value is allowed: a number with only an area code ("340-...") has no
        # visible country code, so the literal text is kept and the lookup stays neutral.
        if clue_to_countries("phone_code", value, tables) is None:
            raise ValueError(f"{value!r} matches no calling code; write it with + "
                             "(e.g. +504), or leave the value empty if no country code "
                             "is visible")
    return value


def read_accepted(screening_log: Path) -> list[str]:
    """Ids whose final screening row is ACCEPT, in the order they were first screened."""
    last: dict[str, str] = {}  # dicts keep insertion order: the first time an id appears
    with screening_log.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            last[row["id"]] = row["recorded"]
    return [image_id for image_id, recorded in last.items() if recorded == "ACCEPT"]


def _append(path: Path, fields: list[str], row: dict) -> None:
    new_file = not path.exists()
    # Append mode: earlier rows are never rewritten.
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        if new_file:
            writer.writeheader()
        writer.writerow(row)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Annotation:
    """The annotation state, rebuilt from the two CSV files at every start."""

    def __init__(self, image_ids: list[str], clues_path: Path, images_path: Path,
                 tables: LookupTables, annotator: str) -> None:
        self.image_ids = image_ids
        self.clues_path = clues_path
        self.images_path = images_path
        self.tables = tables
        self.annotator = annotator
        self.clues: dict[str, dict[int, dict]] = {i: {} for i in image_ids}  # last row per clue
        self.observations: dict[str, str] = {}
        self.done: set[str] = set()  # images whose "save" was pressed at least once
        if clues_path.exists():
            with clues_path.open(newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    # CSV gives text; a number, as for a newly saved clue.
                    row["clue_id"] = int(row["clue_id"])
                    self.clues[row["image_id"]][row["clue_id"]] = row
        if images_path.exists():
            with images_path.open(newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    self.observations[row["image_id"]] = row["observations"]
                    self.done.add(row["image_id"])

    def active_clues(self, image_id: str) -> list[dict]:
        """The image's clues that are not deleted, by clue_id."""
        rows = self.clues[image_id]
        return [rows[k] for k in sorted(rows) if rows[k]["status"] == "active"]

    def save_clue(self, image_id: str, clue_type: str, value: str, text: str,
                  legibility: str, object_id: str, clue_id: int | None = None) -> dict:
        """Add a clue (clue_id None) or correct one (a new row with the same clue_id)."""
        if clue_type not in TIERS:
            raise ValueError(f"unknown clue type {clue_type!r}")
        if legibility not in LEGIBILITY:
            raise ValueError(f"legibility must be one of {LEGIBILITY}")
        value = check_value(clue_type, value, self.tables)
        text = text.strip()
        if not value and not text:
            raise ValueError("give a value or the literal text")
        object_id = object_id.strip()
        if not object_id:
            raise ValueError("give an object id (clues on the same sign share one)")
        if clue_id is None:
            clue_id = max(self.clues[image_id], default=0) + 1
        elif clue_id not in self.clues[image_id]:
            raise ValueError(f"image has no clue {clue_id}")
        row = {"time_utc": _now(), "annotator": self.annotator, "image_id": image_id,
               "clue_id": clue_id, "object_id": object_id, "tier": TIERS[clue_type],
               "type": clue_type, "value": value, "text": text, "legibility": legibility,
               "route": route_of(clue_type), "status": "active"}
        _append(self.clues_path, CLUE_FIELDS, row)
        self.clues[image_id][clue_id] = row
        return row

    def delete_clue(self, image_id: str, clue_id: int) -> None:
        """Mark a clue deleted: a new row, so the old one stays in the file."""
        row = dict(self.clues[image_id][clue_id], time_utc=_now(),
                   annotator=self.annotator, status="deleted")
        _append(self.clues_path, CLUE_FIELDS, row)
        self.clues[image_id][clue_id] = row

    def save_image(self, image_id: str, observations: str) -> None:
        """Store the observations and mark the image as done."""
        row = {"time_utc": _now(), "annotator": self.annotator, "image_id": image_id,
               "observations": observations.strip()}
        _append(self.images_path, IMAGE_FIELDS, row)
        self.observations[image_id] = row["observations"]
        self.done.add(image_id)

    def summary(self) -> list[dict]:
        """Per image: strongest tier, number of clues, and whether driving side is the only
        clue type (needed for the thesis text)."""
        rows = []
        for image_id in self.image_ids:
            clues = self.active_clues(image_id)
            tiers = {c["tier"] for c in clues}
            types = {c["type"] for c in clues}
            rows.append({
                "image_id": image_id,
                "done": int(image_id in self.done),
                "strongest_tier": "A" if "A" in tiers else ("B" if "B" in tiers else ""),
                "n_clues": len(clues),
                "n_objects": len({c["object_id"] for c in clues}),
                "only_driving_side": int(types == {"driving_side"}),
                "has_observations": int(bool(self.observations.get(image_id))),
            })
        return rows


def main() -> int:
    from lookups.tables import load_tables

    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--benchmark-dir", type=Path, required=True)
    args = parser.parse_args()

    folder = args.benchmark_dir
    annotation = Annotation(read_accepted(folder / "screening_log.csv"),
                            folder / "annotations.csv", folder / "annotation_images.csv",
                            load_tables(), annotator="")
    rows = annotation.summary()
    out = folder / "annotation_summary.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    done = [r for r in rows if r["done"]]
    tiers = Counter(r["strongest_tier"] or "none" for r in done)
    only_drive = sum(r["only_driving_side"] for r in done)
    print(f"Done: {len(done)} of {len(rows)} images")
    print(f"Strongest tier: {dict(tiers)}")
    if done:
        print(f"Only clue is driving side: {only_drive} of {len(done)} "
              f"({100 * only_drive / len(done):.1f}%)")
    print(f"Per image: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
