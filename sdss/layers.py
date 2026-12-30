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
import numpy as np  # comes with shapely
from shapely.geometry import MultiPolygon, Polygon

from clues.evidence import ExternalEvidence
from lookups.clues import CountryConstraint
from lookups.places import Gazetteer, Place
from sdss import parameters as p
from sdss.countries import CountryShapes
from sdss.grid import (RESOLUTION, CellCountries, cell_centres, cell_of, cell_polygon,
                       distances_km)
from sdss.shapes import distances_to_shape_km, wrap_antimeridian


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


def is_land(cell: str, cell_countries: CellCountries, places: dict[str, Place]) -> bool:
    """Whether a cell overlaps a country or holds a town (small islands are missing from
    the country map). places: cell -> its largest place."""
    return bool(cell_countries.countries_of(cell)) or cell in places


def land_layer(cells: list[str], cell_countries: CellCountries,
               places: dict[str, Place]) -> Layer:
    """Photos are taken on land: land = 1, sea = SEA_VALUE.

    Fixed background knowledge, the same for every image, so not evidence: it goes into
    every search map, but is not shown as a source and cannot be dismissed.
    """
    return Layer("land", {cell: 1.0 if is_land(cell, cell_countries, places) else p.SEA_VALUE
                          for cell in cells})


def top_cell(layer: Layer, land: Layer) -> str:
    """The highest-valued cell of one layer on land; the lowest id among equal cells."""
    return max(sorted(layer.values), key=lambda cell: layer.values[cell] * land.values[cell])


def plonk_layer(lats: list[float], lons: list[float], cells: list[str],
                minimum: float | None = None, bandwidth_km: float | None = None) -> Layer:
    """Kernel density of PLONK's sampled locations at every cell centre.

    Every sample spreads a Gaussian bump over its surroundings: a cell d km away gets
    exp(-(d / bandwidth)² / 2) from it. The bumps are added up and divided by the highest
    total (best cell = 1). Unlike counting samples per cell, a cell right next to a
    cluster gets a high value too, and the result does not depend on where cell
    borders happen to fall.

    minimum, bandwidth_km: None = PLONK_MIN_VALUE, PLONK_BANDWIDTH_KM; other values
    are for tuning runs.
    """
    minimum = p.PLONK_MIN_VALUE if minimum is None else minimum
    bandwidth = p.PLONK_BANDWIDTH_KM if bandwidth_km is None else bandwidth_km
    if not lats or len(lats) != len(lons):
        raise ValueError("need the same, non-zero number of latitudes and longitudes")
    cell_lats, cell_lons = cell_centres(cells)
    sample_lats, sample_lons = np.asarray(lats, float), np.asarray(lons, float)
    density = np.zeros(len(cells))
    # A cells x samples table for all 1,000 samples would take ~330 MB, so 100 samples
    # at a time. The order is fixed, so the sums are the same on every run.
    for start in range(0, len(sample_lats), 100):
        part = slice(start, start + 100)
        km = distances_km(cell_lats[:, None], cell_lons[:, None],
                          sample_lats[None, part], sample_lons[None, part])
        density += np.exp(-0.5 * (km / bandwidth) ** 2).sum(axis=1)
    relative = density / density.max()
    values = {cell: max(float(v), minimum) for cell, v in zip(cells, relative)}
    # argmax returns the first of equal cells; cells are sorted, so this is deterministic.
    peak = cells[int(np.argmax(density))]
    return Layer("plonk", values, {"n_samples": len(lats), "peak_cell": peak,
                                   "minimum": minimum, "bandwidth_km": bandwidth})


def globe_layer(country: str | None, city: str | None, cells: list[str],
                cell_countries: CellCountries, country_shapes: CountryShapes,
                gazetteer: Gazetteer, minimum: float | None = None,
                decay_km: float | None = None) -> Layer | None:
    """GLOBE's prediction: its city's cell = 1, its country = GLOBE_COUNTRY_VALUE, and
    outside the country a value that falls with distance to it (Tobler's first law):

        GLOBE_COUNTRY_VALUE * exp(-d / decay_km), at least `minimum`

    with d the distance in km from the cell centre to the predicted country. A close
    country across a narrow sea scores higher than the far side of a large neighbour.

    minimum, decay_km: None = GLOBE_MIN_VALUE, GLOBE_DECAY_KM; other values are for
    tuning runs.
    """
    minimum = p.GLOBE_MIN_VALUE if minimum is None else minimum
    decay = p.GLOBE_DECAY_KM if decay_km is None else decay_km
    if country is None:
        return None  # GLOBE's answer could not be parsed: no evidence, not evidence against
    place = gazetteer.find(city, country) if city else None
    city_cell = cell_of(place.lat, place.lon) if place else None

    geometry = country_shapes.geometry_of(country)
    if geometry is not None:
        km = distances_to_shape_km(*cell_centres(cells), geometry)
        decayed = np.maximum(p.GLOBE_COUNTRY_VALUE * np.exp(-km / decay), minimum)
    else:
        # A country without a polygon (missing at 1:50m): only its own cells, no decay.
        decayed = np.full(len(cells), minimum)

    values = {}
    for cell, outside_value in zip(cells, decayed):
        if cell == city_cell:
            values[cell] = 1.0
        elif country in cell_countries.countries_of(cell):
            # Also border cells whose centre lies just across the border.
            values[cell] = p.GLOBE_COUNTRY_VALUE
        else:
            values[cell] = float(outside_value)

    city_match = None
    if place:
        city_match = {"geonameid": place.geonameid, "name": place.name,
                      "lat": place.lat, "lon": place.lon, "cell": city_cell}
    details = {"country": country, "city": city, "city_match": city_match,
               "country_polygon": geometry is not None, "minimum": minimum,
               "decay_km": decay}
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
