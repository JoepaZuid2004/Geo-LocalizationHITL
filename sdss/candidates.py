"""Candidate areas: the few places on the search map the journalist checks first.

A candidate is built around a peak of the fused map (CLAUDE.md, Candidate areas):

1. Take the most likely land cell of the 50% region. Sea is skipped: the wide PLONK
   kernel also gives open water a high value, but there is nothing to check there. Only
   if the region holds no land at all are its sea cells used.
2. The candidate is that cell plus the region's land cells within CANDIDATE_RING steps.
3. The next candidate starts at the most likely region cell that neither lies in nor
   touches an earlier candidate, so two candidates are never side by side (they would
   be the same place under two names).

Groups of touching cells were not used: on most validation images one group covered a
whole country or more, which is not something one can check.

Each candidate is named after the largest cities500 place in its peak cell (else in the
whole area), which is also the point the
journalist can copy to start looking in Street View; the area itself can be saved as KML
for Google Earth. Nothing here is sent anywhere: copying and saving are the journalist's
own steps.
"""

from collections import Counter
from dataclasses import dataclass
from xml.sax.saxutils import escape

from lookups.places import Place
from sdss import parameters as p
from sdss.fusion import Surface, values_at
from sdss.grid import CellCountries, cell_centre, cell_of, cells_outline, disk
from sdss.layers import Layer

# PLONK "points at" a candidate if at least this share of its samples lies in it: the same
# limit from which the reviewer's summary says "some samples" (reviewer/summary.py). The
# PLONK layer's value is no use for this: the wide kernel keeps it high for ~900 km around.
PLONK_POINTS_SHARE = 0.05


@dataclass(frozen=True)
class Candidate:
    """One candidate area.

    rank:        1 = the most likely.
    peak:        the most likely cell, where the candidate starts.
    cells:       all its cells (sorted).
    mass:        its share of the fused total (internal: the interface shows no numbers).
    place:       the largest cities500 place in the peak cell, else in the whole area,
                 else None (e.g. only sea or desert).
    countries:   the countries its cells overlap (ISO-2, sorted).
    point:       (lat, lon) to copy: the place, or the peak cell's centre without one.
    layer_values: each layer's value in the peak cell (1 = that layer's best cell).
    """

    rank: int
    peak: str
    cells: list[str]
    mass: float
    place: Place | None
    countries: list[str]
    point: tuple[float, float]
    layer_values: dict[str, float]

    @property
    def label(self) -> str:
        """A short name with ISO codes, e.g. "Arusha, TZ" or "area in KE, TZ" (for logs)."""
        return self.label_with({})

    def label_with(self, names: dict[str, str]) -> str:
        """The label with country names where `names` (ISO-2 -> name) has them."""
        if self.place is not None:
            return f"{self.place.name}, {names.get(self.place.country, self.place.country)}"
        if self.countries:
            return f"area in {', '.join(names.get(c, c) for c in self.countries)}"
        return "area at sea"


def largest_place_per_cell(places: list[Place]) -> dict[str, Place]:
    """For every cell with a place in it: its place with the most inhabitants.

    places: all cities500 places sorted by GeoNames id (Gazetteer.places()). Built once
    per session (~200,000 places, under a second). Ties go to the lowest GeoNames id, so
    the name never depends on the order of the file.
    """
    best: dict[str, Place] = {}
    for place in places:
        cell = cell_of(place.lat, place.lon)
        current = best.get(cell)
        if current is None or place.population > current.population:
            best[cell] = place  # places come sorted by id, so a tie keeps the lower id
    return best


