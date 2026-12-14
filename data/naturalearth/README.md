# Natural Earth

- `ne_50m_admin_0_countries.zip`: country polygons at 1:50m, for drawing country-level
  layers on the H3 grid. Join on `ISO_A2_EH`, not `ISO_A2` (the latter is -99 for e.g. France and Norway).
- Not in git: download "Admin 0 – Countries" (1:50m) from
  https://www.naturalearthdata.com/downloads/50m-cultural-vectors/ into this folder.
- `ne_10m_admin_1_states_provinces.zip`: first-level regions (states, provinces, oblasts)
  at 1:10m, version 5.1.1, for region-scale claims (lookups/regions.py). Only the 1:10m
  set covers every country. Not in git: download from
  https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_1_states_provinces.zip
  (downloaded 2026-12-14, SHA-256 efc59726337323058f9446210adc96673179cd344e053666ee3d28cb58ba2b05).
- Licence: public domain (Natural Earth terms of use).
- TODO: add the download date and Natural Earth version (not recorded in SOURCES.txt).
