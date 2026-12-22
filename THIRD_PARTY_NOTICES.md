# Third-party notices

This project's own code is MIT-licensed (see LICENSE). The models, data and software
below keep their own licences. Add an entry whenever a new one is used.

## Models

| Name | Version | Licence | Source | Used for |
|---|---|---|---|---|
| GLOBE-Qwen2.5VL-7B (Li et al., 2025) | HF commit a8fa84641d7215d1626721b7d2c5a78c163a42cc | Apache-2.0 | https://huggingface.co/globe-project/GLOBE-Qwen2.5VL-7B | AI stream 2 (run on the HPC, weights not in the repo) |
| Qwen2.5-VL-7B-Instruct (base model of GLOBE) | – | Apache-2.0 | https://huggingface.co/Qwen/Qwen2.5-VL-7B-Instruct | via GLOBE |
| PLONK_YFCC (Dufour et al., 2024) | HF commit 4f358d09938a89ed239a847777729e95c5d187bc | MIT | https://huggingface.co/nicolas-dufour/PLONK_YFCC | AI stream 1 (run on the HPC, weights not in the repo) |
| DINOv2 ViT-L/14 with registers (image encoder of PLONK_YFCC) | torch.hub facebookresearch/dinov2 | Apache-2.0 | https://github.com/facebookresearch/dinov2 | via PLONK |

## Prompts

| File | Licence | Source |
|---|---|---|
| prompts/globe_original_v1.txt | Apache-2.0 | GLOBE README, https://github.com/lingli1996/GLOBE (copied verbatim) |

## Data

| Name | Licence | Source | Used for |
|---|---|---|---|
| OSV-5M (Astruc et al., 2024), test split | CC BY-SA 4.0 | https://huggingface.co/datasets/osv5m/osv5m | pilot and benchmark images (not in the repo) |
| GeoNames countryInfo.txt | CC BY 4.0, © GeoNames | https://download.geonames.org/export/dump/ | country names → ISO-2; continents for the benchmark sampling (data/geonames/) |
| GeoNames cities500 | CC BY 4.0, © GeoNames | https://download.geonames.org/export/dump/ | GLOBE's predicted city, place-name clues, geocoding claims (data/geonames/, not in the repo) |
| GeoINT lookup tables (marouane53), commit 7328e53 | countries.json: CC BY 4.0 + CC BY-SA 4.0; text_signals.json: MIT | https://github.com/marouane53/GeoINT | clue → countries (data/geoint/) |
| Natural Earth 1:50m Admin 0 – Countries | public domain | https://www.naturalearthdata.com | country polygons (data/naturalearth/, not in the repo); derived table H3 cell → countries in data/h3/ (made by data/prepare_cell_countries.py, with overseas territories split off using GeoNames cities500) |
| Natural Earth 1:10m Admin 1 – States, Provinces, v5.1.1 | public domain | https://www.naturalearthdata.com | region polygons and names for region-scale claims (data/naturalearth/, not in the repo; lookups/regions.py) |

## Online services (allowed: basemap tiles only)

| Name | Licence | Used for |
|---|---|---|
| OpenStreetMap standard tiles | data ODbL, © OpenStreetMap contributors (attribution shown on the map) | basemap of the check maps; only tile requests for the viewed area leave the machine, nothing from the image |

## Software

| Name | Version | Licence | Used for |
|---|---|---|---|
| vLLM | 0.34.0 | Apache-2.0 | serving GLOBE on the HPC (separate environment, not a project dependency) |
| diff-plonk (PLONK code) | 0.4 | MIT | running PLONK on the HPC (separate environment, not a project dependency) |
| h3 (Uber H3, Python bindings) | 4.5.1 | Apache-2.0 | the SDSS grid (sdss/grid.py) |
| pyshp | 3.1.11 | MIT | reading the Natural Earth shapefile (data/prepare_cell_countries.py) |
| shapely | 2.2.0 | BSD-3-Clause | point → country, splitting off overseas territories (sdss/countries.py); later the confirmed area and evidence shapes; wraps GEOS (LGPL-2.1, shipped as a library inside the wheel) |
| prov (dev only) | 3.3.1 | MIT | tests: reads the audit trail's PROV-JSON export and writes PROV-N, as an independent check of PROV compliance (tests/test_prov.py) |
| folium | 1.0.0 | MIT | HTML check maps (sdss/mapview.py); pulls in branca (MIT), jinja2 (BSD-3), requests (Apache-2.0), xyzservices (BSD-3) |
| streamlit | 1.69.0 | Apache-2.0 | the interface (app/); usage statistics switched off in .streamlit/config.toml; pulls in e.g. pandas (BSD-3), pyarrow (Apache-2.0), altair (BSD-3), pillow (MIT-CMU), uvicorn (BSD-3) |
| streamlit-image-coordinates | 0.4.1 | MIT | marking where a clue is on the image (app/main.py) |
| pytest | 9.2.0 | MIT | tests (development only) |
