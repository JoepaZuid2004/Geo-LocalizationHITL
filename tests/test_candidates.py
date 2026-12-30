"""Tests for sdss/candidates.py and sdss/checks.py, on a small patch of real H3 cells."""

import xml.etree.ElementTree as ET
from collections import Counter

import pytest

from lookups.places import Place
from sdss.candidates import (candidate_kml, find_candidates, largest_place_per_cell,
                             streams_pointing_at)
from sdss.checks import CHECK_KINDS, check_request, load_tools
from sdss.fusion import Surface, compute_levels
from sdss.grid import CellCountries, cell_centre, cell_of, disk
from sdss.layers import Layer

CENTRE = cell_of(52.0, 5.0)        # somewhere in the Netherlands
PATCH = disk(CENTRE, 5)            # 91 cells around it
NEIGHBOUR = next(cell for cell in disk(CENTRE, 1) if cell != CENTRE)


def ring_cells(k: int) -> list[str]:
    """The cells exactly k steps from CENTRE."""
    return sorted(set(disk(CENTRE, k)) - set(disk(CENTRE, k - 1)))


SECOND_PEAK = ring_cells(4)[0]     # far enough from CENTRE not to touch its candidate


def surface_from(values: dict[str, float]) -> Surface:
    """A surface with these relative values on PATCH (others tiny), rescaled to add up to 1."""
    raw = {cell: values.get(cell, 1e-6) for cell in PATCH}
    total = sum(raw.values())
    probabilities = {cell: v / total for cell, v in raw.items()}
    return Surface(probabilities, compute_levels(probabilities), entropy=0.0, weights={})


def two_peaks() -> Surface:
    """A big peak at CENTRE (with its neighbours) and a smaller one at SECOND_PEAK."""
    values = {cell: 10.0 for cell in disk(CENTRE, 1)}
    values[CENTRE] = 20.0
    values.update({cell: 5.0 for cell in disk(SECOND_PEAK, 1) if cell in PATCH})
    values[SECOND_PEAK] = 8.0
    return surface_from(values)


NO_PLACES: dict[str, Place] = {}
NL = CellCountries({cell: frozenset({"NL"}) for cell in PATCH}, sha256="")


def test_first_candidate_is_the_peak_and_its_neighbours():
    first = find_candidates(two_peaks(), NO_PLACES, NL)[0]
    assert first.rank == 1 and first.peak == CENTRE
    assert first.cells == disk(CENTRE, 1)


def test_second_candidate_starts_at_the_next_peak_and_does_not_touch_the_first():
    first, second = find_candidates(two_peaks(), NO_PLACES, NL, region_mass=0.99)[:2]
    assert second.peak == SECOND_PEAK
    touching_first = {near for cell in first.cells for near in disk(cell, 1)}
    assert not touching_first & set(second.cells)


def test_candidates_stay_inside_the_region_and_never_share_cells():
    surface = two_peaks()
    region = surface.region(0.5)
    candidates = find_candidates(surface, NO_PLACES, NL, n=None)
    cells = [cell for c in candidates for cell in c.cells]
    assert len(cells) == len(set(cells))
    assert set(cells) <= region


def test_n_limits_the_list_and_none_gives_all():
    surface = surface_from({cell: 1.0 for cell in PATCH})  # flat: many candidates
    assert len(find_candidates(surface, NO_PLACES, NL, n=3)) == 3
    assert len(find_candidates(surface, NO_PLACES, NL, n=None, region_mass=0.99)) > 3


def test_ties_go_to_the_lowest_cell_id():
    surface = surface_from({cell: 1.0 for cell in PATCH})
    first = find_candidates(surface, NO_PLACES, NL, region_mass=0.99)[0]
    assert first.peak == min(PATCH)


def test_mass_is_the_sum_of_its_cells():
    surface = two_peaks()
    first = find_candidates(surface, NO_PLACES, NL)[0]
    assert first.mass == pytest.approx(sum(surface.probabilities[c] for c in first.cells))


def test_named_after_the_peak_cells_place_even_if_a_neighbour_has_a_bigger_one():
    # A neighbour's place can be ~165 km away; the peak's own place is where it points.
    small = Place(1, "Smallville", "NL", 52.0, 5.0, 1_000)
    big = Place(2, "Bigtown", "NL", 52.1, 5.1, 50_000)
    first = find_candidates(two_peaks(), {CENTRE: small, NEIGHBOUR: big}, NL)[0]
    assert first.place == small
    assert first.label == "Smallville, NL"
    assert first.point == (52.0, 5.0)


def test_without_a_place_in_the_peak_cell_the_areas_largest_names_it():
    small = Place(1, "Smallville", "NL", 52.0, 5.0, 1_000)
    big = Place(2, "Bigtown", "NL", 52.1, 5.1, 50_000)
    other = next(cell for cell in disk(CENTRE, 1) if cell not in (CENTRE, NEIGHBOUR))
    first = find_candidates(two_peaks(), {NEIGHBOUR: big, other: small}, NL)[0]
    assert first.place == big
    assert first.point == (52.1, 5.1)


