"""Resolve a place name the AI reviewer wrote ("Fujairah, United Arab Emirates") to an area.

The same local resolver as the claim (sdss/claim.py): GeoNames cities500 places, Natural
Earth admin-1 regions and countries. That way a suggested area can be drawn on the map,
turned into evidence and measured against the truth (rq4_protocol.md).

Nothing is guessed. The text after the last comma must be one known country; a name
that matches nothing in it gives None ("no area" in the audit trail). The smoke test
showed the reviewer often writes areas no map has ("Maghreb region", "Northern Italy /
Swiss Alps border region"): those stay unresolved, and the prompt is the place to fix
that, not this code.
"""

from lookups.places import Gazetteer
from lookups.regions import Regions
from sdss.claim import Claim, claim_from_country, claim_from_place, claim_from_region
from sdss.countries import CountryShapes
from streams.globe import country_to_iso, load_country_names

# Generic words the reviewer adds to a name ("Accra region"); tried without them once.
GENERIC_ENDINGS = (" region", " area")


def country_iso(text: str) -> str | None:
    """ISO-2 for one country name ("Ivory Coast", "United States"); None otherwise."""
    return country_to_iso(text.strip(), load_country_names())


def resolve_area(text: str, gazetteer: Gazetteer, regions: Regions,
                 countries: CountryShapes) -> Claim | None:
    """The area a name stands for, as a Claim (kind place / region / country), or None.

    Order: a country name on its own; then a place (most inhabitants first) and then a
    region, both within the named country. A place comes before a region because it is
    the more precise area to check ("Fujairah" is both a city and an emirate).
    """
    name, _, country_text = text.strip().rpartition(",")
    if not name:  # no comma: the whole text is the name
        name, country_text = country_text, ""
    name, country_text = name.strip(), country_text.strip()
    iso = None
    if country_text:
        iso = country_iso(country_text)
        if iso is None:
            return None  # "Morocco/Algeria", "Central Europe": not one country
    own_iso = country_iso(name)
    if own_iso and (iso is None or own_iso == iso):
        return claim_from_country(own_iso, countries)
    for candidate in _without_generic_endings(name):
        places = gazetteer.find_all(candidate, iso)
        if places:
            return claim_from_place(places[0])
        found = regions.find_all(candidate, iso)
        if found:
            return claim_from_region(found[0], countries)
    return None


def _without_generic_endings(name: str) -> list[str]:
    names = [name]
    for ending in GENERIC_ENDINGS:
        if name.lower().endswith(ending):
            names.append(name[: -len(ending)].strip())
    return names
