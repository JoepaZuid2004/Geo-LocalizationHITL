"""One case from start to outcome: the location detection loop without the interface.

CaseSession links every part (CLAUDE.md, How the system works):

    start         image + cached PLONK and GLOBE results + target precision + claim
                  -> AI layers, first search map
    add_clue      a clue from the image -> lookup -> clue layer (+ restriction)
    add_evidence  external evidence -> evidence layer (+ restriction if strong)
    correct /     a new version of a clue or evidence item, or a dismissed layer
    dismiss
    evaluate      fuse -> candidate areas + check requests -> confirmed area ->
                  decision tree -> outcome record
    stop / close  the journalist stops (C4) / gives the final verdict

Every step goes to the case's event log (audit/events.py) and the case database keeps
the log's head and the latest outcome (cases/database.py). The same class will serve the
interface and the RQ4 simulated journalist, so all three run the same code.

The AI reviewer is only partly part of it: the journalist's messages to it are logged
(message_reviewer); the reviewer call itself comes later (its input: reviewer/summary.py).
"""

import hashlib
import json
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from audit.events import EventLog
from cases.database import CaseDatabase
from cases.report import entry_text
from clues.evidence import ExternalEvidence
from lookups.clues import CLUE_TYPES, clue_to_countries
from lookups.places import Gazetteer
from lookups.tables import LookupTables, load_tables
from lookups.places import Place
from sdss import parameters as p
from sdss.candidates import Candidate, find_candidates, largest_place_per_cell
from sdss.checks import CheckRequest, Tool, check_request, load_tools
from sdss.claim import Claim
from sdss.confirmed import (ConfirmedArea, Restriction, clue_restriction, confirmed_area,
                            evidence_restriction)
from sdss.countries import CountryShapes, load_country_shapes
from sdss.decision_tree import TARGETS, TreeResult, evaluate
from sdss.fusion import Surface, fuse, shared_weights
from sdss.grid import CellCountries, all_cells, cell_centre, cell_of, load_cell_countries
from sdss.layers import Layer, clue_layer, external_layer, globe_layer, plonk_layer
from sdss.outcome import outcome_record


@dataclass
class World:
    """The fixed data every case uses, loaded once (takes a few seconds)."""

    cells: list[str]
    cell_countries: CellCountries
    country_shapes: CountryShapes
    gazetteer: Gazetteer
    tables: LookupTables
    place_list: list[Place]    # every cities500 place, to name areas (cases/report.py)
    places: dict[str, Place]   # cell -> its largest place, to name candidate areas
    tools: list[Tool]          # external tools for the check requests

    @classmethod
    def load(cls) -> "World":
        gazetteer = Gazetteer()
        place_list = gazetteer.places()
        return cls(all_cells(), load_cell_countries(), load_country_shapes(), gazetteer,
                   load_tables(), place_list, largest_place_per_cell(place_list), load_tools())

    def country_name(self, iso: str | None) -> str:
        """The English name of a country (ISO-2), or the code itself if unknown."""
        record = self.tables.countries.get(iso or "")
        return record["name"] if record else (iso or "unknown")

    def hashes(self) -> dict:
        """Hashes of the data files, logged so a case can be re-run on the same data."""
        return {"cell_countries": self.cell_countries.sha256,
                "country_shapes": self.country_shapes.sha256,
                "cities500": self.gazetteer.sha256, **self.tables.hashes}