def test_without_a_place_the_label_names_the_countries_and_the_point_is_the_peak():
    first = find_candidates(two_peaks(), NO_PLACES, NL)[0]
    assert first.place is None and first.label == "area in NL"
    lon, lat = cell_centre(CENTRE)
    assert first.point == (lat, lon)


def test_layer_values_at_the_peak_are_reported():
    layer = Layer("plonk", {cell: (1.0 if cell == CENTRE else 0.5) for cell in PATCH})
    first = find_candidates(two_peaks(), NO_PLACES, NL, layers=[layer])[0]
    assert first.layer_values == {"plonk": 1.0}


def test_sea_cells_are_skipped_even_if_most_likely():
    land = CellCountries({cell: frozenset({"NL"}) for cell in PATCH if cell != CENTRE}, "")
    candidates = find_candidates(two_peaks(), NO_PLACES, land, n=None, region_mass=0.99)
    assert candidates[0].peak in ring_cells(1)  # next to the peak at sea
    assert all(CENTRE not in c.cells for c in candidates)


def test_a_cell_with_a_town_is_land_even_without_a_country_polygon():
    island = Place(1, "Islandtown", "PF", 52.0, 5.0, 600)
    nowhere = CellCountries({}, sha256="")
    candidates = find_candidates(two_peaks(), {CENTRE: island}, nowhere, n=None)
    assert [c.cells for c in candidates] == [[CENTRE]]


def test_a_region_without_any_land_still_gives_a_candidate():
    first = find_candidates(two_peaks(), NO_PLACES, CellCountries({}, sha256=""))[0]
    assert first.peak == CENTRE and first.label == "area at sea"


def test_plonk_points_where_its_samples_lie_not_where_its_layer_is_high():
    layers = [Layer("plonk", dict.fromkeys(PATCH, 0.9)), Layer("globe", dict.fromkeys(PATCH, 0.4))]
    first = find_candidates(two_peaks(), NO_PLACES, NL, layers=layers)[0]
    assert streams_pointing_at(first, Counter({NEIGHBOUR: 5, SECOND_PEAK: 95})) == ["plonk"]
    assert streams_pointing_at(first, Counter({NEIGHBOUR: 4, SECOND_PEAK: 96})) == []


def test_globe_points_inside_its_country_and_a_dismissed_stream_never_does():
    globe = Layer("globe", dict.fromkeys(PATCH, 0.5))
    first = find_candidates(two_peaks(), NO_PLACES, NL, layers=[globe])[0]  # PLONK dismissed
    assert streams_pointing_at(first, Counter({CENTRE: 100})) == ["globe"]


def test_largest_place_per_cell_keeps_the_biggest_and_the_lowest_id_on_ties():
    a = Place(5, "A", "NL", 52.0, 5.0, 100)
    b = Place(3, "B", "NL", 52.0, 5.0, 100)        # same cell, same size, lower id
    c = Place(9, "C", "NL", 52.0, 5.0, 50)
    best = largest_place_per_cell(sorted([a, b, c], key=lambda place: place.geonameid))
    assert best == {CENTRE: b}


def test_kml_is_valid_xml_with_a_closed_outline_and_escaped_name():
    place = Place(1, "Ham & Eggs", "NL", 52.0, 5.0, 1_000)
    first = find_candidates(two_peaks(), {CENTRE: place}, NL)[0]
    root = ET.fromstring(candidate_kml(first))
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    assert root.find(".//k:name", ns).text == "Candidate 1: Ham & Eggs, NL"
    coords = root.find(".//k:outerBoundaryIs//k:coordinates", ns).text.split()
    assert coords[0] == coords[-1]          # a KML ring must be closed
    lon, lat = map(float, coords[0].split(","))
    assert 3 < lon < 7 and 50 < lat < 54    # lon first, as KML requires


def test_check_request_names_the_candidate_and_lists_fitting_tools():
    tools = load_tools()
    first = find_candidates(two_peaks(), NO_PLACES, NL)[0]
    request = check_request(first, tools)
    assert "area in NL" in request.text
    named = check_request(first, tools, {"NL": "Netherlands"})
    assert "Check around area in Netherlands:" in named.text
    assert request.point == first.point
    assert request.tools and all(set(t.checks) & set(CHECK_KINDS) for t in request.tools)
    assert "suncalc" not in {t.id for t in request.tools}


def test_tool_links_carry_no_coordinates_or_placeholders():
    for tool in load_tools():
        assert tool.url.startswith("https://")
        assert "{" not in tool.url and "@" not in tool.url and "?" not in tool.url
