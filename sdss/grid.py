"""The SDSS grid: H3 cells at one resolution for the whole world.

One resolution everywhere, so every cell has about the same area and cells can be
compared fairly (PLONK counts, the 50% / 90% regions). Checks at city scale (20 km)
use exact distances in km instead of finer cells.

Note: the h3 library takes and returns (lat, lon), unlike GeoJSON's (lon, lat). This
module hides that: its functions take lat and lon as separate, named arguments.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import h3
import numpy as np  # comes with shapely

REPO = Path(__file__).resolve().parent.parent
# The Earth radius h3 uses for great_circle_distance, so every distance in the project
# (h3's, distances_km, circles in sdss/shapes.py) agrees.
EARTH_RADIUS_KM = 6371.007180918475
# Res 3: ~41,000 cells of ~12,400 km² (~110 km across). Res 4 is tested on validation.
RESOLUTION = 3
CELL_COUNTRIES_FILE = REPO / "data" / "h3" / f"cell_countries_res{RESOLUTION}.json"


def cell_of(lat: float, lon: float) -> str:
    """The cell that contains a point."""
    return h3.latlng_to_cell(lat, lon, RESOLUTION)


def cell_centre(cell: str) -> tuple[float, float]:
    """The centre of a cell as (lon, lat), the GeoJSON order used in this project."""
    lat, lon = h3.cell_to_latlng(cell)
    return lon, lat


def neighbours(cell: str) -> list[str]:
    """The cells bordering a cell: 6, or 5 for one of H3's 12 pentagons."""
    return sorted(h3.grid_ring(cell, 1))


def disk(cell: str, k: int) -> list[str]:
    """The cell and every cell within k steps of it (k=1: the cell and its neighbours)."""
    return sorted(h3.grid_disk(cell, k))


def cell_polygon(cell: str) -> list[tuple[float, float]]:
    """A cell's outline as a closed ring of (lon, lat), drawable on a web map.

    A cell crossing the antimeridian has corners near +180 and -180; drawn as is, it
    would stretch across the whole map. Shifting the negative longitudes by +360 keeps
    it in one piece (web maps accept longitudes above 180).
    """
    ring = [(lon, lat) for lat, lon in h3.cell_to_boundary(cell)]
    lons = [lon for lon, _ in ring]
    if max(lons) - min(lons) > 180:
        ring = [(lon + 360 if lon < 0 else lon, lat) for lon, lat in ring]
    return ring + ring[:1]


def cells_outline(cells: set[str]) -> dict | None:
    """The outline of a set of cells as one GeoJSON geometry (e.g. a region on the map)."""
    return h3.cells_to_geo(sorted(cells)) if cells else None


def cells_area_km2(cells) -> float:
    """The total area of a set of cells in km² (cells differ slightly in size)."""
    return sum(h3.cell_area(cell, unit="km^2") for cell in cells)


def all_cells() -> list[str]:
    """Every cell on Earth at RESOLUTION, sorted so the order is always the same."""
    cells = []
    # H3 starts from 122 base cells (res 0); every finer cell descends from one of them.
    for base in h3.get_res0_cells():
        cells.extend(h3.cell_to_children(base, RESOLUTION))
    return sorted(cells)


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km between two points (haversine formula)."""
    return h3.great_circle_distance((lat1, lon1), (lat2, lon2), unit="km")


def distances_km(lat1, lon1, lat2, lon2) -> np.ndarray:
    """distance_km for whole numpy arrays at once (same formula, same Earth radius).

    The arguments broadcast like numpy arithmetic: e.g. cell latitudes as a column and
    sample latitudes as a row give a cells x samples table of distances.
    """
    phi1, phi2 = np.radians(lat1), np.radians(lat2)
    dphi, dlam = phi2 - phi1, np.radians(np.asarray(lon2) - np.asarray(lon1))
    a = np.sin(dphi / 2) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlam / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def cell_centres(cells: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """The centres of cells as two arrays: latitudes and longitudes."""
    points = np.array([h3.cell_to_latlng(cell) for cell in cells])
    return points[:, 0], points[:, 1]


@dataclass(frozen=True)
class CellCountries:
    """Which countries every land cell overlaps.

    cells:  cell -> ISO-2 codes; a border cell has several. Sea cells are absent:
            use countries_of(), which gives an empty set for them.
    sha256: hash of the table file, logged so a case can be re-run with the same table.
    """

    cells: dict[str, frozenset[str]]
    sha256: str

    def countries_of(self, cell: str) -> frozenset[str]:
        return self.cells.get(cell, frozenset())


def load_cell_countries(path: Path = CELL_COUNTRIES_FILE) -> CellCountries:
    """Load the table made by data/prepare_cell_countries.py."""
    raw = path.read_bytes()
    data = json.loads(raw)
    if data["_meta"]["resolution"] != RESOLUTION:
        # A table for another resolution would silently put countries in the wrong cells.
        raise ValueError(f"{path.name} is for resolution {data['_meta']['resolution']}, "
                         f"the grid uses {RESOLUTION}")
    cells = {cell: frozenset(isos) for cell, isos in data["cells"].items()}
    return CellCountries(cells=cells, sha256=hashlib.sha256(raw).hexdigest())
