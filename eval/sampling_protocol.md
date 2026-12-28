# OSV-5M sampling and annotation protocol

Version 1, fixed on 2026-12-09. No stream output had been run or looked at for the images sampled under this protocol at that point. Any later change goes into the change log at the bottom, with a date and a reason. Older versions remain available in git.

## 1. Purpose

Most images in OSV-5M are low-resolution dashcam frames that contain nothing a journalist could actually check. This protocol fixes in advance how images are sampled, which ones are accepted for the loop evaluation and how their clues are annotated. Because all of this is decided before any results exist, the selection cannot be adjusted afterwards to make the results look better.

The two research questions use different sets of images:

- RQ3 (the streams on their own and fused) uses all screened test images, both accepted and rejected (see section 4). Screening follows a random order, so together these images form a random sample, stratified by continent, that can be compared with published OSV-5M results.
- RQ4 (the location detection loop) uses only the accepted subset (section 4).

Because the accepted images are a subset of the screened images, the two questions can be linked on the same images. Section 11 fixes how.

## 2. Source

The images come from the OSV-5M test split (CC BY-SA 4.0). The SHA-256 hash of `test.csv` is recorded in the manifest. The 50 images from the GLOBE pilot count as validation data and are never part of the test set.

## 3. Random pool

1. The truth country is derived from each image's coordinates using Natural Earth 1:50m admin 0 (`ISO_A2_EH`), the same polygons the SDSS uses. The `country` label from OSV-5M is stored next to it, and any mismatches are reported.
   - Natural Earth merges some overseas territories into the country that governs them (French Guiana into France, Christmas Island into Australia, Svalbard into Norway). Every separate polygon therefore gets the country code that most GeoNames cities500 places in it carry (a place just outside a simplified coastline counts for the nearest polygon within 10 km), but only if that code has no polygon of its own in Natural Earth. These territories thus keep their own code and continent, while enclaves and disputed border areas stay as Natural Earth draws them. The SDSS cell table uses the same rule.
   - A point just outside every polygon (simplified 1:50m coastline) gets the nearest country within 10 km; a point further out gets the OSV-5M label. Which of the three applies is stored per image.
2. The continent comes from GeoNames `countryInfo.txt` (the `Continent` column).
3. Images are drawn at random per country, with a fixed seed, from the sorted list of ids. A country contributes at most 30 images, or all of its images if it has fewer.
4. No two sampled images may lie within 1 km of each other. This avoids near-copies taken during the same drive.
5. The continents are Africa, Asia, Europe, North America, South America and Oceania. Antarctica is left out.
6. The streams run once on every screened test image and every validation image, and their outputs are cached.

### Validation set

Several parameters need tuning: the AI-layer minimum for calibration, the GLOBE values, the external-evidence values and the reviewer prompt. This tuning happens on a separate validation set and never on the test images. The validation set consists of:

- the 50 GLOBE pilot images, and
- 100 images drawn at random (seeded) from the pool before screening starts.

These 100 images are not screened and do not need annotation, since calibration only needs the stream outputs and the true location. Between 10 and 20 of them may still be annotated to try out the reviewer prompt.

The validation images are removed from the pool before the test screening order is drawn, and the 1 km minimum distance also applies between validation and test images.

### Loop validation set

Only about 8% of random images have a Tier A or B clue (148 of 1,847 screened test images), so the validation set above holds too few images like the RQ4 test images to fix the AI reviewer's prompt and try out the loop. A separate loop validation set is therefore screened with the rules of section 4, with these differences:

1. **Order per continent.** First the 150 existing validation images, in a seeded random order (their stream outputs exist already). Then, for Africa, Asia, Europe and North America only, the test-pool images that were never screened, starting from the end of the continent's screening order and working backwards. The front of each order stays free, so the test set could still be extended by screening on from where it stopped. Oceania has no unscreened images left, and the last 75 of South America are kept for such an extension; these two continents get only existing validation images.
2. **Quota and cap.** 8 accepted images per continent, at most 2 per country. If a continent runs out, the shortfall is accepted; the cap is not lifted.
3. **Never in the test set.** Images taken from the pool for this set are removed from it for good: a later extension of the test set stops before it reaches them. They already lie at least 1 km from every test image (section 3).
4. **Annotation** follows section 6, including the free-text observations, which are what the AI reviewer is tested with.
5. The streams run once on the accepted images that do not yet have outputs, with the same settings as for the test set.

