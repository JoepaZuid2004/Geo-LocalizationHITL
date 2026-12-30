"""Look up first-level regions (states, provinces, oblasts) in Natural Earth admin-1, offline.

Used for region-scale claims ("Kharkiv Oblast"). A name can match several regions (there
are many "Georgia"s and "Limburg"s), so find_all() returns every match and the journalist
picks one.

A region is found by any of its names: the local and English name, the alternative names,
the names in ~30 languages Natural Earth lists, the ISO 3166-2 code ("UA-63"), and the
name followed by its type ("Kharkiv Oblast", "Kharkiv Region").

In some countries Natural Earth's admin-1 level is finer than the regions people name:
Italy has provinces ("Palermo"), not regions ("Sicily"); England has counties, not "West
Midlands". Its `region` field says which group a province belongs to, so each group is
added as one more region: the provinces merged. A real admin-1 name always wins over a
group of the same name in the same country.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import shapefile  # the pyshp package
from shapely.geometry import shape
from shapely.ops import unary_union

from lookups.places import normalise_place_name

REPO = Path(__file__).resolve().parent.parent
ADMIN1_FILE = REPO / "data" / "naturalearth" / "ne_10m_admin_1_states_provinces.zip"


@dataclass(frozen=True)
class Region:
    """One admin-1 region.

    country: Natural Earth's ISO-2 code (iso_a2); may be "-99". The claimed country is
             taken from the polygons instead (sdss/claim.py), which handles overseas
             regions such as Guyane the same way as the rest of the system.
    """

    adm1_code: str
    name: str
    name_en: str
    type_en: str
    country: str
    iso_3166_2: str
    geometry: object


def region_names(fields: dict) -> set[str]:
    """Every normalised name a region can be found by (see the module docstring)."""
    names = {fields.get("name"), fields.get("name_en"), fields.get("name_local"),
             fields.get("iso_3166_2")}
    names.update((fields.get("name_alt") or "").split("|"))
    # Language fields are name_ plus a 2- or 3-letter code (name_de, name_zht); name_alt
    # and name_len look the same but are not names in a language.
    names.update(value for key, value in fields.items()
                 if re.fullmatch(r"name_[a-z]{2,3}", key) and key not in ("name_alt", "name_len"))
    for base in (fields.get("name"), fields.get("name_en")):
        for kind in (fields.get("type"), fields.get("type_en")):
            if base and kind:
                # Transliterated types can end in an apostrophe ("Oblast'"); people type
                # "Kharkiv Oblast".
                names.add(f"{base} {kind.strip(chr(39) + '’. ')}")
    return {normalise_place_name(str(n)) for n in names if n} - {""}


GROUP_TYPE = "group of regions"


def region_groups(records: list[tuple[dict, object]]) -> list[tuple[Region, set[str], set[str]]]:
    """One Region per (country, `region` field), its members merged (see the module docstring),
    with the names it is found by and its members' adm1 codes.

    Skipped when an admin-1 region of the same country already has that name, so "Sicily"
    becomes a group but a name that is also a province keeps meaning the province.
    Besides the group's own name, a name every member carries is the group's name too:
    each Sicilian province lists "Sicilia" as an alternative name.
    """
    own_names = {(fields.get("iso_a2"), name)
                 for fields, _ in records for name in region_names(fields)}
    members: dict[tuple[str, str], list[tuple[dict, object]]] = {}
    for fields, geometry in records:
        group = (fields.get("region") or "").strip()
        country = fields.get("iso_a2") or ""
        if group and (country, normalise_place_name(group)) not in own_names:
            members.setdefault((country, group), []).append((fields, geometry))
    groups = []
    for (country, group), items in sorted(members.items(), key=lambda item: item[0]):
        region = Region(f"group:{country}:{group}", group, group, GROUP_TYPE, country, "",
                        unary_union([geometry for _, geometry in items]))
        shared = set.intersection(*(region_names(fields) for fields, _ in items)) \
            if len(items) > 1 else set()
        codes = {fields["adm1_code"] for fields, _ in items}
        groups.append((region, {normalise_place_name(group)} | shared, codes))
    return groups


class Regions:
    """All admin-1 regions and the groups of them, with a name index."""

    def __init__(self, records: list[tuple[dict, object]], sha256: str = "") -> None:
        """records: (attribute fields, shapely geometry) per region."""
        self.sha256 = sha256
        self._index: dict[str, list[Region]] = {}
        for fields, geometry in records:
            region = Region(fields["adm1_code"], fields["name"], fields.get("name_en") or "",
                            fields.get("type_en") or "", fields.get("iso_a2") or "",
                            fields.get("iso_3166_2") or "", geometry)
            for key in region_names(fields):
                self._index.setdefault(key, []).append(region)
        for group, names, member_codes in region_groups(records):
            for key in names:
                # A name all members share stands for the group, not for each member.
                self._index[key] = [region for region in self._index.get(key, [])
                                    if region.adm1_code not in member_codes] + [group]

    def find_all(self, name: str, country: str | None = None) -> list[Region]:
        """Every region called `name` (optionally only in one ISO-2 country), sorted."""
        matches = self._index.get(normalise_place_name(name), [])
        if country:
            matches = [region for region in matches if region.country == country]
        unique = {region.adm1_code: region for region in matches}
        return sorted(unique.values(), key=lambda region: (region.country, region.name))


def load_regions(path: Path = ADMIN1_FILE) -> Regions:
    """Read the Natural Earth admin-1 shapefile (zipped); takes a few seconds."""
    with shapefile.Reader(str(path)) as reader:
        records = [(item.record.as_dict(), shape(item.shape.__geo_interface__))
                   for item in reader.iterShapeRecords()]
    return Regions(records, hashlib.sha256(path.read_bytes()).hexdigest())
