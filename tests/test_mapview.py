"""Tests for sdss/mapview.py: what goes on the map, and that a map can be written."""

from sdss.fusion import fuse
from sdss.grid import all_cells, cell_of
from sdss.layers import plonk_layer
from sdss.mapview import cells_geojson, make_map


def test_cells_at_the_minimum_are_left_out():
    a, b = cell_of(52.37, 4.90), cell_of(48.86, 2.35)
    geo = cells_geojson({a: 1.0, b: 0.05}, minimum=0.05)
    assert [f["properties"]["cell"] for f in geo["features"]] == [a]
    assert geo["features"][0]["properties"]["value"] == 1.0


def test_make_map_writes_html(tmp_path):
    cells = all_cells()
    layer = plonk_layer([52.37, 52.0], [4.90, 5.0], cells)
    fmap = make_map([layer], fuse([layer], cells), [(52.37, 4.90, "truth", "green")])
    path = tmp_path / "map.html"
    fmap.save(str(path))
    html = path.read_text(encoding="utf-8")
    assert "layer: plonk" in html and "50% region" in html