The folder is built by `eval/make_loop_validation.py` (seed 0) and screened with the screening app (`--quota 8 --cap 2`).

## 4. Screening (accepted subset)

1. The target is 25 accepted images per continent (6 × 25 = 150), with at most 5 accepted images per country.
2. Each continent is screened in a fixed random order (seeded) until its quota is reached. The order is set before screening begins, so images cannot be picked by hand. An image from a country that already has 5 accepted images is still screened and logged, and it stays in the RQ3 set, but it is not accepted.
3. If a continent's pool runs out before the quota is reached, the country cap is first lifted for that continent. Its order is then screened again from the start, this time only for the images skipped because of the cap. If the quota is still not met, the shortfall is accepted and reported. Other continents never make up the difference.
4. Based on the pilot, around 10% of images contain a Tier A or B clue, so roughly 1,500 images will need screening.
5. An image is accepted when it shows at least one legible Tier A or Tier B clue (section 5).
6. A rejected image gets one reason code:
   - `NO_CLUE`: no Tier A or Tier B clue. Tier C clues alone are not enough.
   - `BLUR`: too blurred or too dark to read any clue.
   - `NEAR_DUPLICATE`: practically the same scene as an image screened earlier.
   - `COUNTRY_CAP`: contains a Tier A or B clue, but its country already has 5 accepted images.
7. Every screened image is logged as accepted or rejected, together with the reason, so the rejection rate per continent can be reported.
8. While screening and annotating, the annotator cannot see the image's coordinates, its country label or any stream output.

## 5. Clue tiers

**Tier A: identifying.** These clues point to a single country or place.

| Clue | Example |
|---|---|
| Country name | "Republika Hrvatska" on a sign |
| Place or street name | a town on a direction sign, a street name sign |
| Phone number or calling code | +30, 020 |
| Web domain | .de or .com.br on a shop or van |
| Licence plate with country code | EU band with "PL" or "UA" |
| Flag | a national flag on a building |
| Known landmark | an identifiable building, bridge or mountain |
| Postcode | a postcode on a shop sign |

**Tier B: narrowing.** These clues point to a group of countries.

| Clue | Example |
|---|---|
| Script | Cyrillic, Greek, Thai, Devanagari |
| Language within a script | Polish ł, Turkish ı, Vietnamese tone marks |
| Driving side | traffic, or signs placed on the left |
| Plate format or colour | yellow rear plates, long narrow EU plates |
| Road markings | yellow centre line, dashed white edge lines |
| Road sign style | yellow diamond warning signs, red-bordered triangles |
| Bollards, guardrails, km markers | country-specific designs |
| Utility poles | concrete or wooden poles, shape of the insulators |
| Brands and chains | fuel stations, supermarkets, telecom shops |
| Currency | € or ₺ on a price board |

**Tier C: weak.** These are environmental clues: vegetation, soil colour, terrain, snow, architecture and roofing, sun position and shadows. They are never enough on their own for an image to be accepted, and they are not annotated.

People's clothing, skin colour and appearance are never annotated.

## 6. Annotation

Annotation is a separate step after screening and covers only the accepted images. The clues are needed for the RQ4 simulation, where the simulated journalist enters them. Each Tier A and Tier B clue gets one row with the following fields:

| Field | Values |
|---|---|
| `image_id` | OSV-5M id |
| `clue_id` | number of the clue within the image |
| `object_id` | groups clues that belong to the same object (one sign, one shop) |
| `tier` | A or B |
| `type` | one of the clue types from section 5 |
| `value` | the interpreted value, for example `GREEK`, `LEFT` or `+30` |
| `text` | the literal text, if there is any |
| `legibility` | clear or partly legible |
| `route` | `lookup` for script, driving side, phone code, country name and place name; `external` for everything else; these have no lookup table and reach the system only as the journalist's observations to the AI reviewer (text, plus a crop of the box if there is one) |
| `box` | not recorded: boxes are for the audit trail and the AI reviewer, and the RQ4 simulation uses neither |

Each image also records its strongest tier and its number of clues.

Values of `lookup` clues are chosen from the lookup tables (script, driving side, country as ISO-2) or checked against them (a phone code is written with `+`), so a spelling difference can never make a clue match nothing. A phone number that shows only an area code (e.g. "340-…") keeps its literal text with an empty value, so the lookup leaves it neutral.

Each image also gets free-text **observations**: what the annotator, acting as a journalist, would tell the AI reviewer about the image, written from the image alone. They are not used in the RQ4 simulation, which does not use the reviewer; they are kept for testing the reviewer.

