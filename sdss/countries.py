"""Point -> country, with the Natural Earth country polygons.

Used wherever the system needs the country of a single point: the truth country of a
benchmark image, the country of a predicted point (RQ3) and the claimed country.
The cell table (sdss/grid.py) cannot do this: a border cell belongs to several countries.

At 1:50m the coastlines are simplified, so a photo taken on a coastal road can fall just
outside every polygon, in the sea. country_at() then takes the nearest country within
NEAREST_MAX_KM and says so in its result, so callers can count and report these cases.

Overseas territories. Natural Earth's "countries" merge some territories into the
country that governs them: French Guiana, Réunion and Guadeloupe are part of France (FR),
Christmas Island of Australia, Svalbard of Norway. They have their own ISO code, calling
code and continent, so the system must keep them apart (a +594 phone number points to
French Guiana, not France). split_overseas() therefore gives a polygon the country
code most of its GeoNames places carry, when that code has no polygon of its own.
This needs no hand-made list, and data/prepare_cell_countries.py uses the same
function, so the cell table and point lookups always agree.
"""

import hashlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import shapefile  # the pyshp package
from shapely import STRtree
from shapely.geometry import MultiPolygon, Point, shape
from shapely.ops import nearest_points, unary_union

from lookups.places import read_place_points
from sdss.grid import distance_km

REPO = Path(__file__).resolve().parent.parent
NATURAL_EARTH_FILE = REPO / "data" / "naturalearth" / "ne_50m_admin_0_countries.zip"
ISO_FIELD = "ISO_A2_EH"  # not ISO_A2: that is -99 for e.g. France and Norway
# Areas without their own ISO code, assigned to the country ISO 3166 includes them in
# (as in data/prepare_cell_countries.py). Siachen Glacier is left out: it is disputed
# between two countries, and a point there falls back to the nearest polygon instead.
NO_ISO_TO_COUNTRY = {"N. Cyprus": "CY", "Somaliland": "SO"}
# How far outside every polygon a point may lie and still get the nearest country.
# The 1:50m coastline can be a few km off; further out it is more likely a missing island.
NEAREST_MAX_KM = 10.0


@dataclass(frozen=True)
class CountryMatch:
    """The country of a point.

    iso:         ISO-2 code.
    distance_km: 0 if the point lies inside the polygon, else the distance to it.
    """

    iso: str
    distance_km: float


def locate_in(tree: STRtree, geometries: list, lat: float, lon: float,
              max_km: float = NEAREST_MAX_KM) -> tuple[int, float] | None:
    """Index of the geometry a point lies in, else of the nearest within max_km, with
    the distance in km (0 if inside); None if nothing is that close.

    tree must be STRtree(geometries). An STRtree (shapely) groups the geometries by their
    bounding boxes, so a lookup only tests the few whose box contains the point.
    """
    point = Point(lon, lat)  # shapely uses (x, y) = (lon, lat)
    inside = tree.query(point, predicate="intersects")
    if len(inside):
        # A point exactly on a border touches two geometries: take the first one.
        return int(min(inside)), 0.0
    # nearest() measures in degrees, which is not exactly nearest in km far from the
    # equator; for the few km this fallback is meant for, that difference is negligible.
    index = int(tree.nearest(point))
    _, closest = nearest_points(point, geometries[index])
    km = distance_km(lat, lon, closest.y, closest.x)
    return (index, km) if km <= max_km else None


class CountryShapes:
    """Country polygons with a spatial index, so a lookup does not test every country."""

    def __init__(self, countries: list[tuple[str, object]], sha256: str = "") -> None:
        """countries: (ISO-2, shapely geometry) pairs; sha256: hash of the source file."""
        # Sorted, so that a point on a shared border always gets the same country.
        self.countries = sorted(countries, key=lambda item: item[0])
        self.geometries = [geometry for _, geometry in self.countries]
        self.tree = STRtree(self.geometries)
        self.sha256 = sha256

    def geometry_of(self, iso: str):
        """All polygons of one country as one geometry, or None if the code is unknown."""
        parts = [geometry for code, geometry in self.countries if code == iso]
        return unary_union(parts) if parts else None

    def country_at(self, lat: float, lon: float,
                   max_km: float = NEAREST_MAX_KM) -> CountryMatch | None:
        """The country a point lies in, else the nearest within max_km, else None."""
        found = locate_in(self.tree, self.geometries, lat, lon, max_km)
        if found is None:
            return None
        index, km = found
        return CountryMatch(self.countries[index][0], km)


