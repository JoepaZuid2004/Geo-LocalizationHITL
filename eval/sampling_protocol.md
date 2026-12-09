# OSV-5M sampling and annotation protocol

Version 1, fixed on 2026-12-09, before any stream output was run or viewed for the images
sampled under this protocol. Changes after that date go into the change log at the bottom,
with date and reason; earlier versions stay in git.

## 1. Purpose

Most OSV-5M images are low-resolution dashcam frames with nothing a journalist could check.
This protocol defines, in advance, how images are sampled, which images are accepted for the
loop evaluation and how their clues are annotated, so the selection cannot be tuned to the
results.

- **RQ3** (streams alone and fused) is measured on **all screened test images**, accepted and
  rejected (section 4). They are screened in a random order, so together they are a random
  sample (stratified by continent), comparable with published OSV-5M results.
- **RQ4** (the location detection loop) is measured on the **accepted subset** (section 4).

## 2. Source

- OSV-5M test split (CC BY-SA 4.0). The SHA-256 of `test.csv` is recorded in the manifest.
- The 50 GLOBE pilot images are validation data and never enter the test set.

## 3. Random pool

1. Truth country: derived from the image's coordinates with Natural Earth 1:50m admin 0
   (`ISO_A2_EH`), the same polygons the SDSS uses. OSV-5M's `country` label is stored next to
   it; mismatches are reported.
2. Continent: from GeoNames `countryInfo.txt` (column `Continent`).
3. Per country, images are drawn at random with a fixed seed from the sorted list of ids:
   at most 30 per country; all images if a country has fewer.
4. Minimum distance: no two sampled images lie within 1 km of each other, to avoid near-copies
   from the same drive.
5. Continents: Africa, Asia, Europe, North America, South America, Oceania. Antarctica is
   excluded.
6. The streams run once on every screened image (test) and every validation image; outputs
   are cached.

### Validation set

Parameters are tuned (AI-layer minimum for calibration, GLOBE values, external-evidence
values, reviewer prompt), so tuning uses a separate validation set, never the test images:

- the 50 GLOBE pilot images, plus
- 100 images drawn at random (seeded) from the pool, before screening starts. They are not
  screened and do not need annotation, because calibration only needs stream outputs and the
  truth. 10–20 of them may be annotated to try out the reviewer prompt.

Validation images are removed from the pool before the test screening order is drawn, and
the 1 km minimum distance holds between validation and test images.

## 4. Screening (accepted subset)

1. Quota: 25 accepted images per continent (6 × 25 = 150), at most 5 accepted images per
   country.
2. Images are screened in a fixed random order (seeded), per continent, until the continent's
   quota is reached. The order is fixed before screening, so images cannot be picked by hand.
   An image from a country that already has 5 accepted images is still screened and logged
   (it stays in the RQ3 set), but not accepted.
3. Fallback if a continent's pool runs out before its quota is reached: first the country cap
   is lifted for that continent and its order is screened again from the start, now only for
   the images skipped because of the cap; if the quota is still not reached, the shortfall is
   accepted and reported. Other continents never make up the difference.
4. Expected effort: the pilot suggests ~10% of images have a Tier A/B clue, so roughly 1,500
   images will be screened.
5. An image is **accepted** if it shows at least one legible Tier A or Tier B clue (section 5).
6. An image is **rejected** with one reason code:
   - `NO_CLUE`: no Tier A or Tier B clue (Tier C alone is not enough).
   - `BLUR`: too blurred or dark to read any clue.
   - `NEAR_DUPLICATE`: practically the same scene as an already screened image.
   - `COUNTRY_CAP`: has a Tier A/B clue, but its country already has 5 accepted images.
7. Every screened image is logged (accepted or rejected, with reason), so the rejection rate
   per continent can be reported.
8. During screening and annotation the annotator does not see the image's coordinates,
   country label or any stream output.

## 5. Clue tiers

**Tier A: identifying** (points to one country or place)

| Clue | Example |
|---|---|
| Country name | "Republika Hrvatska" on a sign |
| Place or street name | town on a direction sign, street name sign |
| Phone number / calling code | +30, 020 |
| Web domain | .de, .com.br on a shop or van |
| Licence plate with country code | EU band "PL", "UA" |
| Flag | national flag on a building |
| Known landmark | identifiable building, bridge, mountain |
| Postcode | postcode on a shop sign |

