"""Automatic scoring of a GLOBE pilot run: one row per image in scores.csv, plus a summary.

Pilot code (may be thrown away). Compares the original prompt and schema v2 with the
ground truth in manifest.csv. Clue correctness and box quality are judged by hand
(see make_review.py); this script only scores what code can check.
"""

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

ORIGINAL = "globe_original_v1"
SCHEMA = "globe_schema_v2"
CLUE_TYPES = ["script", "driving_side", "phone_code", "country_name", "place_name", "other"]
# A box covering at least this share of the model input is a "whole image" box: no useful crop.
FULL_IMAGE_SHARE = 0.9
# Common spellings GLOBE may use that differ from the GeoNames country names.
# Pilot-only; unmatched names are listed so this table can be extended by hand.
ALIASES = {
    "usa": "US", "united states of america": "US", "uk": "GB", "england": "GB",
    "scotland": "GB", "wales": "GB", "great britain": "GB", "russian federation": "RU",
    "czech republic": "CZ", "swaziland": "SZ", "ivory coast": "CI", "cote d'ivoire": "CI",
    "korea": "KR", "republic of korea": "KR", "the netherlands": "NL", "holland": "NL",
    "macedonia": "MK", "burma": "MM", "east timor": "TL", "cape verde": "CV",
    "faroe islands": "FO", "turkey": "TR", "türkiye": "TR",
}


def load_country_names(country_info: Path) -> dict[str, str]:
    """Map lower-case country names (GeoNames + aliases) to ISO-2 codes."""
    names = dict(ALIASES)
    for line in country_info.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        fields = line.split("\t")
        names[fields[4].strip().lower()] = fields[0]
    return names


def to_iso(name: str | None, names: dict[str, str]) -> str | None:
    """Return the ISO-2 code for a country name, or None if it is unknown."""
    if not name:
        return None
    return names.get(name.strip().strip(".").lower())


def parse_original(text: str) -> tuple[str | None, str | None]:
    """Return (country, city) from the <answer> part of the original prompt's output."""
    answer = text.split("<answer>")[-1]
    country = re.search(r"country:\s*(.+)", answer)
    city = re.search(r"city:\s*(.+)", answer)
    return (country.group(1).strip() if country else None,
            city.group(1).strip() if city else None)


def same_city(predicted: str | None, true: str) -> bool:
    """Rough city check: equal or one contains the other, ignoring case.

    Spelling differs between sources (e.g. "Kyiv"/"Kiev"), so a False here still needs a
    look; a proper distance check needs GeoNames cities500 (later component).
    """
    if not predicted or not true:
        return False
    p, t = predicted.lower().strip(), true.lower().strip()
    return p == t or p in t or t in p


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--country-info", type=Path, default=Path("data/geonames/countryInfo.txt"))
    args = parser.parse_args()

    names = load_country_names(args.country_info)
    with (args.run_dir / "manifest.csv").open(newline="", encoding="utf-8") as f:
        manifest = list(csv.DictReader(f))

    rows = []
    unmatched = set()
    for truth in manifest:
        image_id = truth["id"]
        orig = json.loads((args.run_dir / f"{image_id}_{ORIGINAL}.json").read_text(encoding="utf-8"))
        v2 = json.loads((args.run_dir / f"{image_id}_{SCHEMA}.json").read_text(encoding="utf-8"))

        o_country, o_city = parse_original(orig["output_text"])
        parsed = v2.get("parsed") or {}
        prediction = parsed.get("prediction", {})
        s_country, s_city = prediction.get("country"), prediction.get("city")
        o_iso, s_iso = to_iso(o_country, names), to_iso(s_country, names)
        for name, iso in ((o_country, o_iso), (s_country, s_iso)):
            if name and iso is None:
                unmatched.add(name)

        clues = parsed.get("clues", [])
        types = Counter(c["type"] for c in clues)
        area = v2["image"]["model_input_width"] * v2["image"]["model_input_height"]
        full_boxes = sum(
            1 for c in clues if c.get("bbox_2d")
            and (c["bbox_2d"][2] - c["bbox_2d"][0]) * (c["bbox_2d"][3] - c["bbox_2d"][1])
            >= FULL_IMAGE_SHARE * area
        )

        row = {
            "image_id": image_id,
            "true_country": truth["country"],
            "true_city": truth.get("city", ""),
            "orig_country": o_country, "orig_iso": o_iso,
            "orig_country_ok": o_iso == truth["country"],
            "orig_city": o_city, "orig_city_match": same_city(o_city, truth.get("city", "")),
            "orig_finish": orig["finish_reason"], "orig_s": orig["duration_s"],
            "v2_json_valid": v2["json_valid"], "v2_finish": v2["finish_reason"],
            "v2_country": s_country, "v2_iso": s_iso,
            "v2_country_ok": s_iso == truth["country"],
            "v2_city": s_city, "v2_city_match": same_city(s_city, truth.get("city", "")),
            "v2_s": v2["duration_s"],
            "n_clues": len(clues),
            "n_full_image_boxes": full_boxes,
        }
        row.update({f"n_{t}": types.get(t, 0) for t in CLUE_TYPES})
        rows.append(row)

    out = args.run_dir / "scores.csv"
    # utf-8-sig adds a marker so Excel shows non-Latin text (Greek, Cyrillic) correctly.
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    n = len(rows)

    def share(key: str) -> str:
        k = sum(1 for r in rows if r[key])
        return f"{k}/{n} ({100 * k / n:.0f}%)"

    print(f"Images: {n}")
    print(f"Country correct   original: {share('orig_country_ok')}   v2: {share('v2_country_ok')}")
    print(f"City name match   original: {share('orig_city_match')}   v2: {share('v2_city_match')}"
          "   (rough: spelling differences count as wrong)")
    print(f"v2 JSON valid: {share('v2_json_valid')}")
    cut = sum(1 for r in rows if "length" in (r["orig_finish"], r["v2_finish"]))
    print(f"Answers cut off (max_tokens): {cut}")
    total = Counter()
    for r in rows:
        total.update({t: r[f"n_{t}"] for t in CLUE_TYPES})
    print(f"Clues: {sum(r['n_clues'] for r in rows)} total, "
          f"{sum(r['n_full_image_boxes'] for r in rows)} with a whole-image box")
    print("  per type: " + ", ".join(f"{t} {total[t]}" for t in CLUE_TYPES))
    mean = lambda key: sum(r[key] for r in rows) / n
    print(f"Mean time per request: original {mean('orig_s'):.1f} s, v2 {mean('v2_s'):.1f} s")
    if unmatched:
        print(f"Country names not recognised (extend ALIASES?): {sorted(unmatched)}")
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