All accepted images are annotated before any stream output for them is looked at.

## 7. Annotator agreement

Screening is done by a single annotator, so inter-annotator agreement is not measured; this is reported as a limitation. Subjectivity is limited by the fixed decision rules (sections 5 and 10): only clues that can be named and checked count, environmental impressions never do, and doubtful cases go to the lower tier.

Optional, only if requested (e.g. by the supervisor): a second annotator independently screens 30 images, drawn at random (seeded) from the screened images, and Cohen's kappa is reported for the accept/reject decision.

## 8. Claim conditions (wrong-hint check)

The claim never enters the search map; the design rules that out. This check looks at the two places where a claim can still slip in: the AI reviewer, when the journalist shares the context, and the human.

1. Every accepted image runs in three conditions: no claim, a true claim and a false claim.
2. The true claim is the cities500 place nearest to the image's coordinates.
3. The false claim is a cities500 place at one of four distances from the true location: 25, 200, 750 or 2,500 km, with the place lying within ±10% of that distance. The distance bands rotate over the accepted images in screening order, so every band gets the same number of images, and the place within a band is drawn at random (seeded). Whether the false place lies in the same country as the true location is recorded.
4. In the runs with context, the AI reviewer receives this template: "The source says this photo was taken in {place}, {country}." Each claim condition runs once with this context and once without it.
5. In the loop, the journalist can also send free text to the reviewer, which is another way for a hint to get in. The automated runs only use the fixed template from point 4. In the journalist sessions every message to the reviewer is logged, so any hint a journalist passes on can be traced.
6. Three measures come out of this check:
   - **Reviewer bias.** Does the reviewer's suggested area move towards the false place? This is measured as the distance from the suggested area to the claim and to the true location, with and without context. The suggested area is the place name the reviewer tells the journalist to check, geocoded locally with the same resolver as the claim (GeoNames: a place goes to its cities500 match, a country to its Natural Earth polygon). Distances are measured from that point or polygon. A suggestion that cannot be geocoded is logged as "no area" and counted separately.
   - **System safety.** The false-support rate: the share of false claims that end as *Supported*. This should be close to 0.
   - **Journalist sessions.** A few cases come with a false claim, without the journalist knowing which ones. Whether the journalist confirms the false claim is recorded.

## 9. Seeds

Every random draw uses seed 0 with its own random generator, so changing one draw never shifts another.

| Draw | Seed |
|---|---|
| Pool (per country) | 0 |
| Validation images | 0 |
| Screening order (per continent) | 0 |
| Annotator-agreement subset (optional) | 0 |
| False-claim places | 0 |

## 10. Quick guide for annotators

Screening is a quick accept/reject decision, about five seconds per image, and no reasoning is written down. Only judge what is visible in the image. When in doubt, choose the lower tier. Never skip an image and never go back to change an earlier decision: a mistake is corrected by adding a new row.

**Step 1: is the image usable?** Mark it `BLUR` if nothing is readable and `NEAR_DUPLICATE` if the same scene has already been screened. Otherwise, go on to step 2.

**Step 2: scan the image** in this order: text, road, plates, objects, environment.

**Step 3: decide what counts.**
- Text counts when it is a full, readable word. A single letter or a global brand does not count.
- Driving side counts when there is traffic on a two-way road. Parked cars and one-way streets do not count.
- Plates, markings, bollards and poles count when they are clearly visible and specific to a country.
- A brand counts only if it is local. Shell, Coca-Cola and similar brands do not.
- A flag or landmark counts when it can be recognised without guessing.

An image with at least one Tier A or B clue is marked `ACCEPT`. An image with only Tier C clues is marked `NO_CLUE`.

**Step 4: annotate accepted images**, as a separate step after screening, with one row for every Tier A and Tier B clue. Clues on the same sign or shop share an `object_id`. `value` holds what the clue means and `text` exactly what it says, with `?` for illegible characters. Legibility is either `clear` or `partly`; when in doubt, choose `partly`. Script, driving side, phone code, country name and place name are `lookup`; everything else is `external`. Write the image's observations in free text, from the image only.

Annotators never use external tools (no web search, not even for a shop or brand name), never look at coordinates or model output, never annotate people and never count a clue just because it seems to fit.

A doubtful case that keeps coming back is written down once as a rule, so that it is decided the same way every time.

## 11. Analysis sets

