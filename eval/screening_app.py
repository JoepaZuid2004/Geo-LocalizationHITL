"""Screening in the browser: one image at a time, one key per decision.

Run on the laptop, from the repo root:

    uv run python -m eval.screening_app --benchmark-dir C:\\Users\\joepb\\thesis_data\\benchmark

The folder must hold screening_order.csv, pool.csv and screening_images\\ (from
eval/sampling.py and eval/extract_images.py); decisions go to screening_log.csv in it.
The page opens at http://127.0.0.1:8765. Stop with Ctrl+C; starting again resumes.

A small local web server (Python's http.server) serves the page and the images. The page
only ever receives the image and the continent: no id, coordinates or country (§4.8).
The server listens on 127.0.0.1 only, so nothing is reachable from outside this computer.
"""

import argparse
import json
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from eval.screening import COUNTRY_CAP, KEYS, QUOTA, Screening, read_countries, read_order

PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Screening</title>
<style>
  body { background:#111; color:#ddd; font-family:sans-serif; margin:0; text-align:center; }
  #bar { padding:8px; font-size:15px; }
  #banner { color:#fc6; font-weight:bold; min-height:1.4em; }
  img { max-width:98vw; max-height:80vh; }
  #keys { padding:8px; color:#999; }
  b { color:#fff; }
</style></head>
<body>
<div id="bar"></div>
<div id="banner"></div>
<img id="img" alt="">
<div id="keys"><b>A</b> accept &nbsp; <b>N</b> no clue &nbsp; <b>B</b> blur &nbsp;
<b>D</b> near duplicate &nbsp;|&nbsp; <b>U</b> correct the previous image &nbsp; <b>Esc</b> cancel</div>
<script>
let mode = "current", shownAt = 0, busy = true;
const img = document.getElementById("img");
img.onload = () => { shownAt = performance.now(); busy = false; };

async function load() {
  busy = true;
  const state = await (await fetch("/state?mode=" + mode)).json();
  document.getElementById("bar").textContent = state.bar;
  document.getElementById("banner").textContent = state.banner;
  if (state.done) { img.removeAttribute("src"); return; }
  if (state.missing) { mode = "current"; busy = false; return; }
  img.src = "/image?mode=" + mode + "&t=" + Date.now();  // t: never show a cached image
}

document.addEventListener("keydown", async (event) => {
  const key = event.key.toLowerCase();
  if (busy) return;
  if (key === "u" && mode === "current") { mode = "previous"; return load(); }
  if (key === "escape" && mode === "previous") { mode = "current"; return load(); }
  if (!"anbd".includes(key) || key.length !== 1) return;
  busy = true;
  const seconds = (performance.now() - shownAt) / 1000;
  await fetch("/decide", {method: "POST", body: JSON.stringify({key, seconds, mode})});
  mode = "current";
  load();
});
load();
</script></body></html>
"""

NAMES = {"AF": "Africa", "AS": "Asia", "EU": "Europe", "NA": "North America",
         "OC": "Oceania", "SA": "South America"}


def make_handler(screening: Screening, images: Path):
    """A request handler bound to one screening session."""

    class Handler(BaseHTTPRequestHandler):
        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _target(self, mode: str):
            """The image the page shows: the next one, or the previous one to correct."""
            if mode == "previous":
                return screening.by_id.get(screening.last_id) if screening.last_id else None
            return screening.current()

        def do_GET(self) -> None:
            url = urlparse(self.path)
            mode = parse_qs(url.query).get("mode", ["current"])[0]
            if url.path == "/":
                self._send(PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif url.path == "/state":
                self._send(json.dumps(self._state(mode)).encode("utf-8"), "application/json")
            elif url.path == "/image":
                item = self._target(mode)
                if item is None:
                    self._send(b"", "text/plain", 404)
                else:
                    self._send((images / f"{item.id}.jpg").read_bytes(), "image/jpeg")
            else:
                self._send(b"", "text/plain", 404)

        def _state(self, mode: str) -> dict:
            item = self._target(mode)
            if item is None and mode == "previous":
                return {"bar": "", "banner": "Nothing to correct yet.", "missing": True}
            if item is None:
                lines = [f"{NAMES[c]}: {p['accepted']}/{screening.quota} accepted, "
                         f"{p['screened']} screened" for c, p in screening.progress().items()]
                return {"done": True, "bar": "Screening finished.", "banner": " | ".join(lines)}
            p = screening.progress()[item.continent]
            bar = (f"{NAMES[item.continent]}: {p['accepted']}/{screening.quota} accepted, "
                   f"{p['screened']} screened, {p['left']} left")
            banner = ("Correcting the PREVIOUS image: choose its new decision (Esc = cancel)"
                      if mode == "previous" else "")
            return {"done": False, "bar": bar, "banner": banner}

        def do_POST(self) -> None:
            if urlparse(self.path).path != "/decide":
                return self._send(b"", "text/plain", 404)
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if data["key"] not in KEYS:
                return self._send(b"unknown key", "text/plain", 400)
            item = self._target(data["mode"])
            if item is not None:
                screening.record(item.id, data["key"], float(data["seconds"]),
                                 correction=data["mode"] == "previous")
            self._send(b"ok", "text/plain")

        def log_message(self, *args) -> None:
            pass  # keep the terminal quiet: no request lines

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--benchmark-dir", type=Path, required=True)
    parser.add_argument("--annotator", default="A1", help="who screens; logged with every row")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--quota", type=int, default=QUOTA,
                        help=f"accepted images per continent (test set: {QUOTA})")
    parser.add_argument("--cap", type=int, default=COUNTRY_CAP,
                        help=f"accepted images per country (test set: {COUNTRY_CAP})")
    args = parser.parse_args()

    folder = args.benchmark_dir
    screening = Screening(read_order(folder / "screening_order.csv"),
                          read_countries(folder / "pool.csv"),
                          folder / "screening_log.csv", args.annotator,
                          quota=args.quota, cap=args.cap)
    server = HTTPServer(("127.0.0.1", args.port),
                        make_handler(screening, folder / "screening_images"))
    url = f"http://127.0.0.1:{args.port}"
    print(f"Screening as {args.annotator}; open {url} (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped; every decision so far is in screening_log.csv.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
