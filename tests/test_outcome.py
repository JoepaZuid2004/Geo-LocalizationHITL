"""Tests for sdss/outcome.py and the parameter hash, on the real H3 grid with synthetic layers."""

from shapely.geometry import box

from sdss import parameters as p
from sdss.claim import Claim
from sdss.decision_tree import TreeResult
from sdss.fusion import fuse
from sdss.grid import all_cells, cell_of, neighbours
from sdss.layers import Layer
from sdss.outcome import (INSIDE_INNER, INSIDE_OUTER, OUTSIDE_REGIONS, claim_cells,
                          claim_position, outcome_record, stream_agreement)
from sdss.shapes import circle

CELLS = all_cells()
ATHENS = (37.98, 23.73)
ANKARA = (39.93, 32.86)
LIMA = (-12.05, -77.04)


def ring(lat_lon):
    """A cell and its six neighbours."""
    centre = cell_of(*lat_lon)
    return {centre, *neighbours(centre)}


def claim_at(lat_lon, country="GR"):
    return Claim("place", "X", country, circle(*lat_lon, 20), {}, 20)


# One layer with a high peak at Athens (7 cells x 1), a lower one at Ankara (7 x 0.3) and
# 1e-6 elsewhere (~41,000 x 1e-6 = 0.04). Athens holds ~77%, Ankara ~23%, the rest ~0.5%:
# Athens is in the 50% region, Ankara only in the 90% region, Lima in neither.
VALUES = {cell: 1e-6 for cell in CELLS}
VALUES.update(dict.fromkeys(ring(ANKARA), 0.3))
VALUES.update(dict.fromkeys(ring(ATHENS), 1.0))
LAYER = Layer("plonk", VALUES)
SURFACE = fuse([LAYER], CELLS)


def position(lat_lon):
    return claim_position(SURFACE, claim_cells(claim_at(lat_lon), CELLS))


def test_claim_cells_include_the_centre_cell():
    assert cell_of(*ATHENS) in claim_cells(claim_at(ATHENS), CELLS)


def test_claim_position():
    assert position(ATHENS) == INSIDE_INNER
    assert position(ANKARA) == INSIDE_OUTER
    assert position(LIMA) == OUTSIDE_REGIONS


def test_country_claim_position_uses_its_best_cell():
    # Most of this box is far from Athens, but it touches the 50% region.
    greece = Claim("country", "GR", "GR", box(20, 35, 26, 41), {})
    assert claim_position(SURFACE, claim_cells(greece, CELLS)) == INSIDE_INNER


def test_stream_agreement_by_country():
    claim = claim_at(ATHENS)
    assert stream_agreement(claim, "GR", "TR") == {"plonk": True, "globe": False,
                                                   "agreement": "one"}
    assert stream_agreement(claim, "GR", "GR")["agreement"] == "both"
    assert stream_agreement(claim, "TR", "BG")["agreement"] == "neither"


def test_a_dismissed_stream_is_recorded_as_none():
    assert stream_agreement(claim_at(ATHENS), "GR", None) == {"plonk": True, "globe": None,
                                                              "agreement": "one"}


def test_a_claim_without_country_has_no_agreement():
    found = stream_agreement(claim_at((0.0, -30.0), country=None), "BR", "BR")
    assert found == {"plonk": None, "globe": None, "agreement": "neither"}


def test_record_without_a_claim():
    result = TreeResult("open", "C4", None, None, "insufficient", False)
    record = outcome_record(result, None, SURFACE, [LAYER], CELLS)
    assert record["claim"] is None
    assert record["tree"]["reason"] == "insufficient"
    assert record["parameter_hash"] == p.parameter_hash()


def test_record_with_a_claim():
    result = TreeResult("located", "C3", "supported", "C2", None, True)
    record = outcome_record(result, claim_at(ATHENS), SURFACE, [LAYER], CELLS,
                            plonk_country="GR", globe_country="TR")
    claim = record["claim"]
    assert claim["centre_cell"] == cell_of(*ATHENS)
    assert claim["layer_values"] == {"plonk": 1.0}
    assert claim["position"] == INSIDE_INNER
    assert claim["streams"]["agreement"] == "one"
    assert record["tree"]["claim_verdict"] == "supported"


# --- parameter hash -----------------------------------------------------------------

def test_parameter_hash_is_stable_and_follows_values(monkeypatch):
    first = p.parameter_hash()
    assert first == p.parameter_hash() and len(first) == 64
    monkeypatch.setattr(p, "CLAIM_RADIUS_KM", 25.0)
    assert p.parameter_hash() != first


def test_old_rule_set_parameters_are_gone():
    for name in ("SUPPORT_REGION", "CONTRADICTION_REGION", "CITY_SCALE_KM", "FLAT_ENTROPY"):
        assert not hasattr(p, name)
