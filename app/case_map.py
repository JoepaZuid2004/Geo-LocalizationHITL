"""The search map the journalist sees (CLAUDE.md, Display: no percentages).

Cells are coloured in 5 classes by the cumulative levels of the fused map: the cells
holding the top 10% / 25% / 50% / 75% / 90%; the rest stays uncoloured. The legend says
"more likely -> less likely", never a number.

Every layer can be switched on and off in the map's layer menu (top right): the search
map, PLONK, GLOBE, each clue and evidence layer, the candidates, the confirmed area and
the claim. Switching is only viewing: it changes nothing and is not logged.

Cells of one class are merged into one shape: a hexagon per cell made a 17 MB page when
the map is spread out (thousands of coloured cells); merged it is a few hundred KB.
"""

import folium
from shapely.geometry import mapping

from cases.report import describe_evidence
from cases.session import CaseSession
from cases.truth import Truth
from sdss import parameters as p
from sdss.grid import cell_polygon, cells_outline
from sdss.layers import Layer

# Search-map classes: upper bound of the cumulative level and colour, most likely first
# (a sequential purple ramp: dark = more likely).
CLASSES = [(0.10, "#3f007d"), (0.25, "#6a51a3"), (0.50, "#9e9ac8"), (0.75, "#cbc9e2"),
           (0.90, "#efedf5")]
# Single layers: value bands (lower bound, opacity); values are relative to the layer's
# best cell (1). Cells at the layer's minimum are left out.
BANDS = [(0.75, 0.65), (0.5, 0.45), (0.25, 0.3), (0.0, 0.15)]
LAYER_COLOURS = {"plonk": "#e6550d", "globe": "#3182bd", "clue": "#31a354",
                 "evidence": "#636363"}
EVIDENCE_COLOURS = {"location_match": "#1a9850", "area_ruled_out": "#d73027",
                    "supporting_region": "#fdae61"}


def colour_of(level: float) -> str | None:
    """The class colour of a cell by its level (share of the total in more likely cells)."""
    for upper, colour in CLASSES:
        if level < upper:
            return colour
    return None


def _merged(groups: dict[tuple, set[str]], style) -> dict:
    """One GeoJSON feature per group of cells; style(key) gives its properties."""
    return {"type": "FeatureCollection",
            "features": [{"type": "Feature", "geometry": cells_outline(cells),
                          "properties": style(key)} for key, cells in groups.items() if cells]}


def _search_map(session: CaseSession) -> folium.FeatureGroup:
    groups: dict[str, set[str]] = {}
    for cell, level in session.surface.levels.items():
        colour = colour_of(level)
        if colour is not None:
            groups.setdefault(colour, set()).add(cell)
    group = folium.FeatureGroup(name="search map (all layers combined)", show=True)
    folium.GeoJson(_merged(groups, lambda colour: {"colour": colour}),
                   style_function=lambda f: {"fillColor": f["properties"]["colour"],
                                             "fillOpacity": 0.55, "weight": 0}).add_to(group)
    return group


def _single_layer(layer: Layer, label: str) -> folium.FeatureGroup:
    """One input layer in value bands, hidden until switched on."""
    colour = LAYER_COLOURS.get(layer.name.split(":")[0], "#636363")
    minimum = min(layer.values.values())
    groups: dict[float, set[str]] = {}
    for cell, value in layer.values.items():
        if value > minimum:
            opacity = next(o for lower, o in BANDS if value > lower)
            groups.setdefault(opacity, set()).add(cell)
    group = folium.FeatureGroup(name=label, show=False)
    folium.GeoJson(_merged(groups, lambda opacity: {"opacity": opacity}),
                   style_function=lambda f: {"fillColor": colour, "weight": 0,
                                             "fillOpacity": f["properties"]["opacity"]}
                   ).add_to(group)
    return group


def _outline(geojson: dict, colour: str, tooltip: str, dash: str | None = None,
             fill: bool = False) -> folium.GeoJson:
    return folium.GeoJson(
        geojson, tooltip=tooltip,
        style_function=lambda _: {"color": colour, "weight": 2.5, "dashArray": dash,
                                  "fill": fill, "fillColor": colour, "fillOpacity": 0.15})


