"""Tests for eval/extract_images.py, with two small synthetic zip files."""

import zipfile

from eval.extract_images import extract, index_zips, read_ids


def make_zips(folder):
    with zipfile.ZipFile(folder / "00.zip", "w") as zf:
        zf.writestr("test/00/111.jpg", b"image-111")
        zf.writestr("test/00/readme.txt", b"not an image")
    with zipfile.ZipFile(folder / "01.zip", "w") as zf:
        zf.writestr("test/01/222.jpg", b"image-222")


def test_index_maps_ids_to_their_zip(tmp_path):
    make_zips(tmp_path)
    index = index_zips(tmp_path)
    assert set(index) == {"111", "222"}
    assert index["222"] == (tmp_path / "01.zip", "test/01/222.jpg")


def test_extract_writes_one_jpg_per_id_and_reports_missing(tmp_path):
    make_zips(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    missing = extract(["222", "999", "111"], index_zips(tmp_path), out)
    assert missing == ["999"]
    assert (out / "111.jpg").read_bytes() == b"image-111"
    assert (out / "222.jpg").read_bytes() == b"image-222"


def test_read_ids_keeps_order_and_drops_duplicates(tmp_path):
    path = tmp_path / "ids.csv"
    path.write_text("continent,rank,id\nEU,1,b\nEU,2,a\nAS,1,b\n", encoding="utf-8")
    assert read_ids(path) == ["b", "a"]
