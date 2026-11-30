"""Save, per GLOBE clue, the full image with only that box and a crop of the box.

Pilot code (may be thrown away). Reads a result JSON written by globe_smoke.py with --schema.
One image per clue avoids overlapping boxes; the crop is what a journalist would see
in the review step.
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
# Boxes are tight around text; a margin shows the journalist some context around it.
CROP_MARGIN_FRACTION = 0.25
CROP_MARGIN_MIN_PX = 40


def load_font(size: int) -> ImageFont.ImageFont:
    """Return Pillow's built-in font at the given size, if this Pillow version allows it."""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # older Pillow versions have no size argument
        return ImageFont.load_default()


def crop_with_margin(img: Image.Image, box: list[int]) -> Image.Image:
    """Return the box region plus a margin, clipped to the image edges."""
    x1, y1, x2, y2 = box
    mx = max(CROP_MARGIN_MIN_PX, round((x2 - x1) * CROP_MARGIN_FRACTION))
    my = max(CROP_MARGIN_MIN_PX, round((y2 - y1) * CROP_MARGIN_FRACTION))
    return img.crop((max(0, x1 - mx), max(0, y1 - my),
                     min(img.width, x2 + mx), min(img.height, y2 + my)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    record = json.loads(args.result.read_text(encoding="utf-8"))
    if not record.get("parsed"):
        raise SystemExit("No valid JSON in this result; nothing to draw.")

    info = record["image"]
    # The model gives boxes in pixels of the resized image it saw; scale them back.
    scale_x = info["width"] / info["model_input_width"]
    scale_y = info["height"] / info["model_input_height"]

    original = Image.open(args.image).convert("RGB")
    # Scale line and text with the image: a fixed 5 px line covered whole text boxes
    # on the 512 px high OSV-5M images.
    line = max(1, round(min(original.size) / 300))
    font_size = max(12, round(original.height / 35))
    font = load_font(font_size)
    banner = round(font_size * 1.6)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    clues = record["parsed"]["clues"]
    print(f"{args.result.name}: {len(clues)} clues; model input {info['model_input_width']}x"
          f"{info['model_input_height']}, original {info['width']}x{info['height']}")
    for n, clue in enumerate(clues, start=1):
        box = clue.get("bbox_2d")
        label = f"clue {n} | {clue['object_id']}: {clue['type']} = {clue['value']} | text: {clue['text']}"
        if box is None:  # possible with schema v1, not with v2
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
        # The label goes in a black strip added above the image, so it covers nothing.
        img = Image.new("RGB", (original.width, original.height + banner), "black")
        img.paste(original, (0, banner))
        draw = ImageDraw.Draw(img)
        draw.text((6, round(font_size * 0.25)), label, fill=colour, font=font)
        # Pillow draws the outline inwards from the given corners; widening the corners
        # by the line width puts the line just outside the box, so the content stays visible.
        bx1, by1, bx2, by2 = orig
        draw.rectangle([bx1 - line, by1 - line + banner, bx2 + line, by2 + line + banner],
                       outline=colour, width=line)

        name = f"{args.result.stem}_clue{n}_{clue['object_id']}_{clue['type']}"
        img.save(args.out_dir / f"{name}.png")
        if inside:
            crop_with_margin(original, orig).save(args.out_dir / f"{name}_crop.png")

    print(f"Saved images to {args.out_dir}")


if __name__ == "__main__":
    main()
