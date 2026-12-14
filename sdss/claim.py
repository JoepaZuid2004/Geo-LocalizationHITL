"""The claim area: a claimed location as an exact shape, plus the claimed country.

A claim is a point, a place, a region or a country (CLAUDE.md, Claim area):

- point   -> a circle of CLAIM_RADIUS_KM around it;
- place   -> a cities500 match (the journalist picks one if there are several) + circle;
- region  -> its Natural Earth admin-1 polygon (picked the same way);
- country -> its Natural Earth polygons, with overseas territories split off.

The claim never enters the search map: it is only compared with the confirmed area in
decision-tree rule C2: is the confirmed area inside claim.geometry, and how far is it
from it (distance_to_claim_km)?

Shapes are shapely geometries in WGS84, with x = lon and y = lat. A circle near the
±180° meridian is cut into two parts, so it never wraps around the whole world.
"""

import math
from dataclasses import dataclass, field

from shapely.affinity import translate
from shapely.geometry import Polygon, box
from shapely.ops import nearest_points, unary_union

from lookups.places import Place
from lookups.regions import Region
from sdss import parameters as p
from sdss.countries import CountryShapes
from sdss.grid import distance_km
from streams.globe import country_to_iso, load_country_names

# The Earth radius h3 uses for great_circle_distance (sdss.grid.distance_km), so a
# circle's edge lies at exactly radius_km by the distance function used everywhere else.
EARTH_RADIUS_KM = 6371.007180918475
CIRCLE_VERTICES = 64
WORLD = box(-180, -90, 180, 90)


@dataclass(frozen=True)
class Claim:
    """A resolved claim.

    kind:      "point", "place", "region" or "country".
    label:     readable text for the interface and the verdict, e.g. "Kyiv, UA".
    country:   the claimed country (ISO-2); None for a point at sea.
    geometry:  the claim area (shapely Polygon or MultiPolygon, lon/lat).
    source:    what the claim was resolved from, for the audit trail
               (coordinates, geonameid, adm1_code or ISO code).
    radius_km: the circle's radius for a point or place, else None.
    """

    kind: str
    label: str
    country: str | None
    geometry: object
    source: dict = field(default_factory=dict)
    radius_km: float | None = None


def destination(lat: float, lon: float, bearing_deg: float, km: float) -> tuple[float, float]:
    """The point km away from (lat, lon) in a compass direction, as (lon, lat).

    The longitude is not wrapped back into [-180, 180], so the vertices of a circle
    near the ±180° meridian stay next to each other (see wrap_antimeridian).
    """
    phi1, lam1 = math.radians(lat), math.radians(lon)
    theta, delta = math.radians(bearing_deg), km / EARTH_RADIUS_KM
    phi2 = math.asin(math.sin(phi1) * math.cos(delta)
                     + math.cos(phi1) * math.sin(delta) * math.cos(theta))
    lam2 = lam1 + math.atan2(math.sin(theta) * math.sin(delta) * math.cos(phi1),
                             math.cos(delta) - math.sin(phi1) * math.sin(phi2))
    return math.degrees(lam2), math.degrees(phi2)


def wrap_antimeridian(geometry):
    """Cut a shape that sticks out past ±180° and move the outside part to the other side."""
    if WORLD.contains(geometry):
        return geometry
    parts = [geometry.intersection(WORLD),
             translate(geometry.intersection(box(180, -90, 540, 90)), xoff=-360),
             translate(geometry.intersection(box(-540, -90, -180, 90)), xoff=360)]
    return unary_union([part for part in parts if not part.is_empty])


def circle(lat: float, lon: float, radius_km: float) -> object:
    """A circle on the Earth's surface as a polygon with CIRCLE_VERTICES corners.

    Straight edges between the corners cut the circle slightly short (at 64 corners by
    at most 0.12% of the radius: 25 m for 20 km), which is negligible here.
    """
    ring = [destination(lat, lon, 360 * i / CIRCLE_VERTICES, radius_km)
            for i in range(CIRCLE_VERTICES)]
    return wrap_antimeridian(Polygon(ring))


def distance_to_claim_km(claim: Claim, geometry) -> float:
    """Shortest distance in km between a shape and the claim area; 0 if they touch.

    shapely measures in degrees, so the nearest pair of points is found in degrees and
    then measured in km. Far from the equator that pair may not be exactly the nearest
    in km, but for the ~20 km distances rule C2 cares about the difference is small.
    The shape is also tried shifted by ±360°, so two shapes on either side of the ±180°
    meridian are measured across it, not around the world.
    """
    best = math.inf
    for shift in (0, -360, 360):
        moved = translate(geometry, xoff=shift)
        if moved.intersects(claim.geometry):
            return 0.0
        a, b = nearest_points(moved, claim.geometry)
        # distance_km uses sines and cosines, so a longitude shifted by 360° is fine.
        best = min(best, distance_km(a.y, a.x, b.y, b.x))
    return best


def claim_from_point(lat: float, lon: float, countries: CountryShapes,
                     radius_km: float = p.CLAIM_RADIUS_KM) -> Claim:
    """A claimed coordinate: a circle around it; the country it lies in."""
    match = countries.country_at(lat, lon)
    return Claim("point", f"{lat:.5f}, {lon:.5f}", match.iso if match else None,
                 circle(lat, lon, radius_km), {"lat": lat, "lon": lon}, radius_km)


def claim_from_place(place: Place, radius_km: float = p.CLAIM_RADIUS_KM) -> Claim:
    """A claimed place (one cities500 match): a circle around it; GeoNames' country."""
    return Claim("place", f"{place.name}, {place.country}", place.country,
                 circle(place.lat, place.lon, radius_km),
                 {"geonameid": place.geonameid, "name": place.name,
                  "lat": place.lat, "lon": place.lon}, radius_km)


def claim_from_region(region: Region, countries: CountryShapes) -> Claim:
    """A claimed region: its polygon; the country its representative point lies in.

    The country comes from the polygons rather than Natural Earth's iso_a2, so an
    overseas region (Guyane) gets its own code (GF) like everywhere else in the system.
    """
    inside = region.geometry.representative_point()  # always inside the polygon
    match = countries.country_at(inside.y, inside.x)
    country = match.iso if match else (region.country if region.country != "-99" else None)
    label = f"{region.name} ({region.type_en}), {country}" if region.type_en \
        else f"{region.name}, {country}"
    return Claim("region", label, country, region.geometry,
                 {"adm1_code": region.adm1_code, "iso_3166_2": region.iso_3166_2,
                  "name": region.name})


def claim_from_country(name_or_iso: str, countries: CountryShapes) -> Claim:
    """A claimed country, by ISO-2 code ("UA") or name ("Ukraine"): its polygons."""
    text = name_or_iso.strip()
    iso = text.upper() if len(text) == 2 else country_to_iso(text, load_country_names())
    geometry = countries.geometry_of(iso) if iso else None
    if geometry is None:
        raise ValueError(f"unknown country: {name_or_iso!r}")
    return Claim("country", iso, iso, geometry, {"iso": iso})