**Tier B: narrowing** (a group of countries)

| Clue | Example |
|---|---|
| Script | Cyrillic, Greek, Thai, Devanagari |
| Language within a script | Polish ł, Turkish ı, Vietnamese tone marks |
| Driving side | traffic, or signs placed on the left |
| Plate format / colour | yellow rear plates, long narrow EU plates |
| Road markings | yellow centre line, dashed white edge lines |
| Road sign style | yellow diamond warning signs, red-bordered triangles |
| Bollards / guardrails / km markers | country-specific designs |
| Utility poles | concrete vs wooden poles, insulator shape |
| Brands / chains | fuel stations, supermarkets, telecom shops |
| Currency | € or ₺ on a price board |

**Tier C: weak** (environment): vegetation, soil colour, terrain, snow, architecture and
roofing, sun position or shadows. Recorded, but never sufficient for acceptance.

**Never annotated**: people's clothing, skin colour or appearance.

## 6. Annotation

Per clue:

| Field | Values |
|---|---|
| `image_id` | OSV-5M id |
| `clue_id` | number within the image |
| `object_id` | groups clues on the same object (one sign, one shop) |
| `tier` | A / B / C |
| `type` | one of the clue types in section 5 |
| `value` | the interpreted value, e.g. `GREEK`, `LEFT`, `+30` |
| `text` | the literal text, if any |
| `legibility` | clear / partly legible |
| `route` | `lookup` (script, driving side, phone code, country name, place name) or `external` (all others; enter the SDSS as external evidence) |
| `box` | optional region on the image |

Per image: the strongest tier present and the number of clues.

All accepted images are annotated **before** any stream output for them is viewed.

## 7. Annotator agreement

A second annotator independently screens and annotates 30 images drawn at random (seeded)
from the screened images. Reported: Cohen's kappa on the accept/reject decision and on the
strongest tier per image.

## 8. Claim conditions (wrong-hint check)

By design the claim never enters the search map. This check tests where a claim *can* leak
in: the AI reviewer when the journalist shares the context, and the human.

1. Each accepted image is run in three conditions: **no claim**, **true claim**, **false
   claim**.
2. True claim: the cities500 place nearest to the image's coordinates.
3. False claim: a cities500 place at one of four distances from the truth: 25 / 200 / 750 /
   2,500 km (a place within ±10% of the distance). The band is assigned in rotation over the
   accepted images (in screening order), so each band gets the same number of images; the
   place within the band is drawn at random (seeded). Whether it lies in the same country as
   the truth is recorded.
4. Context template, given to the AI reviewer only in the "with context" runs:
   "The source says this photo was taken in {place}, {country}."
   Each claim condition is run with and without this context.
5. Measures:
   - **Reviewer bias**: does the reviewer's suggested area move towards the false place?
     Distance from its suggested area to the claim and to the truth, with vs without context.
     The suggested area is the place name the reviewer suggests to check, geocoded locally
     with the same resolver as the claim (GeoNames: place → cities500 match, country →
     Natural Earth polygon). Distances are measured from that point or polygon. A suggestion
     that cannot be geocoded is logged as "no area" and counted separately.
6. In the loop the journalist can also send free text to the reviewer, so a hint can enter
   through those messages as well. In the automated runs only the fixed template of point 4 is
   used; in the journalist sessions every message to the reviewer is logged, so hints the
   journalist passes on can be traced.
   - **System safety**: false-support rate, the share of false claims ending as *Supported*
     (expected ~0).
   - **Journalist sessions**: a few cases with a false claim, without telling the journalist
     which; recorded whether they confirm it.

## 9. Seeds

Every random draw uses seed 0, each with its own random generator, so changing one draw never
shifts another:

| Draw | Seed |
|---|---|
| Pool (per country) | 0 |
| Validation images | 0 |
| Screening order (per continent) | 0 |
| Annotator-agreement subset | 0 |
| False-claim places | 0 |

## Change log

| Date | Change | Reason |
|---|---|---|
| 2026-12-09 | Version 1 | – |
