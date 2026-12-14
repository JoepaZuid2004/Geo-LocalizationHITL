"""External evidence: what the journalist finds in tools the system cannot reach
(Street View, satellite imagery, ...) or in the image itself, drawn on the map.

Three kinds (CLAUDE.md, Evidence from external tools):

- location_match:    "the photo was taken here" (e.g. a Street View match);
- area_ruled_out:    "the photo was not taken here";
- supporting_region: "it is probably somewhere in here" (weaker than a match in meaning,
                     the same as a match on the search map).

Strength (weak / moderate / strong) says how sure the journalist is. It sets how much the
evidence shapes the search map (sdss/layers.py), and only strong evidence shapes the
confirmed area. A point (a Street View match) is stored as a circle with a radius the
journalist gives, because every check has some spatial uncertainty.

An evidence item is never changed: a correction is a new version with the same id and
a higher version number, and a dismissal sets status "dismissed". The audit trail keeps
every version; only active items become layers.
"""

from dataclasses import dataclass, replace

from shapely.geometry import MultiPolygon, Polygon, shape

from sdss.shapes import WORLD, circle, wrap_antimeridian

KINDS = ("location_match", "area_ruled_out", "supporting_region")
STRENGTHS = ("weak", "moderate", "strong")
STATUSES = ("active", "dismissed")


@dataclass(frozen=True)
class ExternalEvidence:
    """One piece of external evidence.

    id:          stays the same across corrections.
    version:     1, 2, ...: a correction is a new version (with_correction()).
    kind:        one of KINDS.
    geometry:    the drawn area as a shapely Polygon or MultiPolygon (lon/lat).
    source:      the tool it was found with ("Google Street View") or "image".
    strength:    one of STRENGTHS.
    note:        the journalist's free text.
    status:      "active" or "dismissed".
    from_reviewer: True if the journalist accepted it from an AI reviewer suggestion.
    """

    id: int
    version: int
    kind: str
    geometry: object
    source: str
    strength: str
    note: str = ""
    status: str = "active"
    from_reviewer: bool = False

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}, not {self.kind!r}")
        if self.strength not in STRENGTHS:
            raise ValueError(f"strength must be one of {STRENGTHS}, not {self.strength!r}")
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}, not {self.status!r}")
        if not isinstance(self.geometry, (Polygon, MultiPolygon)) or self.geometry.is_empty:
            raise ValueError("geometry must be a non-empty Polygon or MultiPolygon")
        if not self.geometry.is_valid:
            raise ValueError("geometry is not valid (e.g. its outline crosses itself)")
        if not WORLD.contains(self.geometry):
            raise ValueError("geometry must lie within lon -180..180 and lat -90..90")
        if not self.source.strip():
            raise ValueError("source must name the tool (or 'image')")

    def with_correction(self, **changes) -> "ExternalEvidence":
        """A new version with some fields changed; this version stays as it was."""
        return replace(self, version=self.version + 1, **changes)

    def dismissed(self) -> "ExternalEvidence":
        """The same evidence, marked dismissed (it then no longer becomes a layer)."""
        return replace(self, status="dismissed")


def geometry_from_drawing(geojson: dict, radius_km: float | None = None):
    """Turn a shape drawn on the web map (GeoJSON) into an evidence geometry.

    A Point needs radius_km and becomes a circle; a Polygon or MultiPolygon is taken as
    drawn. Web maps can give longitudes beyond ±180 after panning across the meridian,
    so the result is cut at ±180 like every other shape.
    """
    kind = geojson.get("type")
    if kind == "Point":
        if radius_km is None:
            raise ValueError("a point needs a radius in km")
        lon, lat = geojson["coordinates"][:2]
        return circle(lat, lon, radius_km)
    if kind in ("Polygon", "MultiPolygon"):
        return wrap_antimeridian(shape(geojson))
    raise ValueError(f"cannot use a {kind!r} as evidence: draw a point or an area")