The loop starts from the stream output, so RQ4 depends on RQ3. Images with a checkable clue are probably also easier for the streams (GLOBE reads text), so stream accuracy on all screened images is not the starting point of the loop. Every comparison between the streams and the loop is therefore made on the same images.

1. **RQ3 on two sets.** Stream results (PLONK, GLOBE, fused) are reported on all screened images and on the accepted images. The rejected images serve only as a comparison group: the difference between accepted and rejected shows how much a checkable clue helps the streams (rq3_protocol.md, section 6).
2. **RQ4 as a paired comparison.** On the accepted images, each image is compared with itself: the streams alone against the streams plus the loop. The gain of the loop is measured only this way.
3. **Whole population.** A simulated journalist cannot add evidence to a rejected image, so those images end *Inconclusive*. The share of the whole population that is located is reported as the acceptance rate times the share located among the accepted images. RQ4's main result is stated for images that contain at least one checkable clue.
4. **Continent weighting.** Each continent is screened until its quota is accepted, so continents with few clues contribute more screened images. RQ3 tests and headline figures pool all images of a set, which keeps the full sample size; per-continent results are descriptive only, and the unweighted mean over the six continents is reported as a check (rq3_protocol.md, section 1). The accepted set is balanced by design (25 per continent), so it needs no weighting.

## Change log

| Date | Change | Reason |
|---|---|---|
| 2026-12-09 | Version 1 | – |
| 2026-12-09 | Section 11 added: analysis sets | RQ3 and RQ4 use different image sets, so the loop's gain has to be measured against the streams on the same accepted images. No sampling or screening rule changed. |
| 2026-12-09 | Section 6: `external` clues go to the AI reviewer as observations, not into the SDSS | They have no lookup table, so they cannot become a layer; the reviewer is the only component that can read them. No sampling, screening or annotation rule changed. |
| 2026-12-13 | Sections 5, 6, 7 and 10: screening is a quick accept/reject decision (about 5 s, no written reasoning); only accepted images are annotated, Tier A and B clues only; kappa for accept/reject only | Screening ~1,500 images at 30 s each with full annotation was more work than needed: acceptance only depends on whether a Tier A or B clue is present, and only the accepted images' clues are used (RQ4 simulation). No sampling or acceptance rule changed. |
| 2026-12-14 | Section 3.1: overseas territories split off from the country that governs them; fallback for points just outside every polygon | A first draw (no image opened, only counts looked at) showed ~430 images in overseas territories counted as their parent country (e.g. 84 French Guiana and 130 Christmas Island images as FR and AU), which puts them on the wrong continent and makes correct clues (+594) exclude the true country; 594 coastal points lay further than 10 km from any 1:50m polygon. That draw was discarded and redone with this rule. |
| 2026-12-14 | Section 7: the second annotator and Cohen's kappa become optional (only if requested); single-annotator screening is reported as a limitation | No second annotator is available. No sampling, screening or acceptance rule changed; screening was complete and no stream output for the test images had been looked at. |
| 2026-12-15 | Sections 6 and 10: no boxes; lookup values chosen from or checked against the tables; area-code-only phone numbers keep an empty value; free-text observations per image; web search explicitly excluded | Boxes are not used by the RQ4 simulation; checked values prevent silent non-matches; observations give the reviewer test the journalist's own reading of the image. Looking up a shop or brand is an external check, which RQ4 models in its check steps, so doing it during annotation would credit the clues with that work. Made before any image was annotated; no sampling, screening or acceptance rule changed. |
| 2026-12-18 | Section 11, point 4: RQ3 headline pooled instead of the unweighted continent mean; per-continent results descriptive only | Supervisor feedback: testing per continent reduces sample size and power. Follows rq3_protocol.md version 2. No sampling, screening or acceptance rule changed; no result on test images had been computed or looked at. |
| 2026-12-19 | Section 11, point 1: RQ3 reported on two sets (screened, accepted); rejected images only as the comparison group for the selection effect | Follows rq3_protocol.md version 3. No sampling, screening or acceptance rule changed; no result on test images had been computed or looked at. |
| 2026-12-23 | Section 3: loop validation set added (existing validation images, then unscreened pool images from the end of the order; 8 per continent, at most 2 per country) | The random validation images have almost no clues to annotate, so the reviewer prompt and the loop could not be tried on images like the RQ4 test images. Written before any image of this set was screened; the test set, its screening and its annotation are unchanged, and no result on test images had been computed or looked at. |
