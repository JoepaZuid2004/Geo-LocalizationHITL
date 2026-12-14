"""Look up first-level regions (states, provinces, oblasts) in Natural Earth admin-1, offline.

Used for region-scale claims ("Kharkiv Oblast"). A name can match several regions (there
are many "Georgia"s and "Limburg"s), so find_all() returns every match and the journalist
picks one.

A region is found by any of its names: the local and English name, the alternative names,
the names in ~30 languages Natural Earth lists, the ISO 3166-2 code ("UA-63"), and the
name followed by its type ("Kharkiv Oblast", "Kharkiv Region").
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import shapefile  # the pyshp package
from shapely.geometry import shape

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


class Regions:
    """All admin-1 regions, with a name index."""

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
