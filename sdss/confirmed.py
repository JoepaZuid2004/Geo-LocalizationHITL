"""The confirmed area: where all confirmed evidence overlaps, as exact geometry.

This is what the decision tree decides on (CLAUDE.md, Decision tree): C1 asks whether it
is empty, C2 compares it with the claim, C3 with the target precision. The search map
(cells, values, weights) never enters here, so outcomes do not depend on tuned values.

Definition (CLAUDE.md):
- inside the countries compatible with every clue (weak countries count as compatible);
- inside every strong location match;
- outside every strong area ruled out.
Place-name clues, weak and moderate evidence and supporting regions only shape the
search map: the confirmed area is a hard cut-off, so evidence the journalist is unsure
about must not make it smaller.

Each piece of confirmed evidence becomes a Restriction: keep what lies inside its shape,
or keep what lies outside it. The confirmed area is the world with every restriction
applied. A shape with zero area (two circles touching in one point) counts as empty.
"""

import itertools
from dataclasses import dataclass

import numpy as np  # comes with shapely
import shapely
from shapely.geometry import MultiPolygon
from shapely.ops import unary_union

from clues.evidence import ExternalEvidence
from lookups.clues import CountryConstraint
from sdss.countries import CountryShapes
from sdss.grid import distance_km
from sdss.shapes import EARTH_RADIUS_KM, WORLD


@dataclass(frozen=True)
class Restriction:
    """One piece of confirmed evidence as a shape.

    name: the layer name it belongs to ("clue:3", "evidence:2"), for the audit trail.
    keep: "inside" (clue countries, location match) or "outside" (area ruled out).
    """

    name: str
    keep: str
    geometry: object


@dataclass(frozen=True)
class ConfirmedArea:
    """The result.

    geometry: the confirmed area; None when nothing is confirmed yet (C4: Insufficient).
    used:     names of the restrictions it was built from.
    """

    geometry: object | None
    used: tuple[str, ...]

    @property
    def is_empty(self) -> bool:
        """True if the confirmed evidence cannot all be true (rule C1)."""
        return self.geometry is not None and self.geometry.area == 0


def clue_restriction(name: str, constraint: CountryConstraint | None,
                     countries: CountryShapes) -> Restriction | None:
    """A confirmed clue: keep its compatible and weak countries. None if it cannot restrict
    (no lookup match, a place name, or no polygon for any of its countries)."""
    if constraint is None or constraint.clue_type == "place_name":
        return None
    shapes = [countries.geometry_of(iso) for iso in sorted(constraint.compatible | constraint.weak)]
    shapes = [shape for shape in shapes if shape is not None]
    if not shapes:
        # Countries without a polygon (a microstate missing at 1:50m) must not make the
        # area empty: that would be a false conflict.
        return None
    return Restriction(name, "inside", unary_union(shapes))


def evidence_restriction(name: str, evidence: ExternalEvidence) -> Restriction | None:
    """A strong location match (keep inside) or strong area ruled out (keep outside);
    None for anything else, which only shapes the search map."""
    if evidence.status != "active" or evidence.strength != "strong":
        return None
    if evidence.kind == "location_match":
        return Restriction(name, "inside", evidence.geometry)
    if evidence.kind == "area_ruled_out":
        return Restriction(name, "outside", evidence.geometry)
    return None  # supporting region: "probably here" is not a hard limit


def confirmed_area(restrictions: list[Restriction]) -> ConfirmedArea:
    """Apply every restriction to the whole world."""
    if not restrictions:
        return ConfirmedArea(None, ())
    area = WORLD
    for restriction in restrictions:
        if restriction.keep == "inside":
            area = area.intersection(restriction.geometry)
        else:
            area = area.difference(restriction.geometry)
    return ConfirmedArea(area, tuple(r.name for r in restrictions))


def conflicts(restrictions: list[Restriction]) -> list[tuple[str, str]]:
    """Pairs of restrictions that cannot both be true: two "inside" shapes that do not
    overlap, or an "inside" shape that lies wholly within an "outside" one.

    Shown to the journalist when C1 applies; the RQ4 simulation uses it to find the clues
    that exclude a location match. Three-way conflicts (each pair fine, all three not)
    are not listed; they are rare and the confirmed area still shows them as empty.
    """
    pairs = []
    for a, b in itertools.combinations(restrictions, 2):
        if a.keep == "outside" and b.keep == "outside":
            continue
        if a.keep == "inside" and b.keep == "inside":
            clash = a.geometry.intersection(b.geometry).area == 0
        else:
            inside, outside = (a, b) if a.keep == "inside" else (b, a)
            clash = inside.geometry.difference(outside.geometry).area == 0
        if clash:
            pairs.append((a.name, b.name))
    return pairs


def largest_distance_km(geometry) -> float:
    """The greatest great-circle distance between two points of a shape (rule C3).

    The farthest pair always lies on the convex hull, so only hull corners are compared.
    A shape cut at ±180° has a hull per part; distance_km measures across the meridian.
    """
    polygons = list(geometry.geoms) if isinstance(geometry, MultiPolygon) else [geometry]
    corners = []
    for polygon in polygons:
        hull = polygon.convex_hull
        coords = hull.exterior.coords if hull.geom_type == "Polygon" else hull.coords
        corners.extend(coords)
    return max((distance_km(lat1, lon1, lat2, lon2)
                for (lon1, lat1), (lon2, lat2) in itertools.combinations(corners, 2)),
               default=0.0)


def countries_in(geometry, countries: CountryShapes) -> set[str]:
    """The countries the shape overlaps with some area (touching a border is not enough)."""
    found = set()
    for index in countries.tree.query(geometry, predicate="intersects"):
        iso, polygon = countries.countries[int(index)]
        if polygon.intersection(geometry).area > 0:
            found.add(iso)
    return found


def area_km2(geometry) -> float:
    """Area in km², via the sinusoidal projection (equal-area: x = R·lon·cos(lat), y = R·lat).

    Long straight edges in lon/lat curve in that projection, so the shape first gets
    extra corners every 0.1° (shapely.segmentize).
    """
    def sinusoidal(coords: np.ndarray) -> np.ndarray:
        # shapely.transform hands over all corners at once, as rows of (lon, lat).
        lon, lat = np.radians(coords[:, 0]), np.radians(coords[:, 1])
        return np.column_stack([EARTH_RADIUS_KM * lon * np.cos(lat), EARTH_RADIUS_KM * lat])

    dense = shapely.segmentize(geometry, max_segment_length=0.1)
    return shapely.transform(dense, sinusoidal).area
