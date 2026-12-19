"""Annotation in the browser: the clues of each accepted image, plus free-text observations.

Run on the laptop, from the repo root:

    uv run python -m eval.annotation_app --benchmark-dir C:\\Users\\joepb\\thesis_data\\benchmark

The folder must hold screening_log.csv and screening_images\\. Clues go to annotations.csv,
observations to annotation_images.csv. The page opens at http://127.0.0.1:8766. Stop with
Ctrl+C; starting again resumes at the first image that is not done.

As in the screening app, the page never receives the image id, coordinates, country or
any stream output (§4.8): images are addressed by their position in the list. The server
listens on 127.0.0.1 only. Annotation uses no external tools (§10): what the annotator
reads in the image is all that is recorded.
"""

import argparse
import json
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from eval.annotation import (DRIVING_SIDES, LEGIBILITY, TIERS, Annotation, read_accepted,
                             route_of, script_options)
from lookups.tables import LookupTables, load_tables

# Labels follow the rows of the clue tables in protocol §5.
LABELS = {
    "country_name": "Country name", "place_name": "Place or street name",
    "phone_code": "Phone number or calling code", "web_domain": "Web domain",
    "plate_country_code": "Licence plate with country code", "flag": "Flag",
    "landmark": "Known landmark", "postcode": "Postcode",
    "script": "Script", "language": "Language within a script",
    "driving_side": "Driving side", "plate_format": "Plate format or colour",
    "road_markings": "Road markings", "road_sign_style": "Road sign style",
    "road_furniture": "Bollards, guardrails, km markers", "utility_poles": "Utility poles",
    "brand": "Brands and chains", "currency": "Currency",
}

PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Annotation</title>
<style>
  body { background:#111; color:#ddd; font-family:sans-serif; margin:0; display:flex; }
  #left { flex:1; text-align:center; padding:8px; }
  #left img { max-width:100%; max-height:92vh; }
  #right { width:430px; padding:8px 12px; background:#1b1b1b; height:100vh;
           overflow-y:auto; box-sizing:border-box; font-size:14px; }
  label { display:block; margin-top:6px; color:#aaa; }
  input, select, textarea { width:100%; box-sizing:border-box; background:#222; color:#eee;
                            border:1px solid #444; padding:4px; font-size:14px; }
  textarea { height:90px; }
  button { margin-top:8px; padding:5px 10px; }
  table { width:100%; border-collapse:collapse; margin-top:6px; }
  td { border-top:1px solid #333; padding:3px; vertical-align:top; }
  #error { color:#f66; min-height:1.2em; }
  #bar { font-weight:bold; color:#fff; }
  .hint { color:#888; font-size:12px; }
</style></head>
<body>
<div id="left"><img id="img" alt=""></div>
<div id="right">
  <div id="bar"></div>
  <h3>Clues (Tier A and B only)</h3>
  <table id="clues"></table>
  <h3 id="formtitle">Add a clue</h3>
  <label>Type <select id="type"></select></label>
  <div class="hint" id="typeinfo"></div>
  <label>Value <span id="valuebox"></span></label>
  <div class="hint" id="valuehint"></div>
  <label>Literal text (? for an illegible character)<input id="text"></label>
  <label>Legibility <select id="legibility"></select></label>
  <label>Object id (clues on the same sign or shop share one)<input id="object"></label>
  <button id="saveclue">Save clue</button> <button id="cancel">Cancel edit</button>
  <div id="error"></div>
  <h3>Observations (free text, from the image only)</h3>
  <textarea id="obs" placeholder="What a journalist would tell the AI reviewer"></textarea>
  <button id="prev">&larr; Previous</button>
  <button id="next">Save image and next &rarr;</button>
</div>
<script>
let opts, i = 0, editing = null, shown = [], obsFor = null;
const $ = (id) => document.getElementById(id);

async function post(path, body) {
  const r = await fetch(path, {method: "POST", body: JSON.stringify(body)});
  return {ok: r.ok, text: await r.text()};
}

function valueInput(type) {
  // Lookup clues get a list, so the value always matches a lookup table.
  const lists = {script: opts.scripts, driving_side: opts.driving_sides,
                 country_name: opts.countries};
  if (lists[type]) {
    const s = document.createElement("select");
    s.innerHTML = '<option value="">choose...</option>' + lists[type].map(
      (o) => Array.isArray(o) ? `<option value="${o[0]}">${o[1]} (${o[0]})</option>`
                              : `<option>${o}</option>`).join("");
    return s;
  }
  return document.createElement("input");
}

function showType() {
  const t = opts.types.find((x) => x.type === $("type").value);
  $("typeinfo").textContent = `Tier ${t.tier}, route ${t.route}`;
  const box = $("valuebox");
  box.innerHTML = "";
  const input = valueInput(t.type);
  input.id = "value";
  box.appendChild(input);
  $("valuehint").textContent = {
    phone_code: "With + (e.g. +504). Only an area code visible? Leave empty, put the number in the literal text.",
    place_name: "The name as you read it.",
  }[t.type] || (t.route === "external" ? "Free text: what the clue means." : "");
}

function resetForm() {
  editing = null;
  $("formtitle").textContent = "Add a clue";
  $("text").value = "";
  $("error").textContent = "";
  // Suggest the first letter no clue of this image uses yet: a new clue is usually a new
  // object; for a clue on an object already listed, type that object's letter instead.
  const used = new Set(shown.map((c) => c.object_id));
  let k = 0;
  while (used.has(String.fromCharCode(97 + k))) k++;
  $("object").value = String.fromCharCode(97 + k);
  showType();
}

async function load() {
  const s = await (await fetch("/state?i=" + i)).json();
  $("bar").textContent = `Image ${i + 1} of ${s.n} | done: ${s.n_done}` +
                         (s.image_done ? " | this image: done" : "");
  $("img").src = "/image?i=" + i;
  // Only on arriving at an image: after saving a clue, keep the unsaved observations.
  if (i !== obsFor) { $("obs").value = s.observations; obsFor = i; }
  shown = s.clues;
  // Buttons refer to a position in `shown`, so quotes in the text cannot break them.
  $("clues").innerHTML = shown.map((c, k) =>
    `<tr><td>${c.clue_id}</td><td>${esc(c.object_id)}</td><td>${c.tier}</td><td>${c.type}</td>
     <td>${esc(c.value)}</td><td>${esc(c.text)}</td><td>${c.legibility}</td>
     <td><button onclick="edit(${k})">edit</button>
     <button onclick="del(${c.clue_id})">x</button></td></tr>`).join("");
  resetForm();
}

function esc(s) {
  // Show typed text as text, never as HTML.
  const d = document.createElement("div");
  d.textContent = s;
  return d.innerHTML;
}

function edit(k) {
  const c = shown[k];
  editing = c.clue_id;
  $("formtitle").textContent = "Correct clue " + c.clue_id;
  $("type").value = c.type;
  showType();
  $("value").value = c.value;
  $("text").value = c.text;
  $("legibility").value = c.legibility;
  $("object").value = c.object_id;
}

async function del(clueId) {
  if (!confirm("Delete clue " + clueId + "?")) return;
  await post("/delete", {i, clue_id: clueId});
  load();
}

$("saveclue").onclick = async () => {
  const r = await post("/clue", {i, clue_id: editing, type: $("type").value,
    value: $("value").value, text: $("text").value, legibility: $("legibility").value,
    object_id: $("object").value});
  if (!r.ok) { $("error").textContent = r.text; return; }
  load();
};
$("cancel").onclick = resetForm;
$("type").onchange = showType;
$("prev").onclick = () => { if (i > 0) { i--; load(); } };
$("next").onclick = async () => {
  await post("/save", {i, observations: $("obs").value});
  if (i < opts.n - 1) i++;
  load();
};

(async () => {
  opts = await (await fetch("/options")).json();
  $("type").innerHTML = opts.types.map(
    (t) => `<option value="${t.type}">${t.tier}: ${t.label}</option>`).join("");
  $("legibility").innerHTML = opts.legibility.map((l) => `<option>${l}</option>`).join("");
  i = opts.start;
  load();
})();
</script></body></html>
"""


def options(annotation: Annotation, tables: LookupTables) -> dict:
    """Everything the form needs: types, lists for the lookup clues, the start position."""
    first_open = next((k for k, image_id in enumerate(annotation.image_ids)
                       if image_id not in annotation.done), len(annotation.image_ids) - 1)
    return {
        "types": [{"type": t, "label": LABELS[t], "tier": tier, "route": route_of(t)}
                  for t, tier in TIERS.items()],
        "scripts": script_options(tables),
        "driving_sides": list(DRIVING_SIDES),
        "countries": sorted(([iso, c["name"]] for iso, c in tables.countries.items()),
                            key=lambda pair: pair[1]),
        "legibility": list(LEGIBILITY),
        "n": len(annotation.image_ids),
        "start": first_open,
    }


def make_handler(annotation: Annotation, tables: LookupTables, images: Path):
    """A request handler bound to one annotation session."""

    class Handler(BaseHTTPRequestHandler):
        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data) -> None:
            self._send(json.dumps(data).encode("utf-8"), "application/json")

        def do_GET(self) -> None:
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if url.path == "/":
                return self._send(PAGE.encode("utf-8"), "text/html; charset=utf-8")
            if url.path == "/options":
                return self._json(options(annotation, tables))
            image_id = annotation.image_ids[int(query.get("i", ["0"])[0])]
            if url.path == "/image":
                self._send((images / f"{image_id}.jpg").read_bytes(), "image/jpeg")
            elif url.path == "/state":
                # The image id stays on the server: the page gets the clues without it.
                clues = [{k: v for k, v in c.items() if k != "image_id"}
                         for c in annotation.active_clues(image_id)]
                self._json({"n": len(annotation.image_ids), "n_done": len(annotation.done),
                            "image_done": image_id in annotation.done, "clues": clues,
                            "observations": annotation.observations.get(image_id, "")})
            else:
                self._send(b"", "text/plain", 404)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            image_id = annotation.image_ids[int(data["i"])]
            try:
                if path == "/clue":
                    clue_id = int(data["clue_id"]) if data.get("clue_id") is not None else None
                    annotation.save_clue(image_id, data["type"], data["value"], data["text"],
                                         data["legibility"], data["object_id"], clue_id)
                elif path == "/delete":
                    annotation.delete_clue(image_id, int(data["clue_id"]))
                elif path == "/save":
                    annotation.save_image(image_id, data["observations"])
                else:
                    return self._send(b"", "text/plain", 404)
            except ValueError as error:
                # Shown under the form, so the annotator can fix the value.
                return self._send(str(error).encode("utf-8"), "text/plain; charset=utf-8", 400)
            self._send(b"ok", "text/plain")

        def log_message(self, *args) -> None:
            pass  # keep the terminal quiet: no request lines

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--benchmark-dir", type=Path, required=True)
    parser.add_argument("--annotator", default="A1", help="who annotates; logged with every row")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()

    folder = args.benchmark_dir
    tables = load_tables()
    annotation = Annotation(read_accepted(folder / "screening_log.csv"),
                            folder / "annotations.csv", folder / "annotation_images.csv",
                            tables, args.annotator)
    server = HTTPServer(("127.0.0.1", args.port),
                        make_handler(annotation, tables, folder / "screening_images"))
    url = f"http://127.0.0.1:{args.port}"
    print(f"Annotating {len(annotation.image_ids)} images as {args.annotator}; "
          f"open {url} (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped; everything so far is in annotations.csv and annotation_images.csv.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
