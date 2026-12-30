# Geo-LocalizationHITL

A human-in-the-loop (HITL) spatial decision support system (SDSS) that helps investigative and OSINT journalists find out where an image was taken and, when someone claims a location, whether that claim holds up.

Two independent AI models first predict a location from the image alone. Then the journalist and an AI reviewer narrow the search down together in a **location detection loop**: the AI interprets the results, points at evidence that may have been missed and suggests what to check; the journalist checks it with external tools and adds what they find as evidence; the search map is updated. A rule-based **decision tree** decides when the loop has reached an outcome. The journalist always gives the final verdict.

This is an MSc thesis project (GIMA). The goal is transparent, deterministic and defensible geolocation, not maximum benchmark accuracy.

## Research focus

The thesis studies two things: the independent AI streams and the location detection loop.

- **RQ3**: How accurate are PLONK and GLOBE, alone and together, and what does (dis)agreement between the two say about the result?
- **RQ4**: To what extent can the HITL system, including the location detection loop, narrow down where an image was taken?

The decision tree is not studied as such: it is a fixed set of hard rules that says when to leave the loop and with which outcome.

## User requirements

Nine user requirements (UR) from the literature and interviews with journalists. They are called UR, not RQ, to keep them apart from the research questions. Not every UR has to be met.

