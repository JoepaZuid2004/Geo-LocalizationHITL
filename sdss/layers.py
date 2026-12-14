"""Evidence layers: every source becomes a value per H3 cell, between a minimum and 1.

Clue layers use MIN_VALUE; the AI layers use the much lower PLONK_MIN_VALUE and
GLOBE_MIN_VALUE (see sdss/parameters.py for why); external evidence uses
EVIDENCE_VALUE by strength (lowest = MIN_VALUE).

A layer covers all cells of the grid. Values come from sdss/parameters.py. A source that
says nothing (GLOBE gave no country, a clue without a lookup match) gives no layer at
all, so it stays neutral instead of pulling cells down.
"""

from dataclasses import dataclass, field

import h3
from shapely.geometry import MultiPolygon, Polygon

from clues.evidence import ExternalEvidence
from lookups.clues import CountryConstraint
from lookups.places import Gazetteer
from sdss import parameters as p
from sdss.grid import RESOLUTION, CellCountries, cell_of, cell_polygon, neighbours
from sdss.shapes import wrap_antimeridian


@dataclass(frozen=True)
class Layer:
    """One source of evidence on the grid.

    name:    e.g. "plonk", "globe", "clue:3"; used in the audit trail and on the map.
    values:  cell -> value between MIN_VALUE and 1.
    details: what the layer was built from, for the audit trail.
    """

    name: str
    values: dict[str, float]
    details: dict = field(default_factory=dict)


def plonk_layer(lats: list[float], lons: list[float], cells: list[str],
                minimum: float | None = None) -> Layer:
    """Density of PLONK's sampled locations per cell, smoothed over neighbouring cells.

    minimum: lowest value; None = PLONK_MIN_VALUE. Other values are for tuning runs.
    """
    minimum = p.PLONK_MIN_VALUE if minimum is None else minimum
    if not lats or len(lats) != len(lons):
        raise ValueError("need the same, non-zero number of latitudes and longitudes")
    weights = dict.fromkeys(cells, 0.0)
    for lat, lon in zip(lats, lons):
        cell = cell_of(lat, lon)
        weights[cell] += 1.0
        for neighbour in neighbours(cell):
            weights[neighbour] += p.PLONK_NEIGHBOUR_WEIGHT
    top = max(weights.values())
    values = {cell: max(weight / top, minimum) for cell, weight in weights.items()}
    # max() returns the first of equal cells; cells are sorted, so this is deterministic.
    peak = max(weights, key=weights.get)
    return Layer("plonk", values, {"n_samples": len(lats), "peak_cell": peak, "minimum": minimum})


def globe_layer(country: str | None, city: str | None, cells: list[str],
                cell_countries: CellCountries, country_neighbours: dict[str, frozenset[str]],
                gazetteer: Gazetteer, minimum: float | None = None) -> Layer | None:
    """GLOBE's prediction: its city's cell, its country, the bordering countries, the rest.

    minimum: value for the rest of the world; None = GLOBE_MIN_VALUE.
    """
    minimum = p.GLOBE_MIN_VALUE if minimum is None else minimum
    if country is None:
        return None  # GLOBE's answer could not be parsed: no evidence, not evidence against
    bordering = country_neighbours.get(country, frozenset())
    place = gazetteer.find(city, country) if city else None
    city_cell = cell_of(place.lat, place.lon) if place else None

    values = {}
    for cell in cells:
        isos = cell_countries.countries_of(cell)
        if cell == city_cell:
            values[cell] = 1.0
        elif country in isos:
            values[cell] = p.GLOBE_COUNTRY_VALUE
        elif isos & bordering:
            values[cell] = p.GLOBE_NEIGHBOUR_VALUE
        else:
            values[cell] = minimum

    city_match = None
    if place:
        city_match = {"geonameid": place.geonameid, "name": place.name,
                      "lat": place.lat, "lon": place.lon, "cell": city_cell}
    details = {"country": country, "city": city, "city_match": city_match,
               "neighbours": sorted(bordering), "minimum": minimum}
    return Layer("globe", values, details)


