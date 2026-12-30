"""Tests for cases/remote_stream.py with a fake server: no SSH, no network."""

import hashlib
import subprocess

import pytest

from cases import remote_stream
from cases.remote_stream import StreamError, run_streams

SERVER = "ubuntu@1.2.3.4"


class FakeServer:
    """Records the ssh/scp calls; a download writes a file. Fails on a call with `fail_on`."""

    def __init__(self, fail_on: str | None = None) -> None:
        self.calls, self.fail_on = [], fail_on

    def __call__(self, args: list[str]) -> None:
        self.calls.append(args)
        if self.fail_on and self.fail_on in " ".join(args):
            raise StreamError(f"failed on {self.fail_on}")
        if args[0] == "scp" and args[1].startswith(SERVER):
            with open(args[2], "w", encoding="utf-8") as f:
                f.write("{}")


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "secret source; rm -rf x.JPG"
    path.write_bytes(b"new image")
    return path


NAME = hashlib.sha256(b"new image").hexdigest()[:16]


def test_results_come_back_and_the_server_is_cleaned(tmp_path, image):
    server = FakeServer()
    run_streams(image, ["plonk", "globe"], SERVER, tmp_path / "live", run=server)
    for stream in ("plonk", "globe"):
        assert [p.name for p in (tmp_path / "live" / stream).iterdir()] == [f"{NAME}.json"]
    assert server.calls[-1] == ["ssh", SERVER, f"rm -rf live/{NAME}"]
    # The user's file name stays on the laptop.
    sent_to_server = [part for args in server.calls for part in args if part != str(image)]
    assert not any("secret" in part for part in sent_to_server)


def test_only_the_asked_stream_runs(tmp_path, image):
    server = FakeServer()
    run_streams(image, ["globe"], SERVER, tmp_path / "live", run=server)
    commands = " ".join(" ".join(args) for args in server.calls)
    assert "streams.globe" in commands and "streams.plonk" not in commands


@pytest.mark.parametrize("step", ["mkdir", "streams.globe", "globe/" + NAME])
def test_a_failure_still_cleans_the_server_and_leaves_no_result(tmp_path, image, step):
    server = FakeServer(fail_on=step)
    with pytest.raises(StreamError, match="failed on"):
        run_streams(image, ["globe"], SERVER, tmp_path / "live", run=server)
    assert server.calls[-1][-1] == f"rm -rf live/{NAME}"
    assert not list((tmp_path / "live").glob("globe/*.json"))


def test_every_image_sent_is_logged(tmp_path, image):
    run_streams(image, ["globe"], SERVER, tmp_path / "live", run=FakeServer())
    log = (tmp_path / "live" / "sent_images.log").read_text(encoding="utf-8")
    assert SERVER in log and hashlib.sha256(b"new image").hexdigest() in log
    assert "secret" not in log


@pytest.mark.parametrize("server", ["-oProxyCommand=x@y", "ubuntu", "ubuntu@1.2.3.4; ls", ""])
def test_a_server_that_is_no_address_is_refused(tmp_path, image, server):
    with pytest.raises(ValueError, match="server must look like"):
        run_streams(image, ["globe"], server, tmp_path / "live", run=FakeServer())


def test_other_image_types_are_refused(tmp_path):
    photo = tmp_path / "photo.heic"
    photo.write_bytes(b"x")
    with pytest.raises(ValueError, match=".heic"):
        run_streams(photo, ["globe"], SERVER, tmp_path / "live", run=FakeServer())


@pytest.mark.parametrize("code, message", [(255, "could not be reached"),
                                           (1, "run on the server failed")])
def test_messages_tell_a_lost_connection_from_a_failed_run(monkeypatch, code, message):
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs:
                        subprocess.CompletedProcess(args, code, "FAILED: reason\n", ""))
    with pytest.raises(StreamError, match=f"{message}.*FAILED: reason"):
        remote_stream.run(["ssh", SERVER, "true"])