@dataclass
class Item:
    """One piece of human evidence in the session: a clue or an external evidence item.

    name:     the layer name ("clue:2", "evidence:1"); stays the same across versions.
    version:  1, 2, ...; the log entity is f"{name}@v{version}".
    group:    the object a clue belongs to (shared weight); evidence is its own group.
    """

    name: str
    version: int
    group: str
    layer: Layer | None
    restriction: Restriction | None
    content: dict
    active: bool = True

    @property
    def entity(self) -> str:
        return f"{self.name}@v{self.version}"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def short_hash(obj) -> str:
    """A short, stable hash of a settings dict, for plan ids."""
    text = json.dumps(obj, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def plonk_point(lats: list[float], lons: list[float], peak_cell: str) -> tuple[float, float]:
    """PLONK's point by the top-cell rule (rq3_protocol.md): the mean of the samples in its
    peak cell, else the cell centre."""
    inside = [(lat, lon) for lat, lon in zip(lats, lons) if cell_of(lat, lon) == peak_cell]
    if not inside:
        lon, lat = cell_centre(peak_cell)
        return lat, lon
    return (sum(lat for lat, _ in inside) / len(inside),
            sum(lon for _, lon in inside) / len(inside))


class CaseSession:
    """A running case. Create it with CaseSession.start()."""

    def __init__(self, world: World, db: CaseDatabase, case_id: str, log: EventLog,
                 target: str, claim: Claim | None) -> None:
        self.world, self.db, self.case_id, self.log = world, db, case_id, log
        self.target, self.claim = target, claim
        self.streams: dict[str, Layer] = {}         # "plonk", "globe"
        self.stream_countries: dict[str, str | None] = {}
        self.dismissed_streams: set[str] = set()
        self.dismissal_reasons: dict[str, str] = {}  # layer name -> the journalist's reason
        self.items: dict[str, Item] = {}
        self.globe_result: dict | None = None       # GLOBE's parsed answer, for the reviewer
        self.plonk_countries: Counter = Counter()   # ISO-2 (or "sea") -> number of samples
        self.surface: Surface | None = None
        self.candidates: list[Candidate] = []
        self.check_requests: list[CheckRequest] = []
        self.confirmed: ConfirmedArea | None = None
        self.result: TreeResult | None = None
        # The conversation with the AI reviewer: {"role": "journalist" | "reviewer", "text"}.
        self.messages: list[dict] = []
        self.stopped = False
        self._clue_count = self._evidence_count = 0

    # --- start ---------------------------------------------------------------------

    @classmethod
    def start(cls, world: World, db: CaseDatabase, image: Path, plonk_file: Path,
              globe_file: Path, target: str, claim: Claim | None = None,
              claim_choice: dict | None = None, context: str = "") -> "CaseSession":
        """Open a new case and build the first search map from the cached stream results.

        claim_choice: how the claim was resolved (e.g. which of several matches the
        journalist picked), for the audit trail.
        context: the journalist's free text (source, story); only stored.
        """
        if target not in TARGETS:
            raise ValueError(f"target must be one of {TARGETS}")
        runs = {"plonk": json.loads(plonk_file.read_text(encoding="utf-8")),
                "globe": json.loads(globe_file.read_text(encoding="utf-8"))}
        image_hash = sha256_file(image)
        for name, run in runs.items():
            # A cached result of another image would silently give the wrong map.
            if run["image"]["sha256"] != image_hash:
                raise ValueError(f"the cached {name} result is for another image "
                                 f"({run['image']['file']})")
        case_id = db.create(target, claim)
        log = db.open_log(case_id)
        session = cls(world, db, case_id, log, target, claim)

        # The image is copied into the case folder, so the case stays complete.
        image_copy = db.case_dir / case_id / f"image{image.suffix.lower()}"
        shutil.copy2(image, image_copy)
        log.append("create_case", "journalist",
                   generated=[{"id": "image", "type": "image", "file": image_copy.name,
                               "sha256": sha256_file(image_copy)},
                              {"id": "context@v1", "type": "context", "text": context}],
                   data={"data_hashes": world.hashes()})
        log.append("enter_claim", "journalist",
                   generated=[{"id": "claim@v1", "type": "claim", "target": target,
                               **({"kind": claim.kind, "label": claim.label,
                                   "country": claim.country, "source": claim.source,
                                   "radius_km": claim.radius_km} if claim else {"kind": None})}],
                   data={"choice": claim_choice or {}})

        session._add_plonk(runs["plonk"])
        session._add_globe(runs["globe"])
        db.save_head(case_id, log)
        return session

    def _add_plonk(self, run: dict) -> None:
        samples = run["samples"]
        lats, lons = samples["lat"], samples["lon"]
        layer = plonk_layer(lats, lons, self.world.cells)
        lat, lon = plonk_point(lats, lons, layer.details["peak_cell"])
        match = self.world.country_shapes.country_at(lat, lon)
        self.streams["plonk"] = layer
        self.stream_countries["plonk"] = match.iso if match else None
        # Where the samples fall, per country: the reviewer reads this instead of 1,000 points.
        for s_lat, s_lon in zip(lats, lons):
            found = self.world.country_shapes.country_at(s_lat, s_lon)
            self.plonk_countries[found.iso if found else "sea"] += 1
        plan = {"id": f"plan:plonk@{run['model']['hf_commit'][:8]}-{short_hash(run['settings'])}",
                "model": run["model"]["id"], "hf_commit": run["model"]["hf_commit"],
                "settings": run["settings"]}
        self.log.append("plonk_run", "plonk", used=["image"], plan=plan,
                        generated=[{"id": "layer:plonk@v1", "type": "layer",
                                    "samples": len(lats), "peak_cell": layer.details["peak_cell"],
                                    "point": [lat, lon], "country": self.stream_countries["plonk"],
                                    "bandwidth_km": layer.details["bandwidth_km"]}],
                        data={"gpu": run["hardware"]["gpu"], "run_utc": run["created_utc"],
                              "image_sha256_run": run["image"]["sha256"]})

    def _add_globe(self, run: dict) -> None:
        result = run["result"]
        self.globe_result = result
        layer = globe_layer(result["country"], result["city"], self.world.cells,
                            self.world.cell_countries, self.world.country_shapes,
                            self.world.gazetteer)
        plan = {"id": f"plan:globe@{run['prompt']['sha256'][:12]}-{short_hash(run['settings'])}",
                "model": run["model"]["dir"], "hf_commit": run["model"]["hf_commit"],
                "prompt": run["prompt"]["file"], "prompt_sha256": run["prompt"]["sha256"],
                "settings": run["settings"]}
        entity = {"id": "layer:globe@v1", "type": "layer", "country": result["country"],
                  "city": result["city"], "reasoning": result["reasoning"],
                  "city_match": layer.details["city_match"] if layer else None}
        if layer is not None:
            self.streams["globe"] = layer
            self.stream_countries["globe"] = result["country"]
        else:
            # No usable country (parse failure): no layer, but the run stays in the log.
            entity["status_note"] = "no country: no layer"
        self.log.append("globe_run", "globe", used=["image"], plan=plan, generated=[entity],
                        data={"gpu": run["hardware"]["gpu"], "run_utc": run["created_utc"],
                              "image_sha256_run": run["image"]["sha256"]})

    # --- human evidence -------------------------------------------------------------

    def add_clue(self, clue_type: str, value: str, object_id: str | None = None,
                 text: str = "", box: list | None = None, from_reviewer: bool = False) -> Item:
        """A clue from the image: looked up, then a constraint layer and a restriction.

        A clue without a lookup match is logged but makes no layer (neutral).
        """
        if clue_type not in CLUE_TYPES:
            raise ValueError(f"clue type must be one of {CLUE_TYPES}")
        self._clue_count += 1
        name = f"clue:{self._clue_count}"
        content = {"clue_type": clue_type, "value": value, "object_id": object_id,
                   "text": text, "box": box}
        item = self._clue_item(name, 1, content)
        self.log.append("accept_suggestion" if from_reviewer else "enter_clue", "journalist",
                        used=["image"], generated=[{"id": item.entity, "type": "clue", **content}],
                        attributed_to=["ai_reviewer"] if from_reviewer else None)
        self._log_lookup(item)
        self.items[name] = item
        return item

    def _clue_item(self, name: str, version: int, content: dict) -> Item:
        constraint = clue_to_countries(content["clue_type"], content["value"], self.world.tables)
        layer = clue_layer(name, constraint, self.world.cells, self.world.cell_countries)
        restriction = clue_restriction(name, constraint, self.world.country_shapes)
        return Item(name, version, content["object_id"] or name, layer, restriction,
                    {**content, "_constraint": layer.details if layer else None})

    def _log_lookup(self, item: Item) -> None:
        found = item.content["_constraint"]
        self.log.append("lookup", "rule_code", used=[item.entity],
                        generated=[{"id": f"lookup:{item.entity}", "type": "lookup_result",
                                    "match": found is not None,
                                    **({k: found[k] for k in ("compatible", "weak", "source",
                                                              "identifying")} if found else {})}],
                        data={"tables": self.world.tables.hashes})

    def add_evidence(self, kind: str, geometry, source: str, strength: str, note: str = "",
                     from_reviewer: bool = False) -> Item:
        """External evidence (location match / area ruled out / supporting region)."""
        self._evidence_count += 1
        evidence = ExternalEvidence(self._evidence_count, 1, kind, geometry, source, strength,
                                    note, from_reviewer=from_reviewer)
        item = self._evidence_item(evidence)
        self.log.append("accept_suggestion" if from_reviewer else "add_evidence", "journalist",
                        generated=[self._evidence_entity(item, evidence)],
                        attributed_to=["ai_reviewer"] if from_reviewer else None)
        self.items[item.name] = item
        return item

    def _evidence_item(self, evidence: ExternalEvidence) -> Item:
        name = f"evidence:{evidence.id}"
        return Item(name, evidence.version, name, external_layer(evidence, self.world.cells),
                    evidence_restriction(name, evidence), {"evidence": evidence})

    @staticmethod
    def _evidence_entity(item: Item, evidence: ExternalEvidence) -> dict:
        return {"id": item.entity, "type": "external_evidence", "kind": evidence.kind,
                "geometry": evidence.geometry.__geo_interface__, "source": evidence.source,
                "strength": evidence.strength, "note": evidence.note,
                "from_reviewer": evidence.from_reviewer}

    def correct(self, name: str, reason: str, **changes) -> Item:
        """A new version of a clue or evidence item; the old one stays in the log."""
        old = self._active_item(name)
        if name.startswith("clue:"):
            content = {k: v for k, v in old.content.items() if not k.startswith("_")}
            content.update(changes)
            new = self._clue_item(name, old.version + 1, content)
            entity = {"id": new.entity, "type": "clue", "derived_from": old.entity, **content}
        else:
            evidence = old.content["evidence"].with_correction(**changes)
            new = self._evidence_item(evidence)
            entity = {**self._evidence_entity(new, evidence), "derived_from": old.entity}
        self.log.append("correct_evidence", "journalist", used=[old.entity],
                        generated=[entity], data={"reason": reason})
        if name.startswith("clue:"):
            self._log_lookup(new)
        self.items[name] = new
        return new

    def dismiss(self, name: str, reason: str) -> None:
        """Dismiss a layer: "plonk", "globe", "clue:2", "evidence:1". Logged, kept in the trail."""
        if name in ("plonk", "globe"):
            if name not in self.streams or name in self.dismissed_streams:
                raise ValueError(f"{name} has no active layer")
            self.dismissed_streams.add(name)
            entity = f"layer:{name}@v1"
        else:
            item = self._active_item(name)
            item.active = False
            entity = item.entity
        self.dismissal_reasons[name] = reason
        self.log.append("dismiss_layer", "journalist", invalidated=[entity],
                        data={"layer": name, "reason": reason})

    def _active_item(self, name: str) -> Item:
        item = self.items.get(name)
        if item is None or not item.active:
            raise ValueError(f"{name} is not an active clue or evidence item")
        return item

    # --- the AI reviewer ---------------------------------------------------------------

    def message_reviewer(self, text: str) -> None:
        """A free-text message from the journalist to the AI reviewer (a question, an
        observation, a correction). Logged in full: whatever it contains, including a hint
        about the location, reaches the reviewer only through the journalist."""
        text = text.strip()
        if not text:
            raise ValueError("empty message")
        n = sum(1 for m in self.messages if m["role"] == "journalist") + 1
        self.messages.append({"role": "journalist", "text": text})
        self.log.append("message_reviewer", "journalist",
                        generated=[{"id": f"message:{n}", "type": "message", "text": text}])
        self.db.save_head(self.case_id, self.log)

    # --- map and decision tree ------------------------------------------------------

    def active_layers(self) -> list[Layer]:
        streams = [layer for name, layer in self.streams.items()
                   if name not in self.dismissed_streams]
        return streams + [item.layer for item in self.items.values()
                          if item.active and item.layer is not None]

    def evaluate(self) -> dict:
        """Fuse the active layers, run the decision tree, log and store the outcome."""
        layers = self.active_layers()
        groups = {item.name: item.group for item in self.items.values()
                  if item.active and item.layer is not None}
        weights = shared_weights(groups)  # streams and ungrouped layers get 1
        self.surface = fuse(layers, self.world.cells, weights)
        parameters = {"id": f"plan:parameters@{p.parameter_hash()[:16]}",
                      "parameter_hash": p.parameter_hash()}
        layer_entities = [self._layer_entity(layer.name) for layer in layers]
        surface_id = f"surface:{self.log.count + 1}"
        self.log.append("fuse", "rule_code", used=layer_entities, plan=parameters,
                        generated=[{"id": surface_id, "type": "search_map",
                                    "weights": self.surface.weights,
                                    "cells_50": len(self.surface.region(p.INNER_REGION)),
                                    "cells_90": len(self.surface.region(p.OUTER_REGION))}])
        self._propose_candidates(layers, surface_id, parameters)

        restrictions =[item.restriction for item in self.items.values()
                        if item.active and item.restriction is not None]
        self.confirmed = confirmed_area(restrictions)
        self.result = evaluate(self.confirmed, restrictions, self.claim,
                               self.target, self.world.country_shapes, self.stopped)
        record = outcome_record(self.result, self.claim, self.surface, layers, self.world.cells,
                                self._stream_country("plonk"), self._stream_country("globe"))
        evidence_used = [self.items[r.name].entity for r in restrictions]
        self.log.append("evaluate_tree", "rule_code", plan=parameters,
                        used=evidence_used + ["claim@v1", surface_id],
                        generated=[{"id": f"outcome:{self.log.count + 1}", "type": "outcome",
                                    **record}])
        self.db.save_outcome(self.case_id, record["tree"])
        self.db.save_head(self.case_id, self.log)
        return record

    def _propose_candidates(self, layers: list[Layer], surface_id: str, parameters: dict) -> None:
        """The top candidate areas of the new search map and their check requests, logged."""
        self.candidates = find_candidates(self.surface, self.world.places,
                                          self.world.cell_countries, layers)
        names = {iso: record["name"] for iso, record in self.world.tables.countries.items()}
        self.check_requests = [check_request(c, self.world.tools, names) for c in self.candidates]
        shown = [{"rank": c.rank, "label": c.label, "peak": c.peak, "cells": c.cells,
                  "countries": c.countries, "point": list(c.point),
                  "place_geonameid": c.place.geonameid if c.place else None,
                  "check_request": r.text, "tools": [t.id for t in r.tools]}
                 for c, r in zip(self.candidates, self.check_requests)]
        self.log.append("propose_candidates", "rule_code", used=[surface_id], plan=parameters,
                        generated=[{"id": f"candidates:{self.log.count + 1}",
                                    "type": "candidate_areas", "shown": shown}])

    def _layer_entity(self, name: str) -> str:
        return f"layer:{name}@v1" if name in self.streams else self.items[name].entity

    def _stream_country(self, name: str) -> str | None:
        return None if name in self.dismissed_streams else self.stream_countries.get(name)

    def stop(self) -> dict:
        """The journalist has nothing left to check (C4): evaluate once more as stopped."""
        self.stopped = True
        return self.evaluate()

    def close(self, final_location: str, final_claim: str | None,
              override_reason: str | None = None, override_note: str | None = None) -> None:
        """The journalist's final verdict; stored apart from the tool's outcome, with the
        database entry text made from it (cases/report.py)."""
        outcome = f"outcome:{self._last_outcome_seq()}"  # first: no verdict without an outcome
        text = entry_text(self, final_location, final_claim, override_reason, override_note)
        self.db.close(self.case_id, final_location, final_claim, override_reason, override_note,
                      entry_text=text)
        self.log.append("final_assessment", "journalist", used=[outcome],
                        generated=[{"id": "verdict", "type": "verdict",
                                    "location": final_location, "claim": final_claim,
                                    "override_reason": override_reason,
                                    "override_note": override_note, "entry_text": text}])
        self.db.save_head(self.case_id, self.log)

    def _last_outcome_seq(self) -> int:
        outcomes = [entity_id for entity_id in self.log.entities if entity_id.startswith("outcome:")]
        if not outcomes:
            raise ValueError("no outcome yet: evaluate before closing")
        return max(int(entity_id.split(":")[1]) for entity_id in outcomes)
