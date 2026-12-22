"""Reviewer smoke test, step 1 (laptop): write the reviewer's input summary for a few images.

The summary is what the AI reviewer reads next to the image: the stream outputs and the
fused search map of round 1 (no human evidence yet). Candidate areas and check requests
don't exist yet, so this summary is a first version; reviewer/summary.py will replace it.
The claim and the context are never part of it (CLAUDE.md, AI reviewer).

    uv run python -m pilot.reviewer_summaries --ids 1150295368766923 ... --out DIR

The summaries are built here because the SDSS data (country shapes, cities500) is only on
the laptop; the HPC job (pilot/reviewer_smoke.py) only reads the text files.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from sdss import parameters as p
from sdss.fusion import fuse
from sdss.grid import all_cells, load_cell_countries
from sdss.countries import load_country_shapes
from sdss.layers import globe_layer, plonk_layer
from lookups.places import Gazetteer

REPO = Path(__file__).resolve().parent.parent
DATA = Path("C:/Users/joepb/thesis_data")
GLOBE_DIR = DATA / "globe" / "globe_original_v1_a8fa8464"
PLONK_DIR = DATA / "plonk" / "PLONK_YFCC_4f358d09_n1000"


def country_names(path: Path = REPO / "data" / "geonames" / "countryInfo.txt") -> dict[str, str]:
    """ISO-2 -> English country name (GeoNames), so the reviewer reads names, not codes."""
    names = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        fields = line.split("\t")
        names[fields[0]] = fields[4]
    return names


def build_summary(image_id: str, world: dict, names: dict[str, str]) -> str:
    """The round-1 summary for one image, as plain text."""
    globe = json.loads((GLOBE_DIR / f"{image_id}.json").read_text(encoding="utf-8"))["result"]
    plonk = json.loads((PLONK_DIR / f"{image_id}.json").read_text(encoding="utf-8"))["samples"]

    # PLONK: share of its samples per country. Shares are shown as "most / many / some"
    # rather than numbers, in line with "no percentages" towards the user.
    counts = Counter()
    for lat, lon in zip(plonk["lat"], plonk["lon"]):
        match = world["shapes"].country_at(lat, lon)
        counts[match.iso if match else "sea"] += 1
    total = sum(counts.values())

    def share(n: int) -> str:
        return "most" if n / total >= 0.5 else "many" if n / total >= 0.2 else "some"

    plonk_lines = [f"- {share(n)} samples in {names.get(iso, 'the sea or no country')}"
                   for iso, n in counts.most_common(4) if n / total >= 0.05]

    # Search map: countries ranked by the fused mass of their cells in the 50% region.
    layers = [plonk_layer(plonk["lat"], plonk["lon"], world["cells"])]
    g = globe_layer(globe["country"], globe["city"], world["cells"], world["cell_countries"],
                    world["shapes"], world["gazetteer"])
    if g is not None:
        layers.append(g)
    surface = fuse(layers, world["cells"])
    region = surface.region(p.INNER_REGION)
    mass = Counter()
    for cell in region:
        for iso in world["cell_countries"].countries_of(cell):
            mass[iso] += surface.probabilities[cell]
    map_countries = ", ".join(names.get(iso, iso) for iso, _ in mass.most_common(5))

    globe_country = names.get(globe["country"], globe["country_name"] or "none")
    return "\n".join([
        "Round 1. No human evidence yet.",
        "",
        "GLOBE (sees the image only):",
        f"- Prediction: {globe['city'] or 'no city'}, {globe_country}",
        f"- Its reasoning: {globe['reasoning'] or 'none'}",
        "",
        "PLONK (sees the image only; 1,000 sampled locations):",
        *plonk_lines,
        "",
        "Search map (PLONK and GLOBE combined):",
        f"- Most likely areas lie in: {map_countries}",
        f"- The most likely areas cover {len(region)} grid cells of about 110 km across.",
    ])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ids", nargs="+", required=True, help="image ids (validation only)")
    parser.add_argument("--out", type=Path, required=True, help="folder for the .txt summaries")
    args = parser.parse_args()

    print("Loading grid, countries and cities500 (takes a few seconds)...")
    world = {"cells": all_cells(), "cell_countries": load_cell_countries(),
             "shapes": load_country_shapes(), "gazetteer": Gazetteer()}
    names = country_names()
    args.out.mkdir(parents=True, exist_ok=True)
    for image_id in args.ids:
        text = build_summary(image_id, world, names)
        (args.out / f"{image_id}.txt").write_text(text + "\n", encoding="utf-8")
        print(f"{image_id}: written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