def layer_label(session: CaseSession, name: str) -> str:
    if name in ("plonk", "globe"):
        return name.upper()
    return f"{name}: {describe_evidence(session.items[name], session)}"


def legend_html() -> str:
    swatches = "".join(f'<span style="background:{c};display:inline-block;width:22px;'
                       f'height:12px;border:1px solid #999"></span>' for _, c in CLASSES)
    return (f'<div style="font-size:13px">more likely {swatches} less likely '
            f'&nbsp;·&nbsp; uncoloured: least likely &nbsp;·&nbsp; layer menu: top right</div>')


def case_map(session: CaseSession, truth: Truth | None = None) -> str:
    """The map as an HTML page (shown in the app with st.components.v1.html)."""
    fmap = folium.Map(location=[20, 0], zoom_start=2, tiles="OpenStreetMap")
    _search_map(session).add_to(fmap)
    for layer in session.active_layers():
        _single_layer(layer, layer_label(session, layer.name)).add_to(fmap)

    region = session.surface.region(p.INNER_REGION)
    outline = cells_outline(region)
    if outline:
        group = folium.FeatureGroup(name="most likely areas (outline)", show=True)
        _outline(outline, "#3f007d", "most likely areas").add_to(group)
        group.add_to(fmap)

    candidates = folium.FeatureGroup(name="candidate areas", show=True)
    for candidate in session.candidates:
        _outline(cells_outline(set(candidate.cells)), "#000000",
                 f"Candidate {candidate.rank}: {candidate.label}", dash="6 4").add_to(candidates)
        # class_name "empty": without it Leaflet draws its default white square behind
        # the number, which showed as a stray mark next to it.
        folium.Marker(list(candidate.point), tooltip=f"{candidate.rank}. {candidate.label}",
                      icon=folium.DivIcon(class_name="empty", icon_size=(16, 16),
                                          icon_anchor=(8, 8),
                                          html=f'<div style="font-weight:bold;font-size:15px;'
                                               f'color:#000;text-shadow:0 0 3px #fff">'
                                               f'{candidate.rank}</div>')).add_to(candidates)
    candidates.add_to(fmap)

    shapes = folium.FeatureGroup(name="your evidence (shapes)", show=True)
    for item in session.items.values():
        if item.name.startswith("evidence:") and item.active:
            evidence = item.content["evidence"]
            _outline(mapping(evidence.geometry), EVIDENCE_COLOURS[evidence.kind],
                     layer_label(session, item.name), fill=True).add_to(shapes)
    shapes.add_to(fmap)

    if session.confirmed is not None and session.confirmed.geometry is not None:
        group = folium.FeatureGroup(name="confirmed area", show=True)
        _outline(mapping(session.confirmed.geometry), "#006837", "confirmed area",
                 fill=True).add_to(group)
        group.add_to(fmap)

    latest_area = session.reviews[-1]["area"] if session.reviews else None
    if latest_area is not None:
        # An unverified hint: dashed, no fill, so it never looks like evidence.
        group = folium.FeatureGroup(name="AI reviewer: area to check (hint)", show=True)
        _outline(mapping(latest_area.geometry), "#e6550d",
                 f"AI reviewer suggests checking: {latest_area.label}", dash="6 6").add_to(group)
        group.add_to(fmap)

    if session.claim is not None:
        group = folium.FeatureGroup(name="claim", show=True)
        _outline(mapping(session.claim.geometry), "#c51b7d", f"claim: {session.claim.label}",
                 dash="2 4").add_to(group)
        group.add_to(fmap)

    if truth is not None:
        group = folium.FeatureGroup(name="true location", show=True)
        folium.Marker([truth.lat, truth.lon], tooltip="true location",
                      icon=folium.Icon(color="red", icon="star")).add_to(group)
        group.add_to(fmap)

    # Zoom to the most likely areas (and the truth, once shown).
    lats = [lat for cell in region for _, lat in cell_polygon(cell)]
    lons = [lon for cell in region for lon, _ in cell_polygon(cell)]
    if truth is not None:
        lats.append(truth.lat)
        lons.append(truth.lon)
    if lats:
        fmap.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]])
    folium.LayerControl(collapsed=True).add_to(fmap)
    # A full HTML page; the map fills the frame the app gives it.
    return fmap.get_root().render()