def clue_layer(name: str, constraint: CountryConstraint | None, cells: list[str],
               cell_countries: CellCountries) -> Layer | None:
    """A confirmed clue's countries: compatible = 1, weak = WEAK_VALUE, rest = MIN_VALUE."""
    if constraint is None:
        return None  # no lookup match: neutral, never scored 0
    values = {}
    for cell in cells:
        # A border cell counts as compatible if any of its countries fits.
        isos = cell_countries.countries_of(cell)
        if isos & constraint.compatible:
            values[cell] = 1.0
        elif isos & constraint.weak:
            values[cell] = p.WEAK_VALUE
        else:
            values[cell] = p.MIN_VALUE
    details = {"clue_type": constraint.clue_type, "value": constraint.value,
               "compatible": sorted(constraint.compatible), "weak": sorted(constraint.weak),
               "identifying": constraint.identifying, "source": constraint.source}
    return Layer(name, values, details)


def cell_coverage(geometry) -> dict[str, float]:
    """The cells a shape touches, with the fraction of each cell it covers (0..1).

    Fractions are computed in degrees. That is not true area, but it is a ratio within one
    ~110 km cell, where the stretching of degrees is nearly the same everywhere, so the
    ratio is accurate enough (and no map projection library is needed).
    """
    polygons = list(geometry.geoms) if isinstance(geometry, MultiPolygon) else [geometry]
    touched = set()
    for polygon in polygons:
        shape = h3.geo_to_h3shape(polygon.__geo_interface__)
        touched.update(h3.h3shape_to_cells_experimental(shape, RESOLUTION, contain="overlap"))
        # A shape much smaller than a cell can be missed by h3; its own cell always counts.
        inside = polygon.representative_point()
        touched.add(cell_of(inside.y, inside.x))
    coverage = {}
    for cell in touched:
        # cell_polygon() shifts cells on the ±180° meridian for drawing; cut them back.
        outline = wrap_antimeridian(Polygon(cell_polygon(cell)))
        if outline.area == 0:  # a polar cell collapses in lon/lat: treat it as covered
            coverage[cell] = 1.0
        else:
            coverage[cell] = min(1.0, outline.intersection(geometry).area / outline.area)
    return coverage


def external_layer(evidence: ExternalEvidence, cells: list[str]) -> Layer:
    """External evidence on the grid, with an asymmetric rule that never pushes the true
    location down because a shape is small compared with a cell:

    - location match / supporting region: every cell the shape touches = 1, all other
      cells = EVIDENCE_VALUE[strength]. A Street View point covers almost none of its
      cell, yet that cell is exactly where the evidence points.
    - area ruled out: a cell gets EVIDENCE_VALUE[strength] ** f, with f the fraction of
      the cell the shape covers: a fully covered cell gets the full value, a cell one town
      covers 3% of stays almost 1, since ruling out a town says little about the rest
      of its cell. The power fits log-linear pooling: it is the same as giving this
      layer weight f in that cell.
    """
    if evidence.status != "active":
        raise ValueError(f"evidence {evidence.id} is {evidence.status}; it gives no layer")
    value = p.EVIDENCE_VALUE[evidence.strength]
    coverage = cell_coverage(evidence.geometry)
    if evidence.kind == "area_ruled_out":
        values = {cell: value ** coverage.get(cell, 0.0) for cell in cells}
    else:
        values = {cell: 1.0 if cell in coverage else value for cell in cells}
    details = {"evidence_id": evidence.id, "version": evidence.version, "kind": evidence.kind,
               "strength": evidence.strength, "source": evidence.source,
               "from_reviewer": evidence.from_reviewer, "cells_touched": len(coverage)}
    return Layer(f"evidence:{evidence.id}", values, details)
