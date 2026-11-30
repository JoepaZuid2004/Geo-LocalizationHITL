"""Build a review sheet for the GLOBE pilot: review.csv to fill in, review.html to look at.

Pilot code (may be thrown away). One row per schema-v2 clue. Fill in value_correct and
box_usable (y / n) and an optional comment in review.csv; review.html shows each clue's
crop and boxed image next to the ground truth. Both files stay in the run folder, and the
page only uses local files, so nothing is uploaded anywhere.
"""

import argparse
import csv
import html
import json
from pathlib import Path

SCHEMA = "globe_schema_v2"
REVIEW_COLUMNS = ["value_correct", "box_usable", "comment"]


def box_image_name(result_stem: str, n: int, clue: dict) -> str:
    """Return the file name draw_boxes.py gave this clue's image (without extension)."""
    return f"{result_stem}_clue{n}_{clue['object_id']}_{clue['type']}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args()

    csv_out = args.run_dir / "review.csv"
    # Never overwrite a sheet that may already contain your judgements.
    if csv_out.exists():
        raise SystemExit(f"{csv_out} already exists; rename or remove it first.")

    with (args.run_dir / "manifest.csv").open(newline="", encoding="utf-8") as f:
        manifest = list(csv.DictReader(f))

    rows = []
    cards = []
    for truth in manifest:
        image_id = truth["id"]
        result_stem = f"{image_id}_{SCHEMA}"
        record = json.loads((args.run_dir / f"{result_stem}.json").read_text(encoding="utf-8"))
        parsed = record.get("parsed") or {}
        prediction = parsed.get("prediction", {})
        place = ", ".join(x for x in (truth.get("city"), truth.get("region"), truth["country"]) if x)

        cards.append(
            f'<h2 id="{image_id}">{html.escape(image_id)}</h2>'
            f"<p><b>Truth:</b> {html.escape(place)} "
            f"({truth['latitude']}, {truth['longitude']}) &nbsp; "
            f"<b>GLOBE v2:</b> {html.escape(str(prediction.get('country')))}, "
            f"{html.escape(str(prediction.get('city')))}</p>"
            f"<details><summary>Reasoning</summary><p>"
            f"{html.escape(str(parsed.get('reasoning', '')))}</p></details>"
        )
        for n, clue in enumerate(parsed.get("clues", []), start=1):
            key = f"{image_id}#{n}"
            rows.append({
                "clue_key": key, "image_id": image_id, "true_country": truth["country"],
                "clue_n": n, "object_id": clue["object_id"], "type": clue["type"],
                "value": clue["value"], "text": clue["text"],
                **{c: "" for c in REVIEW_COLUMNS},
            })
            name = box_image_name(result_stem, n, clue)
            crop = Path("boxes") / image_id / f"{name}_crop.png"
            full = Path("boxes") / image_id / f"{name}.png"
            crop_html = (f'<img src="{crop.as_posix()}" class="crop">'
                         if (args.run_dir / crop).exists() else "<i>no crop</i>")
            cards.append(
                f'<div class="clue"><div>{crop_html}</div><div>'
                f"<b>{html.escape(key)}</b><br>"
                f"type: <b>{html.escape(clue['type'])}</b><br>"
                f"value: {html.escape(str(clue['value']))}<br>"
                f"text: {html.escape(str(clue['text']))}<br>"
                f'<a href="{full.as_posix()}" target="_blank">full image with box</a>'
                f"</div></div>"
            )

    # utf-8-sig adds a marker so Excel shows non-Latin text (Greek, Cyrillic) correctly.
    with csv_out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    page = (
        "<!doctype html><html><head><meta charset='utf-8'><title>GLOBE pilot review</title>"
        "<style>body{font-family:sans-serif;max-width:1100px;margin:auto;padding:0 16px}"
        ".clue{display:flex;gap:16px;border-top:1px solid #ccc;padding:8px 0}"
        ".crop{max-width:420px;max-height:260px}h2{margin-top:40px}</style></head><body>"
        f"<h1>GLOBE pilot review ({len(rows)} clues)</h1>"
        "<p>Fill in value_correct and box_usable (y / n) per clue_key in review.csv.</p>"
        + "".join(cards) + "</body></html>"
    )
    (args.run_dir / "review.html").write_text(page, encoding="utf-8")
    print(f"{len(rows)} clues. Saved {csv_out} and {args.run_dir / 'review.html'}")


if __name__ == "__main__":
    main()
