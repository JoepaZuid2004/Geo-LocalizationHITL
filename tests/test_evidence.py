"""Tests for clues/evidence.py (schema) and the external-evidence layer in sdss/layers.py."""

import pytest
from shapely.geometry import MultiPolygon, Polygon, box

from clues.evidence import ExternalEvidence, geometry_from_drawing
from sdss import parameters as p
from sdss.grid import all_cells, cell_of, cell_polygon, neighbours
from sdss.layers import cell_coverage, external_layer
from sdss.shapes import circle

CELLS = all_cells()
AMSTERDAM = (52.3676, 4.9041)


def evidence(geometry, kind="location_match", strength="strong",
             source="Google Street View", **kw):
    return ExternalEvidence(id=1, version=1, kind=kind, geometry=geometry,
                            source=source, strength=strength, **kw)


# --- schema -------------------------------------------------------------------------

def test_point_becomes_a_circle():
    shape = geometry_from_drawing({"type": "Point", "coordinates": [4.9041, 52.3676]},
                                  radius_km=0.5)
    assert isinstance(shape, Polygon)
    assert shape.contains(shape.centroid)


def test_point_needs_a_radius():
    with pytest.raises(ValueError, match="radius"):
        geometry_from_drawing({"type": "Point", "coordinates": [4.9, 52.4]})


def test_lines_are_refused():
    with pytest.raises(ValueError):
        geometry_from_drawing({"type": "LineString", "coordinates": [[0, 0], [1, 1]]})


def test_drawing_past_180_is_cut():
    drawn = {"type": "Polygon", "coordinates": [[[179, -17], [181, -17], [181, -16],
                                                 [179, -16], [179, -17]]]}
    shape = geometry_from_drawing(drawn)
    assert isinstance(shape, MultiPolygon) and shape.bounds[2] <= 180


@pytest.mark.parametrize("field, value", [("kind", "rumour"), ("strength", "certain"),
                                          ("status", "deleted"), ("source", " ")])
def test_invalid_fields_are_refused(field, value):
    with pytest.raises(ValueError):
        evidence(box(4, 52, 5, 53), **{field: value})


def test_self_crossing_outline_is_refused():
    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1)])
    with pytest.raises(ValueError, match="valid"):
        evidence(bowtie)


def test_correction_is_a_new_version_and_leaves_the_old_one():
    first = evidence(box(4, 52, 5, 53), strength="weak")
    second = first.with_correction(strength="strong", note="checked again")
    assert (first.version, first.strength) == (1, "weak")
    assert (second.id, second.version, second.strength) == (1, 2, "strong")


# --- coverage -----------------------------------------------------------------------

def test_small_circle_touches_its_own_cell():
    coverage = cell_coverage(circle(*AMSTERDAM, 0.5))
    assert cell_of(*AMSTERDAM) in coverage
    assert coverage[cell_of(*AMSTERDAM)] < 0.01


def test_a_whole_cell_is_fully_covered():
    cell = cell_of(*AMSTERDAM)
    outline = Polygon(cell_polygon(cell)).buffer(0.01)  # a bit larger than the cell
    assert cell_coverage(outline)[cell] == pytest.approx(1.0)


# --- the layer ----------------------------------------------------------------------

def test_match_sets_touched_cells_to_1_and_the_rest_by_strength():
    layer = external_layer(evidence(circle(*AMSTERDAM, 0.5)), CELLS)
    assert layer.values[cell_of(*AMSTERDAM)] == 1.0
    assert layer.values[cell_of(48.8566, 2.3522)] == p.EVIDENCE_VALUE["strong"]  # Paris
    assert set(layer.values) == set(CELLS)


@pytest.mark.parametrize("strength", ["weak", "moderate", "strong"])
def test_strength_sets_the_outside_value(strength):
    layer = external_layer(evidence(circle(*AMSTERDAM, 0.5), strength=strength), CELLS)
    assert min(layer.values.values()) == p.EVIDENCE_VALUE[strength]


def test_supporting_region_works_like_a_match():
    match = external_layer(evidence(box(4, 52, 6, 53)), CELLS)
    support = external_layer(evidence(box(4, 52, 6, 53), kind="supporting_region"), CELLS)
    assert match.values == support.values


def test_ruling_out_a_town_barely_changes_its_cell():
    layer = external_layer(evidence(circle(*AMSTERDAM, 2.0), kind="area_ruled_out"), CELLS)
    value = layer.values[cell_of(*AMSTERDAM)]
    assert 0.9 < value < 1.0  # a 2 km town covers well under 1% of a ~12,000 km² cell
    assert layer.values[cell_of(48.8566, 2.3522)] == 1.0  # Paris: not touched


def test_ruling_out_a_whole_cell_gives_the_full_value():
    cell = cell_of(*AMSTERDAM)
    outline = Polygon(cell_polygon(cell)).buffer(0.01)
    layer = external_layer(evidence(outline, kind="area_ruled_out", strength="moderate"), CELLS)
    assert layer.values[cell] == pytest.approx(p.EVIDENCE_VALUE["moderate"])
    # Neighbours are only grazed by the 0.01° margin, so they stay close to 1.
    assert all(layer.values[n] > 0.9 for n in neighbours(cell))


def test_match_across_the_antimeridian():
    layer = external_layer(evidence(circle(-17.0, 179.99, 5.0)), CELLS)
    assert layer.values[cell_of(-17.0, 179.99)] == 1.0
    assert layer.values[cell_of(-17.0, -179.97)] == 1.0  # the other side of the meridian


def test_dismissed_evidence_gives_no_layer():
    with pytest.raises(ValueError, match="dismissed"):
        external_layer(evidence(box(4, 52, 5, 53)).dismissed(), CELLS)


def test_layer_records_where_it_came_from():
    layer = external_layer(evidence(box(4, 52, 5, 53), from_reviewer=True), CELLS)
    assert layer.name == "evidence:1"
    assert layer.details["from_reviewer"] is True and layer.details["version"] == 1
