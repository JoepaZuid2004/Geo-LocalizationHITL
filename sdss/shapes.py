"""Exact shapes on the Earth's surface: circles, the ±180° meridian, distances.

Used by the claim area (sdss/claim.py), external evidence (clues/evidence.py) and later
the confirmed area. Shapes are shapely geometries in WGS84, with x = lon and y = lat.
A shape that would cross the ±180° meridian is cut into parts on either side, so every
coordinate stays within [-180, 180] and nothing wraps around the whole world.
"""

import math

from shapely.affinity import translate
from shapely.geometry import Polygon, box
from shapely.ops import nearest_points, unary_union

from sdss.grid import distance_km

# The Earth radius h3 uses for great_circle_distance (sdss.grid.distance_km), so a
# circle's edge lies at exactly radius_km by the distance function used everywhere else.
EARTH_RADIUS_KM = 6371.007180918475
CIRCLE_VERTICES = 64
WORLD = box(-180, -90, 180, 90)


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


def circle(lat: float, lon: float, radius_km: float):
    """A circle on the Earth's surface as a polygon with CIRCLE_VERTICES corners.

    Straight edges between the corners cut the circle slightly short (at 64 corners by
    at most 0.12% of the radius: 25 m for 20 km), which is negligible here.
    """
    if radius_km <= 0:
        raise ValueError("radius_km must be positive")
    ring = [destination(lat, lon, 360 * i / CIRCLE_VERTICES, radius_km)
            for i in range(CIRCLE_VERTICES)]
    return wrap_antimeridian(Polygon(ring))


def distance_between_km(a, b) -> float:
    """Shortest distance in km between two shapes; 0 if they touch.

    shapely measures in degrees, so the nearest pair of points is found in degrees and
    then measured in km. Far from the equator that pair may not be exactly the nearest
    in km, but for the ~20 km distances the decision tree cares about the difference is
    small. Shape a is also tried shifted by ±360°, so two shapes on either side of the
    ±180° meridian are measured across it, not around the world.
    """
    best = math.inf
    for shift in (0, -360, 360):
        moved = translate(a, xoff=shift)
        if moved.intersects(b):
            return 0.0
        p, q = nearest_points(moved, b)
        # distance_km uses sines and cosines, so a longitude shifted by 360° is fine.
        best = min(best, distance_km(p.y, p.x, q.y, q.x))
    return best
