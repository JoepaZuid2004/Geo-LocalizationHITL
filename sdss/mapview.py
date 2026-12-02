"""HTML maps to check the SDSS by eye (folium, which draws Leaflet web maps).

Open the file in a browser; layers can be switched on and off at the top right.
The layers are stored inside the HTML file; only the basemap tiles are fetched online
(allowed in CLAUDE.md). The files contain case data, so keep them outside the repo.
"""

import folium

from sdss import parameters as p
from sdss.fusion import Surface
from sdss.grid import cell_polygon, cells_outline
from sdss.layers import Layer

COLOURS = {"plonk": "#e6550d", "globe": "#3182bd", "fused": "#756bb1", "clue": "#31a354"}


def cells_geojson(values: dict[str, float], minimum: float) -> dict:
    """GeoJSON of the cells whose value is above `minimum`; the value is a property.

    Cells at the minimum carry no information and would make the file huge
    (~41,000 hexagons), so they are left out: no colour means "minimum".
    """
    features = [
        {"type": "Feature",
         "geometry": {"type": "Polygon", "coordinates": [cell_polygon(cell)]},
         "properties": {"cell": cell, "value": round(value, 4)}}
        for cell, value in sorted(values.items()) if value > minimum
    ]
    return {"type": "FeatureCollection", "features": features}


def _add_cells(fmap: folium.Map, name: str, values: dict[str, float], colour: str,
               minimum: float, show: bool) -> None:
    # Opacity follows the value: value 1 is solid, low values fade out.
    folium.GeoJson(
        cells_geojson(values, minimum),
        name=name,
        show=show,
        # Opacity at least 0.1, so cells with very low values stay visible.
        style_function=lambda feature: {"fillColor": colour, "fillOpacity":
                                        max(0.1, 0.75 * feature["properties"]["value"]),
                                        "weight": 0},
        tooltip=folium.GeoJsonTooltip(fields=["value"]),
    ).add_to(fmap)


def _add_region(fmap: folium.Map, name: str, cells: set[str], dash: str | None) -> None:
    outline = cells_outline(cells)
    if outline is None:
        return
    folium.GeoJson(
        outline,
        name=name,
        style_function=lambda _: {"color": "black", "weight": 2, "fill": False,
                                  "dashArray": dash},
    ).add_to(fmap)


def make_map(layers: list[Layer], surface: Surface,
             markers: list[tuple[float, float, str, str]]) -> folium.Map:
    """Map with every layer, the fused surface, its 50% / 90% regions and markers.

    markers: (lat, lon, label, colour) with a folium colour name, e.g. "green".
    """
    # OpenStreetMap tiles: open data, no account or API key (CartoDB now needs a key).
    fmap = folium.Map(location=[20, 0], zoom_start=2, tiles="OpenStreetMap")

    for layer in layers:
        kind = layer.name.split(":")[0]  # "clue:3" -> "clue"
        # Each layer type has its own minimum; cells at it are left out.
        _add_cells(fmap, f"layer: {layer.name}", layer.values, COLOURS.get(kind, "gray"),
                   min(layer.values.values()), show=False)

    # Probabilities are tiny numbers; relative to the best cell they read like layers.
    top = max(surface.probabilities.values())
    relative = {cell: prob / top for cell, prob in surface.probabilities.items()}
    _add_cells(fmap, "fused (relative to best cell)", relative, COLOURS["fused"], 0.01, show=True)
    _add_region(fmap, f"{p.SUPPORT_REGION:.0%} region", surface.region(p.SUPPORT_REGION), None)
    _add_region(fmap, f"{p.CONTRADICTION_REGION:.0%} region",
                surface.region(p.CONTRADICTION_REGION), "6 6")

    for lat, lon, label, colour in markers:
        folium.Marker([lat, lon], tooltip=label, icon=folium.Icon(color=colour)).add_to(fmap)
    if markers:
        lats = [m[0] for m in markers]
        lons = [m[1] for m in markers]
        fmap.fit_bounds([[min(lats) - 2, min(lons) - 2], [max(lats) + 2, max(lons) + 2]])

    folium.LayerControl(collapsed=False).add_to(fmap)
    return fmap
