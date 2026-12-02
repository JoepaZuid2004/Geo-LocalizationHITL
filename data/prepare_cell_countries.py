"""Build the table H3 cell -> countries from the Natural Earth country polygons.

Run once from the repo root (takes a minute or two):

    uv run python data/prepare_cell_countries.py

Writes data/h3/cell_countries_res3.json. The SDSS needs it to turn country-level
evidence (clues, GLOBE's country) into values per cell. The output is deterministic
(no timestamp, sorted keys): running the script again must give a byte-identical file,
which is an easy reproducibility check.

Choices:
- A cell belongs to every country it overlaps ("overlap" mode), not only the country
  that holds its centre. A border cell then counts for both countries, and a country
  smaller than a cell (Luxembourg, Singapore) still gets cells.
- Join on ISO_A2_EH, not ISO_A2 (ISO_A2 is -99 for e.g. France and Norway).
- Areas without an ISO code (ISO_A2_EH = -99) are assigned to the country ISO 3166
  includes them in (NO_ISO_TO_COUNTRIES); otherwise their cells would have no country
  and a correct country clue would count as incompatible there. Any other area without
  a code is skipped and listed in the output's _meta.
"""

import hashlib
import json
from importlib.metadata import version
from pathlib import Path

import h3
import shapefile  # the pyshp package

REPO = Path(__file__).resolve().parent.parent
SOURCE = REPO / "data" / "naturalearth" / "ne_50m_admin_0_countries.zip"
RESOLUTION = 3
OUT = REPO / "data" / "h3" / f"cell_countries_res{RESOLUTION}.json"
ISO_FIELD = "ISO_A2_EH"
# Natural Earth NAME -> ISO-2 codes for areas without their own ISO code. Siachen is
# disputed between India and Pakistan, so it gets both.
NO_ISO_TO_COUNTRIES = {
    "N. Cyprus": ["CY"],
    "Somaliland": ["SO"],
    "Siachen Glacier": ["IN", "PK"],
}
# A cell that overlaps a polygon has its centre close to that polygon. A centre far
# outside the polygon's bounding box means H3 misread the polygon (e.g. wrapped it the
# wrong way around the antimeridian), so it is reported. Margins in degrees; longitude
# needs more because a degree of longitude is short near the poles.
MARGIN_LAT = 2.0
MARGIN_LON = 5.0


def lon_gap(lon: float, min_lon: float, max_lon: float) -> float:
    """Degrees of longitude between lon and the range [min_lon, max_lon], across ±180."""
    if min_lon <= lon <= max_lon:
        return 0.0
    # (a - b + 180) % 360 - 180 gives the shortest signed difference on a circle.
    return min(abs((lon - edge + 180) % 360 - 180) for edge in (min_lon, max_lon))


def cells_for_part(rings: list) -> tuple[set[str], list[str]]:
    """Cells overlapping one polygon part (GeoJSON rings, (lon, lat)), plus warnings."""
    shape = h3.geo_to_h3shape({"type": "Polygon", "coordinates": rings})
    cells = set(h3.h3shape_to_cells_experimental(shape, RESOLUTION, contain="overlap"))
    outer = rings[0]
    if not cells:
        # A tiny island inside one cell: take the cell under its first vertex.
        lon, lat = outer[0][0], outer[0][1]
        cells = {h3.latlng_to_cell(lat, lon, RESOLUTION)}

    lons = [point[0] for point in outer]
    lats = [point[1] for point in outer]
    warnings = []
    for cell in cells:
        lat, lon = h3.cell_to_latlng(cell)
        if (lat < min(lats) - MARGIN_LAT or lat > max(lats) + MARGIN_LAT
                or lon_gap(lon, min(lons), max(lons)) > MARGIN_LON):
            warnings.append(f"cell {cell} at lat {lat:.1f}, lon {lon:.1f} is far from its polygon")
    return cells, warnings


def main() -> int:
    cell_countries: dict[str, set[str]] = {}
    skipped, warnings = [], []

    with shapefile.Reader(str(SOURCE)) as reader:
        for item in reader.iterShapeRecords():
            fields = item.record.as_dict()
            iso, name = fields[ISO_FIELD], fields["NAME"]
            if iso != "-99":
                isos = [iso]
            elif name in NO_ISO_TO_COUNTRIES:
                isos = NO_ISO_TO_COUNTRIES[name]
            else:
                skipped.append(name)
                continue
            geo = item.shape.__geo_interface__
            # A MultiPolygon is a list of Polygons (e.g. a country with islands); each
            # part is handled on its own so the distance check uses that part's extent.
            parts = [geo["coordinates"]] if geo["type"] == "Polygon" else geo["coordinates"]
            for rings in parts:
                cells, part_warnings = cells_for_part(rings)
                warnings.extend(f"{name}: {w}" for w in part_warnings)
                for cell in cells:
                    cell_countries.setdefault(cell, set()).update(isos)

    output = {
        "_meta": {
            "description": "H3 cell -> ISO-2 codes of all countries the cell overlaps",
            "source": SOURCE.name,
            "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
            "iso_field": ISO_FIELD,
            "resolution": RESOLUTION,
            "contain": "overlap",
            "h3": version("h3"),
            "pyshp": version("pyshp"),
            "assigned_without_iso": NO_ISO_TO_COUNTRIES,
            "skipped_without_iso": sorted(skipped),
        },
        "cells": {cell: sorted(isos) for cell, isos in sorted(cell_countries.items())},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":")) + "\n",
                   encoding="utf-8")

    countries = {iso for isos in cell_countries.values() for iso in isos}
    border = sum(1 for isos in cell_countries.values() if len(isos) > 1)
    print(f"{len(cell_countries)} land cells, {len(countries)} countries, {border} border cells")
    print(f"Skipped (no ISO code): {', '.join(sorted(skipped)) or 'none'}")
    print(f"Warnings: {len(warnings)}")
    for warning in warnings[:20]:
        print("  " + warning)
    print(f"Written: {OUT}")
    print(f"SHA-256: {hashlib.sha256(OUT.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
