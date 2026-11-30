"""Draw GLOBE's clue boxes on the original image, to check by eye whether they are usable.

Pilot code (may be thrown away). Reads a result JSON written by globe_smoke.py with --schema.
"""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# One colour per clue type, so the picture shows at a glance what kind of clue each box is.
TYPE_COLOURS = {
    "script": "red",
    "driving_side": "orange",
    "phone_code": "magenta",
    "country_name": "lime",
    "place_name": "cyan",
    "other": "yellow",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    record = json.loads(args.result.read_text(encoding="utf-8"))
    if not record.get("parsed"):
        raise SystemExit("No valid JSON in this result; nothing to draw.")

    info = record["image"]
    # The model gives boxes in pixels of the resized image it saw; scale them back.
    scale_x = info["width"] / info["model_input_width"]
    scale_y = info["height"] / info["model_input_height"]

    img = Image.open(args.image).convert("RGB")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=28)
    except TypeError:  # older Pillow versions have no size argument
        font = ImageFont.load_default()

    clues = record["parsed"]["clues"]
    print(f"{len(clues)} clues; model input {info['model_input_width']}x"
          f"{info['model_input_height']}, original {info['width']}x{info['height']}")
    for clue in clues:
        box = clue["bbox_2d"]
        label = f"{clue['object_id']}: {clue['type']} = {clue['value']}"
        if box is None:
            print(f"  {label}  (no box)")
            continue
        x1, y1, x2, y2 = box
        # A box outside the resized image suggests the model used another coordinate
        # system (e.g. 0-1000 like Qwen2-VL); worth knowing for the crops decision.
        inside = (0 <= x1 < x2 <= info["model_input_width"]
                  and 0 <= y1 < y2 <= info["model_input_height"])
        orig = [round(x1 * scale_x), round(y1 * scale_y), round(x2 * scale_x), round(y2 * scale_y)]
        print(f"  {label}  model box {box} -> original {orig}"
              f"{'' if inside else '  WARNING: outside model input'}")
        colour = TYPE_COLOURS.get(clue["type"], "white")
        draw.rectangle(orig, outline=colour, width=4)
        draw.text((orig[0] + 4, max(0, orig[1] - 32)), label, fill=colour, font=font)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    img.save(args.out)
    print(f"Saved {args.out}")


if __name__ == "__main__":
    main()
