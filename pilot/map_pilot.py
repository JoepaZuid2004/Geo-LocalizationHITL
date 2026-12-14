"""Check maps for the pilot images: PLONK + GLOBE fused, no clues (variant A).

For every image in the manifest: build the PLONK and GLOBE layers from the cached stream
results, fuse them, write an HTML map, and record where the true location falls.

    uv run python -m pilot.map_pilot --globe DIR --plonk DIR --manifest FILE --out DIR

(`-m` from the repo root, so Python finds the sdss and lookups packages.)

Throwaway check script: the real pipeline comes later. The pilot images are validation
data, so looking at these results is allowed.
"""

import argparse
import csv
import json
import statistics
from pathlib import Path

from lookups.places import Gazetteer
from sdss import parameters as p
from sdss.countries import load_country_shapes
from sdss.fusion import fuse, values_at
from sdss.grid import all_cells, cell_centre, cell_of, distance_km, load_cell_countries
from sdss.layers import globe_layer, plonk_layer
from sdss.mapview import make_map


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--globe", type=Path, required=True, help="folder with GLOBE results")
    parser.add_argument("--plonk", type=Path, required=True, help="folder with PLONK results")
    parser.add_argument("--manifest", type=Path, required=True, help="manifest.csv with the truth")
    parser.add_argument("--out", type=Path, required=True, help="folder for maps + summary.csv")
    parser.add_argument("--n-samples", type=int, default=1000,
                        help="use the first N PLONK samples (the pilot has 10,000)")
    parser.add_argument("--plonk-min", type=float, default=p.PLONK_MIN_VALUE,
                        help="minimum of the PLONK layer (tuning)")
    parser.add_argument("--globe-min", type=float, default=p.GLOBE_MIN_VALUE,
                        help="GLOBE's rest-of-world value (tuning)")
    parser.add_argument("--globe-decay", type=float, default=p.GLOBE_DECAY_KM,
                        help="GLOBE distance decay in km (tuning)")
    parser.add_argument("--plonk-bandwidth", type=float, default=p.PLONK_BANDWIDTH_KM,
                        help="PLONK kernel bandwidth in km (tuning)")
    parser.add_argument("--no-maps", action="store_true",
                        help="only the summary: faster when comparing settings")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    cells = all_cells()
    cell_countries = load_cell_countries()
    country_shapes = load_country_shapes()
    gazetteer = Gazetteer()

    with args.manifest.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    summary = []
    for row in rows:
        image_id = row["id"]
        truth_lat, truth_lon = float(row["latitude"]), float(row["longitude"])
        globe = json.loads((args.globe / f"{image_id}.json").read_text(encoding="utf-8"))["result"]
        samples = json.loads((args.plonk / f"{image_id}.json").read_text(encoding="utf-8"))["samples"]

        layers = [plonk_layer(samples["lat"][:args.n_samples], samples["lon"][:args.n_samples],
                              cells, minimum=args.plonk_min, bandwidth_km=args.plonk_bandwidth)]
        g = globe_layer(globe["country"], globe["city"], cells, cell_countries,
                        country_shapes, gazetteer, minimum=args.globe_min,
                        decay_km=args.globe_decay)
        if g is not None:
            layers.append(g)
        surface = fuse(layers, cells)

        truth_cell = cell_of(truth_lat, truth_lon)
        level = surface.levels[truth_cell]
        peak_lon, peak_lat = cell_centre(layers[0].details["peak_cell"])
        markers = [(truth_lat, truth_lon, f"truth: {row['city']}, {row['country']}", "green"),
                   (peak_lat, peak_lon, "PLONK peak cell", "orange")]
        city = g.details["city_match"] if g else None
        if city:
            markers.append((city["lat"], city["lon"], f"GLOBE: {city['name']}", "blue"))
        if not args.no_maps:
            make_map(layers, surface, markers).save(str(args.out / f"{image_id}.html"))

        at_truth = values_at(layers, truth_cell)
        summary.append({
            "id": image_id,
            "true_country": row["country"],
            "globe_country": globe["country"],
            "globe_city": globe["city"],
            "globe_city_found": bool(city),
            "plonk_peak_km": round(distance_km(truth_lat, truth_lon, peak_lat, peak_lon)),
            "globe_city_km": round(distance_km(truth_lat, truth_lon, city["lat"], city["lon"]))
                             if city else "",
            "truth_level": round(level, 3),
            "in_50": level < p.SUPPORT_REGION,
            "in_90": level < p.CONTRADICTION_REGION,
            "entropy": round(surface.entropy, 3),
            "cells_50": len(surface.region(p.SUPPORT_REGION)),
            "cells_90": len(surface.region(p.CONTRADICTION_REGION)),
            "plonk_at_truth": round(at_truth["plonk"], 3),
            "globe_at_truth": round(at_truth["globe"], 3) if "globe" in at_truth else "",
        })
        print(f"{image_id}: truth {row['country']}, GLOBE {globe['country']}, "
              f"level {level:.2f}", flush=True)

    with (args.out / "summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)

    n = len(summary)
    print(f"\n{n} images, PLONK {args.n_samples} samples + GLOBE, no clues; "
          f"minimum PLONK {args.plonk_min}, GLOBE {args.globe_min}; "
          f"GLOBE decay {args.globe_decay} km, PLONK bandwidth {args.plonk_bandwidth} km")
    print(f"truth inside 50% region: {sum(s['in_50'] for s in summary)}/{n}")
    print(f"truth inside 90% region: {sum(s['in_90'] for s in summary)}/{n}")
    print(f"median truth level: {statistics.median(s['truth_level'] for s in summary):.2f}")
    print(f"median entropy: {statistics.median(s['entropy'] for s in summary):.2f}")
    print(f"median region size, cells: 50% {statistics.median(s['cells_50'] for s in summary):.0f}, "
          f"90% {statistics.median(s['cells_90'] for s in summary):.0f}")
    print(f"GLOBE city found in cities500: {sum(s['globe_city_found'] for s in summary)}/{n}")
    print(f"Maps and summary.csv in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