- **UR1 Human control**: the human keeps the final judgement; all outputs can be overridden or ignored.
- **UR2 Human-first, AI-second**: users form their own assessment before AI output is shown; AI supports where it adds most value (visual cues, multilingual search, narrowing the search area) and does not push users towards a verdict.
- **UR3 Transparency**: conclusions point to the specific visual evidence in the image; the whole process (sources, steps, reasoning, models) is documented in an audit trail a human can defend and reproduce.
- **UR4 Verification sufficiency**: corroboration through multiple independent features or streams; uncertainty is explained; inconclusive outcomes are accepted.
- **UR5 Reliability**: limitations are named (coverage gaps, training data, a location match doesn't prove authenticity). Out of scope for this thesis.
- **UR6 Fit & protection**: local or controlled processing; sensitive information is never shared with third parties.
- **UR7 Fit & protection**: fast, low-cost, usable without AI expertise, concise output.
- **UR8 Geolocation-specific**: as spatially precise as possible, otherwise state the spatial uncertainty.
- **UR9 Geolocation-specific**: user-provided context (claim, source, surrounding information) can be incorporated.

UR2 is met only partly: the AI reviewer comments on the results before the journalist chooses what to check. This is limited by design: its output is shown as unverified hints, only evidence the journalist adds or accepts counts, and outcomes come from code.

## How the system works

1. **Input.** An image, a target precision (how precisely the journalist needs the location, e.g. country / city / exact spot), optionally a claimed location (and a claimed time), and free-text context (source, story). The context is stored for the audit trail; the journalist may choose to give it to the AI reviewer as an extra source, but no other component uses it.
2. **AI streams.** PLONK and GLOBE each predict a location from the image alone, on local hardware. Each prediction becomes an evidence layer; fusing these independent layers gives the first search map.
3. **Location detection loop.** Repeated until the decision tree reaches an outcome or the journalist stops:
   - The SDSS presents the evidence layers, the fused search map, the model outputs, the top candidate areas and fixed check requests for those candidates.
   - The **AI reviewer** looks at all of this together with the image: it summarises what is known so far, points out evidence the first GLOBE output may have overlooked, passes on the check requests and suggests next steps (e.g. an area to check and a tool to check it with). Its output is an unverified hint.
   - The journalist chooses what to check: which area, with which tool. They can follow, change or ignore the AI's suggestions, and can send the reviewer free-text messages (a question, an observation, a correction) that it may act on in its next answer.
   - The journalist checks in external tools (Street View, satellite imagery, …) or in the image itself and adds what they find as human evidence. New evidence becomes a new layer, the search map is fused again and the decision tree runs.
4. **Exit.** The decision tree reaches an outcome, or the journalist stops (*Inconclusive* with a reason). The tool then shows the confirmed area, the size of the 50% and 90% regions in km², the countries in the 90% region and the areas checked or ruled out.
5. **Final verdict.** The outcome has two parts: a location conclusion (always) and a claim verdict (only with a claim). A template turns them, with the reason and the evidence used, into the database entry text (e.g. "Located: Kathmandu, confirmed via Street View. The claim of Kyiv is Contradicted: Devanagari script and a strong location match."). The journalist makes the final assessment; the tool's outcome and the journalist's verdict are stored separately, and overriding the tool requires a reason (fixed list + note). The case goes into the case database, and every step is in the audit trail.

The human has impact at every turn of the loop: choosing what to check, adding, correcting or dismissing evidence, following or ignoring AI suggestions, stopping, and the final verdict. The AI gives the broad prior (where to start looking) and points at cues; the human gives the precise local evidence the AI can't.

## Decision tree

The decision tree decides when the loop has reached an outcome. It runs every time evidence is added, dismissed or corrected. The rules are checked in order:

- **C1 – Is confirmed evidence conflicting?** Yes → resolve the conflict: back to the loop. No → C2.
- **C2 – Verification: how does the confirmed area relate to the claim?**
  - Within → **Supported**: the confirmed area lies within the claim.
  - Outside → **Contradicted**: the confirmed area lies outside the claim.
  - Possibly, or no claim → C3.
- **C3 – Detection: is the image located as precisely as the journalist needs?** Yes → **Located**: the target precision is reached. No → C4.
- **C4 – Anything left to check?** The journalist decides. Yes → back to the loop. No, or the journalist stops → **Inconclusive**, with a reason:
  - *Insufficient*: nothing confirmed yet.
  - *Consistent*: the confirmed area overlaps the claim (or lies within the near-claim margin).
  - *Imprecise*: something is confirmed, but not as precisely as the target (and the claim, if any, is decided or absent). The database entry then states the precision that was reached.
  - *Conflicting*: C1 is still unresolved.

Definitions:

- **Confirmed evidence**: the human evidence the journalist has added or accepted (see [Evidence](#evidence)). The AI layers and AI suggestions the journalist has not accepted are never confirmed evidence.
- **Confirmed area**: the area where all confirmed evidence overlaps, as exact geometry: in the countries compatible with every clue (weak countries count as compatible), inside every strong location match, outside every strong ruled-out area. Weak and moderate external evidence, and supporting regions of any strength ("probably somewhere in here"), only shape the search map: the confirmed area is a hard cut-off, so evidence the journalist is unsure about doesn't make it smaller. Place-name clues stay a factor layer and don't confirm an area, because signs mislead ("London Road" in Leeds).
- **C1** applies when the confirmed area is empty: the confirmed evidence cannot all be true.
- **C2** compares the confirmed area with the claim area: *Within* if it lies inside the claim area, *Outside* if it doesn't touch the claim area plus the near-claim margin (20 km), *Possibly* otherwise. A match just outside the claim radius is therefore Possibly, not Contradicted. The margin applies only to point and place claims, whose edge is a chosen radius; region and country claims have real borders, so there *Outside* means no area in common (evidence in a neighbouring country contradicts a country claim, even though the two touch).
- **C3** compares the confirmed area with the target precision set at the start. Levels: *country* (the confirmed area lies within one country), *region* / *city* / *exact spot* (its largest distance across is at most 200 / 25 / 1 km). Size doesn't work at country level: Russia and Luxembourg are both one country.

The outcome has two parts, the location conclusion and the claim verdict. When C2 decides the claim, the loop can still go on to locate the image. When C2 = Possibly and C3 = Yes, the claim is no longer just "possibly": the located area is compared with the claim again, so *Located* also gives a claim verdict: a located area is small, so a point inside it decides (inside the claim area → Supported, beyond the near-claim margin → Contradicted, else it stays Possibly).

Principles:

- Only confirmed evidence decides. The AI streams and the AI reviewer shape the search map and the suggestions, never the outcome; verdicts come from code, never from a language model.
- Disproving is easier than proving: one hard fact can put the confirmed area outside the claim, while support needs the confirmed area to lie within it.
- The claim never enters the search map; it is only compared with the confirmed area in C2. Detection and verification use the same map, and the claim cannot steer the search.
- *Inconclusive* is a valid outcome.

Attached to every outcome as information, never decisive: the claim's position on the search map (inside the 50% region / inside the 90% region / outside) and stream agreement at the claim (both / one / neither of PLONK and GLOBE predict the claimed country; the same country agreement RQ3 analyses. A stream's own 90% region can't be used: its ~41,000 cells at the minimum value hold most of its total, so that region is nearly the whole world). Every outcome stores its reason, the rule that applied, the evidence used, these information fields, the layer values at the claim and the parameter hash.

## AI models

### AI streams

Both streams see only the image, never the claim or the context. Their code is frozen (git tag `streams_frozen`): on the 50 pilot images, GLOBE's outputs on an A40 were byte-identical to the pilot run (50/50), while on an L40 the country differed for 9 of 50. Changes to `streams/` must be justified and logged.

- **Stream 1 – PLONK** (Dufour et al., 2024), checkpoint `PLONK_YFCC`: 1,000 sampled locations per image (cfg 2, fixed seed, ~5 s per image on an A40; 10,000 samples took ~53 s), cached. The SDSS turns the samples into a density per H3 cell. The YFCC checkpoint is used rather than OSV_5M because the OSV_5M checkpoint's encoder (StreetCLIP) is CC BY-NC, and because it is in-domain on the OSV-5M benchmark, which would be unfair against GLOBE.
- **Stream 2 – GLOBE** (Li et al., 2025), `GLOBE-Qwen2.5VL-7B` with its original prompt (as trained): reasoning text and a country/city prediction. No structured clues (see the pilot below).

GLOBE's output, parsed from its `<think>` / `<answer>` text (the country name is converted to ISO-2 in code via GeoNames countryInfo):

```json
{"reasoning": "...", "prediction": {"country": "GR", "city": "Thessaloniki"}}
```

**Running the models.** BF16 via `vllm serve` on the UT-ITC HPC (batch jobs, outputs cached), always on A40 GPUs, because an A40 and an L40 gave different answers for the same images; the GPU type is logged per result. GLOBE settings: `prompts/globe_original_v1.txt`, temperature 0, seed 0, prefix caching off (needed for identical repeated outputs), max_pixels ≈ 1 MP, max_tokens 2048. The client is model-agnostic (any local OpenAI-compatible endpoint). A 4-bit GGUF via llama.cpp is an option for an in-class demo, not for the evaluation.

**GLOBE pilot** (50 OSV-5M images, one per country; code at git tag `globe-pilot`):

- Country correct: 36% with the original prompt vs 34% with a JSON-schema prompt; most errors are neighbouring countries.
- With the JSON-schema prompt and guided decoding the JSON was 100% valid, but the clues were mostly unusable: many "null" placeholder clues, driving_side always LEFT, country_name and phone_code mostly invented. Boxes landed on real objects but often on the wrong part.
- Consequence: stream 2 uses only GLOBE's reasoning and country/city. Self-hosting (a hard constraint) means a small model, so the human is a necessary part of the system, not an add-on.

### AI reviewer

The AI model inside the loop. It never decides.

- **Task** (the gist of its prompt): point out any evidence the first GLOBE output may have overlooked, summarise everything known so far, and suggest possible next steps for the journalist, passing on the fixed check requests from the top candidates. Suggestions are free-form, not limited to the clue types.
- **Input**: the image plus a text summary of the model outputs, the candidates, the check requests and the evidence so far. Never the claim. The context only if the journalist chooses to provide it, as an extra source; that choice is logged. The journalist's free-text messages to the reviewer, each logged; whatever they contain (including a hint about the location) reaches the reviewer only through the journalist.
- **Output**: fixed sections: what is known so far; what may have been overlooked; suggested evidence items; the next check; its current best guess. The best guess is shown as a hint only and never fused: the reviewer sees the search map, so fusing its guess would count the same information twice and make the map depend on a language model.
- **Suggested evidence items**: each item has a type (location match / area ruled out / supporting region), a place, region or country name, a strength (default weak; the reviewer never suggests strong, only the journalist can set that), the visible feature it rests on, and a check that would confirm it. This is how the reviewer moves candidates: e.g. the journalist rules out Munich on architecture, the reviewer suggests ruling out Bavaria and Baden-Württemberg (weak) because that architecture is typical for both, and once accepted Stuttgart drops on the map too. The reviewer never reorders candidates itself.
- **Suggested area**: the reviewer names the area it suggests to check on an explicit line ("Area to check: {place}, {country}"); it may lie outside the top candidates. Names are resolved locally with the same resolver as the claim (GeoNames places, Natural Earth regions and countries), so suggestions can be shown on the map and evaluated (distance to the truth and to a claim). A suggested area can be turned into a supporting region by the journalist. A name that cannot be resolved is logged as "no area".
- **From suggestion to evidence**: a suggestion counts only when the journalist accepts it (possibly edited, e.g. a different strength). It then becomes human evidence like any other, logged as "suggested by the AI reviewer, accepted by the journalist". Requiring the visible feature and a check per item is a guard against invented clues and automation bias.
- **In the evaluation**: the simulated journalist of RQ4 follows the reviewer's suggested area for each check (with a fallback to the highest-scoring cell), and RQ4 measures what it adds, how often it just follows a stream, and whether a claim shared as context pulls its suggestions (rq4_protocol.md). How journalists use it is described qualitatively in the user evaluation.
- **Model**: an open-weight vision-language model with an open-source licence and its own review prompt (versioned in `prompts/`); not GLOBE, whose fine-tuning targets location prediction rather than following a structured review prompt. A model not built on Qwen2.5-VL would also be more independent of GLOBE. Chosen: **Gemma 4 12B-it** (Apache 2.0, BF16 on one A40, not built on Qwen), mainly for its instruction following (IFEval 97 against 77 for Ministral 3 14B, the fallback). Smoke test on 5 validation images (`pilot/reviewer_smoke.py`, prompt `reviewer_v1`): 3 runs per image gave identical answers, all sections in order, never "strong", always an "Area to check" line, 10–15 s per answer; what it describes is nearly always visible in the image. Seen problems for the next prompt version: area names that cannot be resolved (macro-regions such as "Maghreb", two names in one line), suggested items that repeat where a model points instead of resting on a visible feature, a best guess that follows PLONK's sample count, and mentioning a person's clothing.
- **Settings**: fixed (temperature 0, seed 0), on an A40, model version and prompt hash logged with every call.
- **Where it runs**: the streams run as HPC batch jobs, but the loop needs answers within a session. For demos and the journalist sessions the reviewer and both streams (for new images) run on rented GPUs at NETWAYS (Nuremberg, OpenStack): two A40 servers, one for the reviewer and one for the streams, as one A40 cannot hold all three models (or all three on one RTX PRO 6000 with 96 GB, the role `all`; for a demo only, all three on one A40 with Gemma's weights in 8 bits, the role `all-a40`, as 8-bit answers can differ from the evaluation's 16-bit ones). Same software versions and model commits as on the HPC, but another GPU type, so answers there can differ from the evaluation; every result logs its GPU. The server is set up from scratch per session (`jobs/rented_gpu_setup.sh`, `jobs/rented_gpu_serve.sh`). The app runs on the laptop and reaches the server only through an SSH tunnel, so the reviewer's endpoint stays a local address (`http://127.0.0.1`) and the image travels encrypted inside the tunnel.
- **Risk**: the pilot showed that GLOBE invents structured clues, and AI-suggested evidence invites automation bias. Suggestions are shown as unverified hints, and the evaluation should measure how often they are right.

## Evidence

Besides the two AI layers, all evidence is human evidence: what the journalist finds in the image or in external tools, entered by them or accepted from the AI reviewer. Every piece of evidence becomes a layer on the search map (see [SDSS](#sdss)).

### Clues from the image

Clues the journalist reads in the image (script, phone numbers, …) are one kind of human evidence. They are entered from a fixed list, optionally with a box on the image:

```json
{"id": 1, "object_id": "a", "type": "script", "value": "GREEK", "text": "ΦΑΡΜΑΚΕΙΟ", "box": null}
```

- `type`: script | driving_side | phone_code | country_name | place_name; each type maps to a lookup table.
- `object_id` groups clues from the same object (one sign, one shop); they share weight.
- `box` is optional: a region marked on the image, for the audit trail only.
- A corrected clue is a new version with a logged reason; the old version stays in the audit trail.

Clues are matched against local lookup tables, giving a constraint layer per country; place names give a factor layer from GeoNames cities500. Only clues the journalist has entered or accepted go to the lookups.

### Lookup tables

GeoINT tables (by marouane53, mostly from Geo-Sleuth), GeoNames and Natural Earth, all stored locally:

| Table | Use | Layer type |
|---|---|---|
| `driving_side.json` (side + year switched) | driving side clue | constraint |
| `text_signals.json` (countries, weak_countries per script) | script clue | constraint |
| `calling_codes.json` | phone code clue | constraint (identifying) |
| `country_names.json` | country name on a sign | constraint (identifying) |
| `countries.json` | master list, ISO-2 join key | – |
| GeoNames cities500 | place-name clue, geocoding the claim, GLOBE's city | factor |
| Natural Earth 1:50m admin 0 | country polygons (join on `ISO_A2_EH`, not `ISO_A2`; overseas territories that Natural Earth merges into their parent, such as French Guiana into France, get the cities500 majority code of their polygon, if that code has no polygon of its own) | – |
| Natural Earth 1:10m admin 1 | region polygons for region-scale claims and the reviewer's areas (only the 1:10m set covers every country); where admin-1 is finer than the regions people name (Italian provinces, English counties), the provinces of one `region` field are merged into one more region ("Sicily") | – |

Lookups work at country scale only. City-scale evidence comes from GLOBE's city, PLONK, a cities500 match or human evidence.

Out of scope (the journalist does these via external evidence; future work): EXIF, sun position, brands, land cover, OSM queries, DEM, licence plates, satellite comparison. A climate/land-cover layer (Köppen-Geiger) for images without text is future work.

### Evidence from external tools

The journalist adds evidence from tools the system can't reach (Google Earth, Street View, …) via a form:

- type: location match / area ruled out / supporting region
- geometry drawn on the map
- source tool
- strength: weak / moderate / strong
- note

A location match can also come from the image itself (source "image"), e.g. London buses + 020 phone numbers + a shop sign → a strong match on London. The journalist judges when image evidence is strong enough.

The form and the check requests show links to tools journalists use (e.g. Google Street View / Earth, Bing Maps, Mapillary, OpenStreetMap, Copernicus Browser, SunCalc, PeakVisor), kept in a small data file, with the tools that fit each check request. Links open the tool without the claim or the image in the URL: the journalist decides what to look up (a "copy claim coordinates" button is fine), so nothing is sent automatically.

### Dismissing evidence

The journalist can dismiss any layer (PLONK, GLOBE, a clue, an external evidence item) at any point, with a reason. The search map is fused again without it and the decision tree re-runs. The dismissal is logged and the layer stays in the audit trail with status "dismissed". Hiding a layer on the map is only viewing: it changes nothing and is not logged.

## SDSS

**Grid.** H3 (local library, no API), one resolution for the whole world: res 3 (~41,000 cells, ~110 km across; res 4 to be tested on validation). One resolution because mixed resolutions make fusion and the 50% / 90% regions unfair between cell sizes. A cell can belong to several countries (border cells); every country gets at least the cell it lies in. Distances around the claim (claim radius, near-claim margin) are exact distances in km, not finer cells. Below cell size, precision comes from exact geometry, not from finer cells: the confirmed area and the evidence shapes are exact, and the map draws them as outlines on top of the cells when zoomed in. Finer cells for the AI layers would show a precision PLONK and GLOBE do not have.

**Layer values.** Factors are divided by their maximum (best cell = 1). Every layer has a minimum value, so no single layer makes a cell impossible:

- Clue layers: minimum 0.05 (one clue can make a cell at most 20× less likely). Constraints: 1 = compatible, 0.05 = incompatible, weak_countries = 0.5. A clue without a lookup match is left out (neutral), never scored 0.
- AI layers (PLONK; GLOBE's rest of the world): minimum 0.005, much lower than for clues because it applies to ~40,000 cells at once: with 0.05, the cells where the AI sees nothing held 80–90% of the fused total and every region became the whole world. Tuned on validation together with the PLONK bandwidth and the GLOBE decay, for calibration first and then the smallest 90% region (rq3_protocol.md, section 1): the 50% / 90% regions contain the truth in 46% / 85% of the validation images.
- PLONK layer: a Gaussian kernel density over the samples at every cell centre (bandwidth 750 km, great-circle distance), divided by the maximum. The bandwidth is much wider than a cell because an image's samples often lie close together but far from the truth; a cell next to a cluster scores high too, and the result does not depend on where cell borders fall.
- GLOBE layer: the cell with the predicted city (cities500, searched within the predicted country) = 1, rest of the predicted country = 0.5; outside it the value falls with distance d to the predicted country (Tobler's first law; the pilot's errors were mostly nearby countries): 0.5 · exp(−d / 1,000 km), down to the 0.005 minimum. A country across a narrow sea thus scores higher than the far side of a large neighbour. City not found → country part only.
- Land layer: land = 1, sea = 0.05 (land: the cell overlaps a country or holds a cities500 place). Photos are taken on land, but the wide PLONK kernel also spreads over open water: without this layer the sea held on average 39% of the map. It is background knowledge, the same for every image, so it is in every search map but is not shown as a source and cannot be dismissed. Not 0, so a photo from a ship stays possible; the confirmed area does not use it.
- External evidence (asymmetric, so a shape small compared with a cell never pushes the true location down): location match / supporting region: every cell the drawn shape touches = 1, all other cells = 0.5 / 0.2 / 0.05 for weak / moderate / strong (a Street View point covers almost none of its cell, yet that cell is where it points). Area ruled out: a cell gets 0.5 / 0.2 / 0.05 to the power f, with f the fraction of the cell the shape covers (ruling out one town barely changes its cell; the power equals giving the layer weight f there); untouched cells = 1. A point is drawn as a circle with a radius the journalist gives.

**Weights.** Every independent source has weight 1 (PLONK, GLOBE, the land layer, each clue object, each external evidence item); clues from the same object share their weight (1 / number of clues). Weights only affect the search map (regions, candidates); outcomes never depend on chosen weights.

**Fusion.** Log-linear pooling (Genest & Zidek, 1986): S(c) = Σ wᵢ · log Lᵢ(c), p(c) = exp S(c) / Σ exp S.

**Candidate areas.** Built around peaks of the search map (`sdss/candidates.py`): the most likely land cell of the 50% region plus its neighbouring region cells on land (at most 7 cells, ~330 km across), then the next most likely land cell that neither lies in nor touches an earlier candidate, and so on. Sea is skipped (only used if the region holds no land at all): the land layer makes it unlikely, but some can stay in the region, and there is nothing to check there. Leaving out PLONK's samples at sea would not help: the median image has none, the values at sea come from the kernel. Whole groups of touching cells were not used: on 15 of 25 validation images one group held nearly all of the 50% region (200–800 cells, a country or more), which cannot be checked. A candidate is named after the largest cities500 place in its peak cell (else in its area): the largest place in the whole area can lie ~165 km away, in another country. The top 3 are shown per round; the full ranking stays available. Per candidate the journalist can copy the coordinates of that place (a start point for Street View) and save the area's outline as KML (for Google Earth); tool links open the tool's start page only, never with coordinates in the URL. Per candidate the interface says which streams point there: PLONK if at least 5% of its samples lie in the area, GLOBE if the peak cell lies in its predicted country. Each candidate gets a fixed check request (`sdss/checks.py`) with the fitting tools from `data/tools.json`.

**Display: no percentages.** Journalists distrust probabilities ("based on what?"), and the fused values are not calibrated probabilities (they depend on minimum values and weights). The map shows 5 colour classes from the cumulative levels (cells holding the top 10% / 25% / 50% / 75% / 90%; the rest uncoloured), with the legend "less likely → more likely"; the 50% and 90% outlines are class boundaries. Candidates are shown as a ranking, explained per source (which layer points where). The interface says "search map" and "most likely areas", not "probability". Internally the maths stays probabilistic, and the evaluation reports calibration.

**Claim area.** A claim is a point, a place, a region or a country, resolved locally:

- Point → the point + claim radius.
- Place → a cities500 match + claim radius (several matches: the journalist picks one, logged).
- Region (an oblast, province, state) → its Natural Earth admin-1 polygon (several matches: the journalist picks one, logged).
- Country → its Natural Earth admin-0 polygon.

The claimed country is the country of the place or region, or the country the point lies in.

**Claimed time.** Only logged for the human; no component uses it.

### Parameters

All parameters live in `sdss/parameters.py`; its hash is logged with every outcome. Within a layer only ratios matter. The three AI-layer values (minimum, GLOBE decay, PLONK bandwidth) are tuned on validation; the others are start values. Tune on validation only and fix all of them before the test run.

| Parameter | Value |
|---|---|
| Regions (search map, candidates, claim position) | 50% / 90% |
| Candidate area: ring of neighbours around a peak / candidates shown per round | 1 / 3 |
| Claim radius (point, place) | 20 km |
| Near-claim margin (C2) | 20 km beyond the claim area |
| Minimum value, clue layers | 0.05 |
| Minimum value, AI layers (PLONK, GLOBE far from its country) | 0.005 |
| Weak countries | 0.5 |
| Land layer: sea | 0.05 |
| GLOBE rest of country | 0.5 |
| GLOBE distance decay (outside the predicted country) | 1,000 km |
| PLONK kernel bandwidth | 750 km |
| External evidence outside (match) / inside (ruled out) | 0.5 / 0.2 / 0.05 for weak / moderate / strong |
| Target precision (C3): region / city / exact spot | 200 / 25 / 1 km across |

The parameter hash is computed from the values, not the file, so comments and line endings don't change it.

## Audit trail and cases

Every step is logged following W3C PROV:

- Entities: image, clue versions, layers, AI reviewer outputs, outcomes and verdicts.
- Activities: create_case, plonk_run, globe_run, enter_claim (incl. target precision), ai_review (incl. whether the context was provided), message_reviewer (the journalist's free text), accept_suggestion, enter_clue, lookup, add_evidence, correct_evidence (a clue or external evidence item, with a reason), dismiss_layer, fuse, propose_candidates (which candidates were shown, which one was checked), evaluate_tree, final_assessment (incl. override reason).
- Agents: journalist (prov:Person); PLONK, GLOBE, AI reviewer, rule code (prov:SoftwareAgent). The prompt or parameter set an agent followed is its plan (`hadPlan`), identified by its hash.
- Relations: used, wasGeneratedBy, wasAssociatedWith, wasDerivedFrom (prov:Revision for a corrected version), wasAttributedTo (an accepted reviewer suggestion: done by the journalist, attributed to the AI reviewer), wasInvalidatedBy (a dismissal).

Per case, `events.jsonl` is append-only: one event per line, each with the hash of the previous line (a hash chain). Changing, removing or swapping a line breaks the chain from that line on; lines cut off at the end are caught by the event count and last hash stored in the case database. Entity ids carry their version (`clue:3@v2`), and the log refuses to generate an id that already exists. Nothing is overwritten: a corrected clue is a new version with `wasDerivedFrom` the old one; dismissed evidence is invalidated (`wasInvalidatedBy`) and stays in the trail with status "dismissed", and the log refuses to use it again. Model versions, prompt hashes, lookup-table hashes and the parameter set are logged, so a case can be re-run with the same outcome.

Case database: local SQLite (`cases/database.py`), one row per case: id, target precision, claim (kind, label, one point for the map; empty without a claim), status (open / outcome / closed), the tool's outcome (location, claim verdict, reason), the journalist's final verdict (same two parts; an override reason when it differs), timestamps, the path to the JSONL and the log's head (event count, last hash). The map view reads it; the JSONL is the source of truth.

PROV compliance: `audit/prov.py` exports a case as a PROV-JSON document and checks it against the PROV-CONSTRAINTS rules that apply (typing, uniqueness of generation and invalidation, event ordering, no derivation cycles). The tests also read the export with the independent `prov` package and write it as PROV-N.

## Hard constraints

- **Sensitive content stays local.** Image, clues, claim, context, all AI inference and the audit trail run on the user's machine or a controlled self-hosted environment (newsroom GPU, university HPC, a rented GPU at an EU cloud provider). No AI APIs, no reverse image search; nothing derived from the image leaves.
- **Local endpoints only.** GLOBE's README uses the `openai` client: that client must only ever point at the local vLLM / llama.cpp endpoint, never at an external API. The same holds for the AI reviewer.
- **Allowed online:** basemap/satellite tiles and geocoding of place names. Log every outbound call (what, where, when).
- **Open source:** open-source dependencies and open-weight models only. Ask before adding a dependency. Prefer MIT/BSD/Apache.
- **Deterministic:** outcomes come from code, never from a language model. Inference uses fixed seeds and settings.
- **The human has the final say:** the tool never finalises a verdict; all AI output can be overridden or ignored. *Inconclusive* is a valid outcome.
- **Traceable:** every outcome links back to its evidence via the audit trail.
- **Sensitive data stays out of the repo:** case images, claims, sources and the case database live outside the repo (path in `config.local.toml`, gitignored). Tests use public or synthetic data only.

## Evaluation

Fixed in three protocols under `eval/`:

- [sampling_protocol.md](eval/sampling_protocol.md): random from the OSV-5M test split, screened in a fixed random order until 150 images with a narrowing or identifying clue are accepted (25 per continent, at most 5 per country). The streams are evaluated on all screened images (RQ3), the loop on the accepted ones (RQ4), and every stream-vs-loop comparison is made on the same images. Validation: the 50 GLOBE pilot images plus 100 random images, never in the test set.
- [rq3_protocol.md](eval/rq3_protocol.md): PLONK, GLOBE and fused on point accuracy, calibration and size of the 50% / 90% regions, truth-cell rank, what PLONK–GLOBE (dis)agreement says, and whether the image selection changes stream performance; on the screened set and the accepted subset; median distance error as primary measure, omnibus tests (Friedman, Cochran's Q) before paired tests, all images of a set together as headline, bootstrap intervals. The main comparison is fused against the raw predictions as their authors intended (PLONK's first sample, GLOBE's city). The fused point is the finest prediction inside the top fused cell (GLOBE's city, else the mean PLONK sample there), not the cell centre; ties under complete disagreement go to GLOBE (better on IM2GPS3K in its paper). PLONK's point by the same top-cell rule is a secondary analysis that separates what its 1,000 samples add from what GLOBE adds.
- [rq4_protocol.md](eval/rq4_protocol.md): a simulated journalist on the accepted images (annotated clues, then perfect checks of one grid cell each, at most 5, chosen by the AI reviewer or by the ranking of the surface), in four runs per image (without reviewer; with reviewer and no claim, the true claim or the false claim as context). Main measure: checks until found across streams → clues → reviewer; claim verdicts as a confusion matrix with the false-support rate; reviewer bias. No human participants: how journalists use the tool is a qualitative showcase in the user evaluation.
- Tune on validation only; fix all parameters before the single test run. Anything about claims is written down before any tuning on validation.
- Run the AI streams once per image and cache the outputs; evaluation variants only re-run fusion and the decision tree.
- OSV-5M's `drive_side` column is unreliable (GB and UY both 0); use `driving_side.json` instead.
- Stream agreement at the claim (country agreement) is only information: validate what it is worth (RQ3 §5) before the interface shows it to journalists.
- Limitation to report: OSV-5M images are low-resolution dashcam photos with little text, unlike most images journalists verify.

## Status

- Done: AI streams (frozen), lookup tables and clue lookups, SDSS grid, layers (PLONK, GLOBE, clues), fusion, map view, benchmark sampling, screening and annotation tools (`eval/`), claim area (`sdss/claim.py`), external-evidence schema and layer (`clues/evidence.py`, `sdss/layers.py`), confirmed area (`sdss/confirmed.py`), decision tree and outcome record (`sdss/decision_tree.py`, `sdss/outcome.py`), audit event log and PROV export (`audit/`), case database and the case session that links all parts from the command line (`cases/`, run with `uv run python -m cases.run_case CASE.json`), candidate areas with KML export and check requests (`sdss/candidates.py`, `sdss/checks.py`, `data/tools.json`; proposed and logged on every evaluation), the AI reviewer's input summary (`reviewer/summary.py`; never the claim), the database entry text and exit summary (`cases/report.py`; the entry is stored on close), a first interface (`app/main.py`, run with `uv run streamlit run app/main.py`; with a case list and an audit-trail view per case), the AI reviewer round (`reviewer/client.py` call to a local endpoint configured in `config.local.toml`, `reviewer/parse.py` sections and suggested items, `reviewer/areas.py` names resolved with the claim resolver, `reviewer/review.py` one logged round; accepted suggestions become evidence attributed to the reviewer), and the stream source (`cases/streams.py`: cached results by image hash; a new image runs live on the rented GPU over SSH, `cases/remote_stream.py`, into a folder of its own that the evaluation never reads). Reviewer model: Gemma 4 12B (smoke test passed, `pilot/reviewer_smoke.py`).
- Next: settle the open decisions below, then build one component at a time.
- Build order: pipeline end to end from the command line → evaluation → interface last.
- The tool must be ready in early January 2027, for the journalist sessions in mid-January.

## Open decisions

Don't decide these alone; propose options.

**AI reviewer**

- Its prompt (next version after the smoke test), fixed on validation images with clues before the RQ4 test run.
- The rented GPU at NETWAYS is a proof of concept with test images only, so no data-processing agreement; the instance and its disk are deleted after each session day.

**Evaluation**

- Sensitivity analysis (minimum values, GLOBE country value, weight sharing on/off, external-evidence values): whether and how to report it.
- Evaluating the AI reviewer beyond RQ4 (suggestion accuracy outside the simulation, wrong observations from the journalist): later. What it adds to the search and its bias towards a shared claim are part of RQ4.

**Other**

- The search map after confirmed evidence: AI layers go down to 0.005 and human evidence only to 0.05, so when PLONK is wrong the many low-valued cells still hold most of the total and the 50% region stays large, even with a strong location match (pilot image 1019032148921333: a Kampala claim stayed inside the 50% region). Options: limit the search map to the confirmed area, or lower the value outside strong evidence. To settle with the tuning on validation.

- The fixed list of override reasons for the final verdict (proposal: other evidence, tool evidence wrong, precision insufficient, source context, other); until then any reason code is accepted.

- Interface details (keep simple, e.g. Streamlit + map; built last).

## Working with Claude Code

- I'm a student and want to understand every line and every structural choice. Prefer simple, readable code over clever code.
- Build one component at a time when asked; don't scaffold the whole structure at once. Prefer a simple working version over a complete one.
- Before changes across several files, explain the plan and wait for my go.
- When I ask how to do something, explain and give hints instead of editing files, unless I explicitly ask you to implement it.
- When you introduce a concept, library or pattern I may not know, explain it in 1–2 sentences.
- Comments explain why, not what.
- Challenge my design: if you see a better approach or a problem, say so before implementing.
- Don't commit or push unless asked.
- Keep this file a description of the current design that a visitor on GitHub can read: no dates or change history (git has that); keep the reason behind a choice when it helps.

## Commands

- Add a package: `uv add <package>` (dev tools: `uv add --dev <package>`). Never use `pip install`.
- Run code: `uv run python <script>`
- Run tests: `uv run pytest`

## Conventions

- Python 3.11 (pinned in `.python-version`). Type hints and short docstrings on public functions.
- Small modules with one responsibility.
- Lookups, fusion, decision-tree and evaluation code must have tests; they produce thesis results.
- Coordinates in WGS84 (EPSG:4326). Name variables `lat`/`lon` explicitly; when a tuple is needed, use (lon, lat) as in GeoJSON. Countries as ISO-2 codes everywhere.
- Code is MIT; third-party data keeps its own licence (GeoINT tables CC BY-SA 4.0 / MIT, GeoNames CC BY 4.0, Natural Earth public domain). Record every dependency, model and dataset in `THIRD_PARTY_NOTICES.md`.
- `prompts/` holds versioned prompt files; only edit them when asked.

## Layout

A proposal; update this section when it changes.

| Folder | Contents |
|---|---|
| `pilot/` | pilot scripts (throwaway; GLOBE pilot preserved under git tag `globe-pilot`) |
| `streams/` | `plonk.py`, `globe.py`, shared output format (frozen) |
| `reviewer/` | the AI reviewer: building its input summary, the call, splitting its output into suggestions |
| `clues/` | evidence schemas (clues, external evidence) and validation |
| `lookups/` | loading the tables, clue → constraint layer |
| `sdss/` | H3 grid, layers, fusion, candidate areas, decision tree, check requests |
| `audit/` | event log, hash chain, PROV mapping |
| `cases/` | case records and SQLite access |
| `app/` | interface |
| `eval/` | benchmark builder and evaluation runs |
| `data/` | preparation scripts and small tables with licence notes (large data gitignored) |
| `prompts/` | versioned prompt files |
| `jobs/` | SLURM scripts for the UT-ITC cluster; setup and start scripts for the rented GPU (`rented_gpu_*.sh`) |
| `tests/` | tests |