@dataclass(frozen=True)
class Part:
    """One polygon of a Natural Earth country, after splitting off overseas territories.

    isos:     the codes this polygon belongs to (usually one; Siachen has two).
    parent:   the codes of the Natural Earth country it came from.
    geometry: a shapely Polygon.
    label:    Natural Earth NAME, for messages.
    """

    isos: tuple[str, ...]
    parent: tuple[str, ...]
    geometry: object
    label: str


def split_overseas(features: list[tuple[list[str], object, str]],
                   places: list[tuple[float, float, str]]) -> list[Part]:
    """Split countries into polygons and give overseas territories their own code.

    features: (ISO codes, shapely geometry, name) per Natural Earth country.
    places:   (lat, lon, country code) of the GeoNames places.

    Every place is assigned to the polygon it lies in, or else to the nearest polygon
    within NEAREST_MAX_KM: a coastal town just outside a simplified island still counts
    for that island, while a town on a neighbouring coast lies inside its own country
    and never counts for a nearby island.

    A polygon gets the code most of its places carry only if that code has no polygon
    of its own in Natural Earth (GF, CX, SJ: merged territories). Codes that do have one
    (KG, DE, UA) never take over a polygon: where GeoNames and Natural Earth disagree at
    a land border (enclaves, disputed areas), Natural Earth stays the reference. A
    polygon without places keeps its country's codes.
    """
    own_polygon = {iso for isos, _, _ in features for iso in isos}
    pieces = []  # (parent codes, polygon, name)
    for isos, geometry, label in features:
        polygons = list(geometry.geoms) if isinstance(geometry, MultiPolygon) else [geometry]
        pieces.extend((tuple(isos), polygon, label) for polygon in polygons)

    geometries = [polygon for _, polygon, _ in pieces]
    tree = STRtree(geometries)
    counts = [Counter() for _ in pieces]
    for lat, lon, code in places:
        found = locate_in(tree, geometries, lat, lon)
        if found is not None:
            counts[found[0]][code] += 1

    parts = []
    for i, (isos, polygon, label) in enumerate(pieces):
        new = isos
        if counts[i]:
            # Most places first; a tie goes to the alphabetically first code.
            code = min(counts[i], key=lambda c: (-counts[i][c], c))
            if code not in own_polygon:
                new = (code,)
        parts.append(Part(new, isos, polygon, label))
    return parts


def read_natural_earth(path: Path = NATURAL_EARTH_FILE,
                       no_iso: dict[str, list[str]] | None = None
                       ) -> tuple[list[tuple[list[str], object, str]], list[str]]:
    """The Natural Earth countries as (ISO codes, shapely geometry, NAME), plus the
    names of areas skipped because they have no ISO code.

    no_iso: NAME -> codes for areas without an ISO code; None = NO_ISO_TO_COUNTRY.
    """
    if no_iso is None:
        no_iso = {name: [iso] for name, iso in NO_ISO_TO_COUNTRY.items()}
    features, skipped = [], []
    with shapefile.Reader(str(path)) as reader:
        for item in reader.iterShapeRecords():
            fields = item.record.as_dict()
            iso, name = fields[ISO_FIELD], fields["NAME"]
            if iso != "-99":
                isos = [iso]
            elif name in no_iso:
                isos = no_iso[name]
            else:
                skipped.append(name)
                continue
            features.append((isos, shape(item.shape.__geo_interface__), name))
    return features, skipped


def load_country_shapes(path: Path = NATURAL_EARTH_FILE,
                        places: list[tuple[float, float, str]] | None = None) -> CountryShapes:
    """Natural Earth countries, with overseas territories split off, ready for country_at().

    places: GeoNames places for split_overseas(); None = read cities500.
    """
    features, _ = read_natural_earth(path)
    parts = split_overseas(features, places if places is not None else read_place_points())
    countries = [(part.isos[0], part.geometry) for part in parts]
    return CountryShapes(countries, hashlib.sha256(path.read_bytes()).hexdigest())
