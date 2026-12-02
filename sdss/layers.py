"""Evidence layers: every source becomes a value per H3 cell, between a minimum and 1.

Clue layers use MIN_VALUE; the AI layers use the much lower PLONK_MIN_VALUE and
GLOBE_MIN_VALUE (see sdss/parameters.py for why).

A layer covers all cells of the grid. Values come from sdss/parameters.py. A source that
says nothing (GLOBE gave no country, a clue without a lookup match) gives no layer at
all, so it stays neutral instead of pulling cells down.
"""

from dataclasses import dataclass, field

from lookups.clues import CountryConstraint
from lookups.places import Gazetteer
from sdss import parameters as p
from sdss.grid import CellCountries, cell_of, neighbours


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
