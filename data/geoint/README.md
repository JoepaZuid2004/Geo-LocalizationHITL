# GeoINT lookup tables

Copied from GeoINT by marouane53 (mostly derived from Geo-Sleuth):
https://github.com/marouane53/GeoINT, commit 7328e53ac6fc1c1aadf3493838235bcbe7add99e,
downloaded 27 Nov 2026. `SOURCE_README.md` is the upstream description of every table.

| File | Used by | Licence |
|---|---|---|
| `countries.json` | master list (ISO-2), driving side (`drive`), phone code (`phone`) | CC BY 4.0 (GeoNames) + CC BY-SA 4.0 (Wikipedia, driving side) |
| `text_signals.json` | script clue (`scripts`: countries, weak_countries) | MIT (GeoINT) |
| `driving_side.json` | not used yet (keyed by English name; has the year of switching) | CC BY-SA 4.0 (Wikipedia) |
| `calling_codes.json` | not used (keyed by English name; `countries.json` has the codes per ISO-2) | CC BY-SA 4.0 (Wikipedia) |
| `country_names.json` | not used (mostly a Chinese–English name list) | MIT (GeoINT) |

Why `countries.json` for driving side and phone code: `driving_side.json` and
`calling_codes.json` are keyed by English country names, and 16 resp. 51 of those names
do not match `countries.json` (e.g. "Czech Republic", "Korea, South"). `countries.json`
has the same information per ISO-2 code, so no error-prone name matching is needed.

Attribution: contains information from GeoNames (https://www.geonames.org, CC BY 4.0)
and from Wikipedia (CC BY-SA 4.0, © Wikipedia contributors).
