"""Exact shapes on the Earth's surface: circles, the ±180° meridian, distances.

Used by the claim area (sdss/claim.py), external evidence (clues/evidence.py) and later
the confirmed area. Shapes are shapely geometries in WGS84, with x = lon and y = lat.
A shape that would cross the ±180° meridian is cut into parts on either side, so every
coordinate stays within [-180, 180] and nothing wraps around the whole world.
"""

import math

import numpy as np  # comes with shapely
import shapely
from shapely.affinity import translate
from shapely.geometry import Polygon, box
from shapely.ops import nearest_points, unary_union

from sdss.grid import EARTH_RADIUS_KM, distance_km, distances_km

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


def distances_to_shape_km(lats: np.ndarray, lons: np.ndarray, geometry,
                          simplify_deg: float = 0.05) -> np.ndarray:
    """Distance in km from many points to one shape (0 inside it), all at once.

    Used for distance decay around GLOBE's country (~41,000 cells). The shape is first
    simplified by simplify_deg (~5 km), which changes distances of hundreds of km by a
    negligible amount and makes this fast. As in distance_between_km, the nearest point
    is found in degrees, and for a shape near the ±180° meridian also shifted by ±360°.
    """
    simple = geometry.simplify(simplify_deg)
    points = shapely.points(lons, lats)
    min_lon, _, max_lon, _ = simple.bounds
    shifts = [0] + ([-360, 360] if min_lon < -150 or max_lon > 150 else [])
    best = np.full(len(lats), np.inf)
    for shift in shifts:
        lines = shapely.shortest_line(points, translate(simple, xoff=shift))
        ends = shapely.get_coordinates(lines).reshape(-1, 2, 2)  # (point, end, lon/lat)
        km = distances_km(ends[:, 0, 1], ends[:, 0, 0], ends[:, 1, 1], ends[:, 1, 0])
        best = np.minimum(best, km)
    return best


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
