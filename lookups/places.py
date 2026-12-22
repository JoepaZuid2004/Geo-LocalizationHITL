"""Look up place names in GeoNames cities500 (all places with >= 500 inhabitants), offline.

Used for GLOBE's predicted city now, and for the journalist's place_name clues later.
A name is only searched within one given country: "Toronto" in the Netherlands is not
found, rather than silently jumping to Canada.
"""

import hashlib
import io
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CITIES_FILE = REPO / "data" / "geonames" / "cities500.zip"


@dataclass(frozen=True)
class Place:
    geonameid: int
    name: str
    country: str
    lat: float
    lon: float
    population: int


def normalise_place_name(name: str) -> str:
    """Lower case, no accents, hyphens as spaces: "São-Paulo" -> "sao paulo"."""
    # NFKD splits "ã" into "a" + a separate accent mark, which is then dropped.
    decomposed = unicodedata.normalize("NFKD", name)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(no_accents.casefold().replace("-", " ").split())


def read_place_points(path: Path = CITIES_FILE) -> list[tuple[float, float, str]]:
    """(lat, lon, country code) of every place in cities500, in file order."""
    with zipfile.ZipFile(path) as archive:
        text = archive.read(f"{path.stem}.txt").decode("utf-8")
    points = []
    for line in text.splitlines():
        f = line.split("\t", 9)  # only the first columns are needed
        points.append((float(f[4]), float(f[5]), f[8]))
    return points


class Gazetteer:
    """cities500, with a name index per country.

    A country's index is built the first time that country is searched: indexing all
    ~200,000 places with their alternative names at once would be slow and use a lot
    of memory, while one case only needs one or two countries.
    """

    def __init__(self, path: Path = CITIES_FILE):
        raw = path.read_bytes()
        self.sha256 = hashlib.sha256(raw).hexdigest()  # logged in the audit trail
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            text = archive.read(f"{path.stem}.txt").decode("utf-8")
        self._lines: dict[str, list[str]] = {}
        for line in text.splitlines():
            # GeoNames columns: 0 id, 1 name, 2 ascii name, 3 alternative names,
            # 4 lat, 5 lon, 8 country code, 14 population.
            country = line.split("\t", 9)[8]
            self._lines.setdefault(country, []).append(line)
        self._index: dict[str, dict[str, list[Place]]] = {}
        self._text: dict[str, str] | None = None  # country -> all its lines, normalised

    def _country_index(self, country: str) -> dict[str, list[Place]]:
        if country not in self._index:
            index: dict[str, list[Place]] = {}
            for line in self._lines.get(country, []):
                f = line.split("\t")
                place = Place(geonameid=int(f[0]), name=f[1], country=f[8],
                              lat=float(f[4]), lon=float(f[5]), population=int(f[14] or 0))
                keys = {normalise_place_name(n) for n in [f[1], f[2], *f[3].split(",")]}
                for key in keys - {""}:
                    index.setdefault(key, []).append(place)
            self._index[country] = index
        return self._index[country]

    def places(self) -> list[Place]:
        """Every place in cities500, sorted by GeoNames id (e.g. to index them by grid cell)."""
        places = []
        for lines in self._lines.values():
            for line in lines:
                f = line.split("\t", 15)
                places.append(Place(geonameid=int(f[0]), name=f[1], country=f[8],
                                    lat=float(f[4]), lon=float(f[5]),
                                    population=int(f[14] or 0)))
        return sorted(places, key=lambda place: place.geonameid)

    def find(self, name: str, country: str) -> Place | None:
        """The place in `country` called `name`; if several, the one with most inhabitants."""
        key = normalise_place_name(name)
        matches = self._country_index(country).get(key, []) if key else []
        if not matches:
            return None
        # Ties on population go to the lowest GeoNames id, so the answer never depends
        # on the order of the file.
        return max(matches, key=lambda place: (place.population, -place.geonameid))

    def find_all(self, name: str, country: str | None = None) -> list[Place]:
        """Every place called `name`, in one country or (country None) worldwide.

        Most inhabitants first, then lowest GeoNames id. For a claim: the journalist
        picks one of these.
        """
        key = normalise_place_name(name)
        if not key:
            return []
        if country:
            countries = [country]
        else:
            # Building every country's name index would be slow, so first find the
            # countries whose text contains the name at all; only those get an index.
            if self._text is None:
                self._text = {c: normalise_place_name("\n".join(lines))
                              for c, lines in self._lines.items()}
            countries = sorted(c for c, text in self._text.items() if key in text)
        matches = {place.geonameid: place for c in countries
                   for place in self._country_index(c).get(key, [])}
        return sorted(matches.values(), key=lambda place: (-place.population, place.geonameid))