def find_candidates(surface: Surface, places: dict[str, Place],
                    cell_countries: CellCountries, layers: list[Layer] | None = None,
                    n: int | None = p.N_CANDIDATES, ring: int = p.CANDIDATE_RING,
                    region_mass: float = p.INNER_REGION) -> list[Candidate]:
    """The candidate areas of a search map, most likely first; n=None gives all of them."""
    region = surface.region(region_mass)
    # A cell with a town counts as land too: small islands are missing from the country map.
    land = {cell for cell in region if cell_countries.countries_of(cell) or cell in places}
    region = land or region
    # Ties in probability go to the lowest cell id, so the order is always the same.
    order = sorted(region, key=lambda cell: (-surface.probabilities[cell], cell))
    blocked: set[str] = set()  # cells in an earlier candidate or touching one
    candidates: list[Candidate] = []
    for peak in order:
        if n is not None and len(candidates) == n:
            break
        if peak in blocked:
            continue
        cells = sorted(cell for cell in disk(peak, ring)
                       if cell in region and cell not in blocked)
        blocked.update(near for cell in cells for near in disk(cell, 1))
        candidates.append(_make_candidate(len(candidates) + 1, peak, cells, surface,
                                          places, cell_countries, layers or []))
    return candidates


def _make_candidate(rank: int, peak: str, cells: list[str], surface: Surface,
                    places: dict[str, Place], cell_countries: CellCountries,
                    layers: list[Layer]) -> Candidate:
    # The peak cell's own largest place: the area's largest can lie ~165 km away, even in
    # another country (a Strasbourg peak was named "Frankfurt am Main"). The rest of the
    # area only names a candidate whose peak cell has no place.
    place = places.get(peak)
    if place is None:
        in_area = [places[cell] for cell in cells if cell in places]
        place = max(in_area, key=lambda pl: (pl.population, -pl.geonameid)) if in_area else None
    if place is not None:
        point = (place.lat, place.lon)
    else:
        lon, lat = cell_centre(peak)
        point = (lat, lon)
    countries = sorted({iso for cell in cells for iso in cell_countries.countries_of(cell)})
    return Candidate(rank=rank, peak=peak, cells=cells,
                     mass=sum(surface.probabilities[cell] for cell in cells),
                     place=place, countries=countries, point=point,
                     layer_values=values_at(layers, peak))


def streams_pointing_at(candidate: Candidate, plonk_cells: Counter) -> list[str]:
    """Which AI streams point at a candidate: "plonk", "globe", both or neither.

    PLONK: enough of its own samples lie in the area. GLOBE: the peak cell lies in its
    predicted country. A dismissed stream has no layer value, so it never points.
    plonk_cells: cell -> number of PLONK samples in it.
    """
    values = candidate.layer_values
    streams = []
    if "plonk" in values:
        inside = sum(plonk_cells[cell] for cell in candidate.cells)
        if inside >= PLONK_POINTS_SHARE * sum(plonk_cells.values()):
            streams.append("plonk")
    if values.get("globe", 0.0) >= p.GLOBE_COUNTRY_VALUE:
        streams.append("globe")
    return streams


def candidate_kml(candidate: Candidate) -> str:
    """The candidate's outline as a KML document (opens in Google Earth, My Maps, QGIS).

    Written by hand: KML is a small XML format, and a library would be a new dependency
    for twenty lines. KML coordinates are "lon,lat", like GeoJSON.
    """
    outline = cells_outline(set(candidate.cells))
    polygons = ([outline["coordinates"]] if outline["type"] == "Polygon"
                else outline["coordinates"])

    def ring_kml(ring: list) -> str:
        return " ".join(f"{lon:.5f},{lat:.5f}" for lon, lat in ring)

    placemarks = []
    for rings in polygons:
        # The first ring is the outer edge; any further rings are holes.
        inner = "".join(f"<innerBoundaryIs><LinearRing><coordinates>{ring_kml(r)}"
                        f"</coordinates></LinearRing></innerBoundaryIs>" for r in rings[1:])
        placemarks.append(
            f"<Placemark><name>{escape(f'Candidate {candidate.rank}: {candidate.label}')}</name>"
            f"<Polygon><outerBoundaryIs><LinearRing><coordinates>{ring_kml(rings[0])}"
            f"</coordinates></LinearRing></outerBoundaryIs>{inner}</Polygon></Placemark>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
            + "".join(placemarks) + "</Document></kml>\n")
