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

import re

from lookups.places import Gazetteer
from lookups.regions import Regions
from sdss.claim import Claim, claim_from_country, claim_from_place, claim_from_region
from sdss.countries import CountryShapes
from streams.globe import country_to_iso, load_country_names

# Generic words the reviewer adds to a name ("Accra region", "Kwale County"); tried without
# them once. Without "County" the name often is the county town, which is close enough
# for an area to check.
GENERIC_ENDINGS = (" region", " area", " county", " district")

# Country names the reviewer writes that GeoNames spells differently (lower case). Kept
# here rather than in streams/globe.py, which is frozen.
REVIEWER_COUNTRY_ALIASES = {"united states virgin islands": "VI", "us virgin islands": "VI"}


def country_iso(text: str) -> str | None:
    """ISO-2 for one country name ("Ivory Coast", "United States"); None otherwise."""
    text = text.strip()
    return REVIEWER_COUNTRY_ALIASES.get(text.lower()) \
        or country_to_iso(text, load_country_names())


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
    for candidate in _name_variants(name):
        places = gazetteer.find_all(candidate, iso)
        if places:
            return claim_from_place(places[0])
        found = regions.find_all(candidate, iso)
        if found:
            return claim_from_region(found[0], countries)
    return None


def _name_variants(name: str) -> list[str]:
    """The name as written, with "St." spelled out (GeoNames writes "Saint Thomas"), each
    also without a generic ending."""
    spelled = [name]
    match = re.match(r"(?i)st\.?\s+", name)
    if match:
        spelled.append("Saint " + name[match.end():])
    names = []
    for text in spelled:
        names.append(text)
        for ending in GENERIC_ENDINGS:
            if text.lower().endswith(ending):
                names.append(text[: -len(ending)].strip())
    return names
