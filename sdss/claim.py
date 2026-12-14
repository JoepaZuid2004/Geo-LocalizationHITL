"""The claim area: a claimed location as an exact shape, plus the claimed country.

A claim is a point, a place, a region or a country (CLAUDE.md, Claim area):

- point   -> a circle of CLAIM_RADIUS_KM around it;
- place   -> a cities500 match (the journalist picks one if there are several) + circle;
- region  -> its Natural Earth admin-1 polygon (picked the same way);
- country -> its Natural Earth polygons, with overseas territories split off.

The claim never enters the search map: it is only compared with the confirmed area in
decision-tree rule C2: is the confirmed area inside claim.geometry, and how far is it
from it (distance_to_claim_km)?

Shapes are shapely geometries in WGS84, with x = lon and y = lat (see sdss/shapes.py).
"""

from dataclasses import dataclass, field

from lookups.places import Place
from lookups.regions import Region
from sdss import parameters as p
from sdss.countries import CountryShapes
from sdss.shapes import circle, distance_between_km
from streams.globe import country_to_iso, load_country_names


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


def distance_to_claim_km(claim: Claim, geometry) -> float:
    """Shortest distance in km between a shape and the claim area; 0 if they touch."""
    return distance_between_km(geometry, claim.geometry)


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
