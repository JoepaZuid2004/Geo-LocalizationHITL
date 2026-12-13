# Geo-LocalizationHITL
This is the thesis repository for a human-in-the-loop tool that helps investigative and OSINT journalists find out where an image was taken. When someone claims a location, it also checks whether this claim holds up.

This model-agnostic framework now includes two open AI models that each predict a location from the image alone. Both run locally, so the image never leaves the machine:

- **PLONK** (Dufour et al., 2024) samples 1,000 possible locations. Where they cluster is where the model thinks an image was taken.
- **GLOBE** (Li et al., 2025) is a vision-language model (VLM). It explains what it sees in the image and predicts a country and city.

Predictions are combined in a fused evidence map. The journalist then narrows the search down with an AI reviewer: the reviewer points at clues and suggests what to check, and the journalist checks those in tools such as Street View and adds what they find as evidence. Fixed rules decide when a location is confirmed. The journalist always gives the final verdict.

The focus of this tool is on geolocation that is transparent, reproducible, and defensible, and not on the highest possible benchmark score.

## Running PLONK or GLOBE on the UT HPC cluster

This section explains how to run PLONK or GLOBE on your own images on the UT HPC cluster. Nothing here runs on a laptop.

| Model | What you get per image | Time per image (A40 GPU) |
|---|---|---|
| PLONK (`nicolas-dufour/PLONK_YFCC`) | 1,000 sampled locations (lat/lon) | ~5 s |
| GLOBE (`globe-project/GLOBE-Qwen2.5VL-7B`) | reasoning text + a predicted country and city | ~12 s, plus ~5 min to start the model |

### Before you start

- You need an account on the HPC cluster and a connection via the campus network or eduVPN.
- You need about 25 GB free in your home folder.
- Run every command below on a **head node**: `ssh <username>@hpc-head1.ewi.utwente.nl`. Only install, download and submit jobs there. The models themselves run in batch jobs on GPU nodes.
- The job scripts expect these exact paths: `~/envs/vllm-env`, `~/envs/plonk-env`, `~/models/GLOBE-Qwen2.5VL-7B` and `~/globe_runs/`.

### One-time setup

**1. Internet access.** The head node reaches the internet only through the university proxy. Add these lines to `~/.bashrc`, then run `source ~/.bashrc`:

```bash
export http_proxy=http://proxy.utwente.nl:3128
export https_proxy=http://proxy.utwente.nl:3128
export HTTP_PROXY=$http_proxy HTTPS_PROXY=$https_proxy
```

**2. Install uv** (a Python package installer). Skip this if `uv --version` already works:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**3. Get the code:**

```bash
cd ~
git clone https://github.com/JoepaZuid2004/Geo-LocalizationHITL.git
cd Geo-LocalizationHITL
git checkout streams_frozen
```

`streams_frozen` is the exact code version the thesis results were made with. Git will warn that you are in a "detached HEAD" state: this is expected when you check out a fixed version and can be ignored.

**4. GLOBE: environment and weights.** GLOBE runs inside vLLM. vLLM is a server that loads the model on the GPU and answers requests from a small client script in the same job.

```bash
uv venv ~/envs/vllm-env --python 3.12
uv pip install --python ~/envs/vllm-env vllm==0.34.0

~/envs/vllm-env/bin/hf download globe-project/GLOBE-Qwen2.5VL-7B \
    --revision a8fa84641d7215d1626721b7d2c5a78c163a42cc \
    --local-dir ~/models/GLOBE-Qwen2.5VL-7B
```

The `--revision` pins the model version used in the thesis. The download is 16.6 GB.

**5. PLONK: environment and weights.**

```bash
uv venv ~/envs/plonk-env --python 3.10
uv pip install --python ~/envs/plonk-env diff-plonk==0.4
```

The batch jobs run offline, so PLONK has to be loaded once on the head node. This downloads its weights and its image encoder (DINOv2). It loads the model but does not run inference.

```bash
~/envs/plonk-env/bin/python -c "from plonk import PlonkPipeline; PlonkPipeline('nicolas-dufour/PLONK_YFCC')"
```

**6. Create the folders for results and logs.** SLURM does not create the log folder itself. Without it, the job fails without any message.

```bash
mkdir -p ~/globe_runs/logs ~/globe_runs/images
```

### Running inference

**1. Put your images in a folder.** Use one folder per batch, with `.jpg`, `.jpeg` or `.png` files and a unique name for every image. To copy a folder from your own computer:

```bash
scp -r my_test <username>@hpc-head1.ewi.utwente.nl:~/globe_runs/images/
```

**2. Submit the jobs** from the repository folder:

```bash
cd ~/Geo-LocalizationHITL
sbatch jobs/plonk.sbatch ~/globe_runs/images/my_test
sbatch jobs/globe.sbatch ~/globe_runs/images/my_test
```

The two jobs are independent and can run at the same time. Each one requests one A40 GPU.

**3. Follow the jobs:**

```bash
squeue -u $USER                              # PD = waiting, R = running
tail -f ~/globe_runs/logs/globe_<jobid>.out  # live log; Ctrl+C stops watching, not the job
```

The log has one line per image, e.g. `[3/10] athens.jpg: GR / Athens (ok)`. If the GLOBE server does not start, its own log is in the results folder as `vllm_server_<jobid>.log`.

### Reading the results

Each image gets one JSON file with the same name as the image:

- PLONK: `~/globe_runs/cache/plonk/PLONK_YFCC_<commit>_n1000/<image>.json`
- GLOBE: `~/globe_runs/cache/globe/globe_original_v1_a8fa8464/<image>.json`

`<commit>` is the first 8 characters of the PLONK model version that was downloaded. The thesis uses `4f358d09`; if your folder has another value, the model authors have published a newer version since and your results may differ from the thesis.

The examples below show the format; the values are illustrative.

**GLOBE** (shortened):

```json
"result": {
  "reasoning": "The signs are in Greek script ...",
  "country_name": "Greece",
  "country": "GR",
  "city": "Athens",
  "parse_ok": true,
  "problems": []
}
```

`country` is the ISO-2 country code. If `parse_ok` is false, GLOBE's answer could not be read, and `problems` says why.

**PLONK** (shortened):

```json
"samples": {"lat": [37.9838, 38.0012, ...], "lon": [23.7275, 23.6981, ...]}
```

Each pair `lat[i]`, `lon[i]` is one possible location. If the samples form a tight cluster, PLONK is confident. If they are spread over several continents, it is unsure.

Each file also records the model version, the settings, the GPU and the run time, so every result can be traced and reproduced.

To copy the results to your own computer:

```bash
scp -r <username>@hpc-head1.ewi.utwente.nl:~/globe_runs/cache ./results
```

