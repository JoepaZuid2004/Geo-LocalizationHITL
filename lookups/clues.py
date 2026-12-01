"""Turn a journalist's clue into the set of countries it fits (country scale only).

The SDSS later turns this into a constraint layer (1 compatible, 0.5 weak, 0.05 rest).
A clue without a lookup match returns None: it is left out (neutral), never scored 0.
"""

import re
from dataclasses import dataclass

from lookups.tables import COUNTRIES_FILE, TEXT_SIGNALS_FILE, LookupTables

CLUE_TYPES = ("script", "driving_side", "phone_code", "country_name", "place_name")
# "Identifying clue: fits <= 5 countries" (CLAUDE.md parameter table). Weak countries
# count too: the clue still allows them.
IDENTIFYING_MAX_COUNTRIES = 5


@dataclass(frozen=True)
class CountryConstraint:
    """Which countries a clue fits.

    compatible: countries that fit (layer value 1).
    weak:       countries that fit only weakly (layer value 0.5), e.g. a minority script.
    identifying: True if compatible + weak together are at most 5 countries.
    source:     the table the answer comes from, for the audit trail.
    """

    clue_type: str
    value: str
    compatible: frozenset[str]
    weak: frozenset[str]
    identifying: bool
    source: str


def _constraint(clue_type: str, value: str, compatible: set[str], weak: set[str],
                source: str) -> CountryConstraint:
    weak = weak - compatible  # a country listed in both counts as fully compatible
    return CountryConstraint(
        clue_type=clue_type, value=value,
        compatible=frozenset(compatible), weak=frozenset(weak),
        identifying=len(compatible) + len(weak) <= IDENTIFYING_MAX_COUNTRIES,
        source=source,
    )


def _script(value: str, tables: LookupTables) -> CountryConstraint | None:
    entry = tables.scripts.get(value.strip().upper())
    # LATIN (and any script not in the table) is used too widely to say anything: neutral.
    if entry is None:
        return None
    return _constraint("script", value, set(entry.get("countries", [])),
                       set(entry.get("weak_countries", [])), TEXT_SIGNALS_FILE)


def _driving_side(value: str, tables: LookupTables) -> CountryConstraint:
    side = value.strip().lower()
    if side not in ("left", "right"):
        raise ValueError(f"driving side must be LEFT or RIGHT, got {value!r}")
    # A country whose driving side is unknown in the table must not be penalised for it,
    # so it counts as compatible with both sides.
    compatible = {iso for iso, c in tables.countries.items() if c.get("drive") in (side, None)}
    return _constraint("driving_side", value, compatible, set(), COUNTRIES_FILE)


def country_phone_codes(phone_field: str) -> list[str]:
    """Return the calling codes in a countries.json `phone` field as digit strings.

    Examples: "30" -> ["30"]; "+1-242" -> ["1242"]; "+1-809 and 1-829" -> ["1809", "1829"].
    """
    return [re.sub(r"\D", "", part) for part in phone_field.split("and")
            if re.sub(r"\D", "", part)]


def _phone_code(value: str, tables: LookupTables) -> CountryConstraint | None:
    raw = value.strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return None
    codes: dict[str, set[str]] = {}
    for iso, country in tables.countries.items():
        for code in country_phone_codes(country.get("phone") or ""):
            codes.setdefault(code, set()).add(iso)

    if raw.startswith("+") or raw.startswith("00"):
        # International form, possibly a whole number ("+30 210 ..."): take the longest
        # calling code it starts with, so "+1 242 ..." is the Bahamas and not the US.
        if raw.startswith("00"):
            digits = digits[2:]
        matches = [code for code in codes if digits.startswith(code)]
        if not matches:
            return None
        best = max(matches, key=len)
    else:
        # Without "+" or "00" the digits could be a local number ("210 ...") that only
        # looks like a code, so only an exact calling code counts.
        if digits not in codes:
            return None
        best = digits
    return _constraint("phone_code", value, codes[best], set(), COUNTRIES_FILE)


def _country_name(value: str, tables: LookupTables) -> CountryConstraint:
    # The journalist picks the country from a list, so the value is an ISO-2 code.
    iso = value.strip().upper()
    if iso not in tables.countries:
        raise ValueError(f"unknown ISO-2 country code {value!r}")
    return _constraint("country_name", value, {iso}, set(), COUNTRIES_FILE)


def clue_to_countries(clue_type: str, value: str, tables: LookupTables) -> CountryConstraint | None:
    """Return the countries a clue fits, or None if it gives no country constraint.

    place_name returns None here: it is a city-scale clue, matched against GeoNames
    cities500 in the SDSS, not a country constraint.
    """
    if clue_type not in CLUE_TYPES:
        raise ValueError(f"unknown clue type {clue_type!r}; expected one of {CLUE_TYPES}")
    if clue_type == "script":
        return _script(value, tables)
    if clue_type == "driving_side":
        return _driving_side(value, tables)
    if clue_type == "phone_code":
        return _phone_code(value, tables)
    if clue_type == "country_name":
        return _country_name(value, tables)
    return None  # place_name
