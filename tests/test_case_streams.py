"""Tests for cases/streams.py: finding cached stream results, and the live-run hook."""

import json
import sys

import pytest

from cases import streams
from cases.remote_stream import StreamError
from cases.streams import (StreamConfig, find_cached, find_in_caches, load_stream_config,
                           sha256_bytes, stream_results)


def write_result(folder, name, image_bytes):
    folder.mkdir(exist_ok=True)
    record = {"image": {"file": "x.jpg", "sha256": sha256_bytes(image_bytes)}}
    path = folder / f"{name}.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_found_by_name_and_hash(tmp_path):
    path = write_result(tmp_path, "123", b"image A")
    assert find_cached(tmp_path, sha256_bytes(b"image A"), "123") == path


def test_found_by_hash_under_another_name(tmp_path):
    path = write_result(tmp_path, "123", b"image A")
    assert find_cached(tmp_path, sha256_bytes(b"image A"), "my_upload") == path


def test_same_name_but_another_image_is_not_found(tmp_path):
    write_result(tmp_path, "123", b"image A")
    assert find_cached(tmp_path, sha256_bytes(b"image B"), "123") is None


def test_unreadable_files_and_missing_folders_are_skipped(tmp_path):
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    assert find_cached(tmp_path, "abc") is None
    assert find_cached(tmp_path / "nowhere", "abc") is None


def config(tmp_path, command=None) -> StreamConfig:
    return StreamConfig(caches={"plonk": [tmp_path / "plonk"], "globe": [tmp_path / "globe"]},
                        commands={"plonk": command, "globe": command},
                        live_folder=tmp_path / "live" if command else None)


def test_results_are_found_in_any_of_several_folders(tmp_path):
    image = tmp_path / "photo.jpg"
    image.write_bytes(b"demo image")
    # Each stream has its own folders, as in config.local.toml: HPC first, then demo.
    folders = {s: [tmp_path / "hpc" / s, tmp_path / "demo" / s] for s in ("plonk", "globe")}
    for folder in folders["plonk"] + folders["globe"]:
        folder.mkdir(parents=True)
    plonk = write_result(folders["plonk"][1], "p", b"demo image")  # only in the demo folder
    globe = write_result(folders["globe"][0], "g", b"demo image")  # only in the HPC folder
    two_folders = StreamConfig(caches=folders, commands={"plonk": None, "globe": None})
    assert stream_results(image, two_folders) == {"plonk": plonk, "globe": globe}
    assert find_in_caches(folders["plonk"], sha256_bytes(b"another image")) is None


def test_stream_results_from_the_cache(tmp_path):
    image = tmp_path / "photo.jpg"
    image.write_bytes(b"image A")
    plonk = write_result(tmp_path / "plonk", "a", b"image A")
    globe = write_result(tmp_path / "globe", "b", b"image A")
    assert stream_results(image, config(tmp_path)) == {"plonk": plonk, "globe": globe}


def test_missing_results_without_a_command_name_the_streams(tmp_path):
    image = tmp_path / "photo.jpg"
    image.write_bytes(b"image A")
    write_result(tmp_path / "globe", "b", b"image A")
    with pytest.raises(LookupError, match="no cached PLONK result"):
        stream_results(image, config(tmp_path))


FAKE_STREAM = """
import hashlib, json, sys
from pathlib import Path
images, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
for image in images.iterdir():
    sha = hashlib.sha256(image.read_bytes()).hexdigest()
    (out / f"{image.stem}.json").write_text(json.dumps({"image": {"sha256": sha}}))
"""


def test_a_live_command_fills_the_live_folder_not_the_cache(tmp_path):
    script = tmp_path / "fake_stream.py"
    script.write_text(FAKE_STREAM, encoding="utf-8")
    image = tmp_path / "photo.jpg"
    image.write_bytes(b"new image")
    command = f'"{sys.executable}" "{script}" {{images}} {{out}}'.replace("\\", "/")
    found = stream_results(image, config(tmp_path, command))
    assert found["plonk"] == tmp_path / "live" / "plonk" / "photo.json"
    assert found["globe"] == tmp_path / "live" / "globe" / "photo.json"
    assert not (tmp_path / "plonk").exists() and not (tmp_path / "globe").exists()
    # The evaluation never reads live results, nor starts a run.
    with pytest.raises(LookupError, match="PLONK and GLOBE"):
        stream_results(image, config(tmp_path, command), live=False)


def test_a_failing_live_command_is_a_stream_error(tmp_path):
    image = tmp_path / "photo.jpg"
    image.write_bytes(b"new image")
    command = f'"{sys.executable}" -c "raise SystemExit(1)"'.replace("\\", "/")
    with pytest.raises(StreamError, match="live run failed"):
        stream_results(image, config(tmp_path, command))


def test_only_streams_without_a_result_run_on_the_server(tmp_path, monkeypatch):
    image = tmp_path / "photo.jpg"
    image.write_bytes(b"new image")
    globe = write_result(tmp_path / "globe", "g", b"new image")
    asked = []

    def fake_server(image, missing, server, live_folder):
        asked.append((missing, server))
        live_folder.mkdir()
        write_result(live_folder / "plonk", "p", b"new image")

    monkeypatch.setattr(streams, "run_streams", fake_server)
    server = StreamConfig(caches={s: [tmp_path / s] for s in ("plonk", "globe")},
                          commands={"plonk": None, "globe": None},
                          live_folder=tmp_path / "live", server="ubuntu@1.2.3.4")
    expected = {"plonk": tmp_path / "live" / "plonk" / "p.json", "globe": globe}
    assert stream_results(image, server) == expected
    assert stream_results(image, server) == expected  # the second time from the live folder
    assert asked == [(["plonk"], "ubuntu@1.2.3.4")]


def test_config_needs_a_streams_section(tmp_path):
    file = tmp_path / "config.local.toml"
    file.write_text('case_dir = "C:/cases"\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[streams\]"):
        load_stream_config(file)
    file.write_text('[streams]\nplonk_cache = "C:/p"\nglobe_cache = "C:/g"\n', encoding="utf-8")
    loaded = load_stream_config(file)
    assert loaded.commands == {"plonk": None, "globe": None}
    assert [p.name for p in loaded.caches["globe"]] == ["g"]
    # A list of folders is kept in its order.
    file.write_text('[streams]\nplonk_cache = ["C:/p", "C:/demo/p"]\nglobe_cache = "C:/g"\n',
                    encoding="utf-8")
    assert [p.name for p in load_stream_config(file).caches["plonk"]] == ["p", "p"]
    assert load_stream_config(file).caches["plonk"][1].parent.name == "demo"


def test_live_runs_need_a_live_folder(tmp_path):
    file = tmp_path / "config.local.toml"
    text = '[streams]\nplonk_cache = "C:/p"\nglobe_cache = "C:/g"\nserver = "ubuntu@1.2.3.4"\n'
    file.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="live_folder"):
        load_stream_config(file)
    file.write_text(text + 'live_folder = "C:/demo"\n', encoding="utf-8")
    loaded = load_stream_config(file)
    assert (loaded.server, loaded.live_folder.name) == ("ubuntu@1.2.3.4", "demo")
