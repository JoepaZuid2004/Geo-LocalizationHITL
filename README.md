# Geo-LocalizationHITL
This is the thesis repository for a human-in-the-loop tool that helps investigative and OSINT journalists find out where an image was taken. When someone claims a location, it also checks whether this claim holds up.

This model-agnostic framework now includes two open AI models that each predict a location from the image alone. Both run locally, so the image never leaves the machine:

- **PLONK** (Dufour et al., 2024) samples 1,000 possible locations. Where they cluster is where the model thinks an image was taken.
- **GLOBE** (Li et al., 2025) is a vision-language model (VLM). It explains what it sees in the image and predicts a country and city.

Predictions are combined in a fused evidence map. The journalist then narrows the search down with an AI reviewer: the reviewer points at clues and suggests what to check, and the journalist checks those in tools such as Street View and adds what they find as evidence. Fixed rules decide when a location is confirmed. The journalist always gives the final verdict.

The focus of this tool is on geolocation that is transparent, reproducible, and defensible, and not on the highest possible benchmark score.

## Validation package

The validation package (shared separately, not in this repository) holds the 150 validation images, their true locations and the PLONK and GLOBE outputs made for the thesis. All parameters are tuned on these images only. The test images and their outputs are not included: they stay closed until all parameters are fixed and the single test run is done.

| Path | Contents |
|---|---|
| `images/<id>.jpg` | 150 images from the OSV-5M test split: 50 from the GLOBE pilot (one per country) and 100 drawn at random (`eval/sampling.py`) |
| `truth.csv` | per image: `id`, `set` (`pilot` / `random`), `latitude`, `longitude`, `country` (ISO-2, from the Natural Earth polygon the point lies in), `continent`, `city` (OSV-5M label), `osv_country` (OSV-5M's own country label, which differs near some borders), `truth_source` |
| `globe/<id>.json`, `plonk/<id>.json` | the outputs, in the format described under [Reading the results](#reading-the-results) |
| `sha256sums.txt` | check that every file arrived intact with `sha256sum -c sha256sums.txt` |
| `package_info.json` | when and from which commit of this repository the package was built (`eval/make_validation_package.py`) |

**Running the images yourself.**

1. Do the [one-time setup](#one-time-setup) below.
2. Unzip `validationpackage.zip` on your own computer. This gives a folder `validationpackage`.
3. Copy the images to the cluster. Run this on your own computer, in the folder that contains `validationpackage`:

   ```bash
   scp -r validationpackage/images <username>@hpc-head1.ewi.utwente.nl:~/globe_runs/images/validation150
   ```

4. Submit the jobs as in [Running inference](#running-inference), with `~/globe_runs/images/validation150` as the folder.
5. Read the outputs as in [Reading the results](#reading-the-results). To see how accurate they are, look up the image's `id` in `truth.csv`: compare GLOBE's `country` with the true `country`, and PLONK's samples with the true `latitude` and `longitude`.

The `globe/` and `plonk/` folders in the package hold the outputs made for the thesis. Runs on an A40 give the same outputs; on another GPU type GLOBE's answers can differ (on an L40 the predicted country differed for 9 of the 50 pilot images).

The images and truth come from OSV-5M (Astruc et al., 2024, https://huggingface.co/datasets/osv5m/osv5m) and are shared under its licence, CC BY-SA 4.0; so are the outputs, as they are derived from the images.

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
git diff --stat streams_frozen -- streams
```

The stream code the thesis results were made with is frozen at git tag `streams_frozen`. The last command compares `streams/` with that tag: it should print nothing. Stay on `main` rather than checking out the tag: the job scripts in `jobs/` were improved after the tag (the GLOBE job now waits up to 30 min for the model to start).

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

## Running the models on a rented GPU

For demos and the journalist sessions the models run on a rented GPU server instead of the HPC: the AI reviewer must answer within a session, and new images need PLONK and GLOBE right away. The evaluation itself always runs on the HPC.

The server is NETWAYS (Nuremberg, OpenStack, billed per hour). It is set up from scratch for every session and deleted afterwards, so nothing stays behind and nothing keeps costing money. Two scripts do the work; each takes a role:

| Role | Models | Server |
|---|---|---|
| `reviewer` | Gemma 4 12B (port 8000) | one A40 (`g2.xlarge`) |
| `streams` | GLOBE (port 8001) and PLONK | one A40 (`g2.xlarge`) |
| `all` | all three | one 96 GB GPU (`g3.xxlarge`) |
| `all-a40` | all three, Gemma with 8-bit weights (demos only) | one A40 (`g2.xlarge`) |

One A40 cannot hold all three models with Gemma's normal 16-bit weights; `all-a40` makes room by loading Gemma in 8 bits (FP8), which can change its answers. It is only for demos: the evaluation always uses the 16-bit weights. On demo day, write `FP8 (demo)` in the `model` line of the `[reviewer]` section, so every logged review shows it. The software versions and model commits are those of the HPC, but results can still differ slightly (see below).

### Starting a session

1. **Create the server** in the NETWAYS web interface: the flavor for the role, image **Ubuntu 26.04** (GPU servers did not start with 24.04), your SSH key, local SSD boot disk.
2. **Log in** with your key and the server's floating IP:
   ```bash
   ssh -i ~/.ssh/netways_ed25519 ubuntu@<ip>
   ```
3. **Set it up**, twice: the first run installs the NVIDIA driver and restarts the server; log in again for the second run, which installs vLLM and PLONK and downloads the models (about 20 minutes).
   ```bash
   git clone https://github.com/JoepaZuid2004/Geo-LocalizationHITL.git
   bash Geo-LocalizationHITL/jobs/rented_gpu_setup.sh <role>
   bash Geo-LocalizationHITL/jobs/rented_gpu_setup.sh <role>   # after the restart
   ```
   The versions used are written to `~/setup_versions.txt`.
4. **Start the models:** `bash Geo-LocalizationHITL/jobs/rented_gpu_serve.sh <role>`. The servers listen on the server itself only (`127.0.0.1`), never on the internet.
5. **Reach the reviewer from the laptop** through an SSH tunnel, in a window that stays open:
   ```bash
   ssh -i ~/.ssh/netways_ed25519 -N -L 8000:127.0.0.1:8000 ubuntu@<ip>
   ```
   The app then finds the reviewer at `http://127.0.0.1:8000/v1` (the `[reviewer]` section of `config.local.toml`).
6. **Delete the server** after the session (not "shut down": a stopped server can still cost money) and check that no server, volume or floating IP is left.

### Running the streams on the server

With the `streams` (or `all`) role running, put images in a folder on the server and run the same commands as the HPC jobs:

```bash
cd ~/Geo-LocalizationHITL
~/envs/plonk-env/bin/python -m streams.plonk --images ~/test_images --out ~/cache/plonk --n-samples 1000 --gpu-name "NVIDIA A40"
~/envs/vllm-env/bin/python -m streams.globe --images ~/test_images --out ~/cache/globe --base-url http://127.0.0.1:8001/v1 --model-name globe --model-dir ~/models/GLOBE-Qwen2.5VL-7B --max-pixels 1003520 --gpu-name "NVIDIA A40"
```

Copy the result files to the laptop into the subfolders `plonk` and `globe` of a live folder (for example `thesis_data/demo`), apart from the HPC cache folders the evaluation reads. Each file records the GPU it ran on. The app finds them there when `config.local.toml` names that folder (see below).

### New images from the app

With the `streams`, `all` or `all-a40` role running, the app can run a new image on the server itself. Add two lines to the `[streams]` section of `config.local.toml`:

```toml
live_folder = "C:/Users/me/thesis_data/demo"
server = "ubuntu@<ip>"
```

An image without results on the laptop is then sent to the server over SSH, PLONK and GLOBE run on it, the results come back into the live folder, and the image is deleted from the server (`cases/remote_stream.py`). The file name is not sent, and every image sent is logged in `sent_images.log` in the live folder.

The app cannot type a passphrase, so a key with a passphrase must be in the ssh-agent. On Windows, in PowerShell:

```powershell
Set-Service ssh-agent -StartupType Manual       # once, as administrator
Start-Service ssh-agent                         # as administrator, after every restart
ssh-add $env:USERPROFILE\.ssh\netways_ed25519   # once
ssh ubuntu@<ip> hostname                        # must answer without a question
```

### Compared with the HPC

A test on one validation image (an A40 on both sides):

- PLONK gave the same 1,000 locations as on the HPC, with the same weights (commit `4f358d09`).
- GLOBE gave the same country but another city (Lausanne instead of Bern): its text is identical for the first 162 characters, then one word differs and the rest follows from there. The GPU type and vLLM version are the same, but the driver and some smaller libraries are newer than on the HPC.

Two more images on a second server showed that the country can change too: GLOBE gave Lagos, Nigeria instead of Dar es Salaam, Tanzania for one, and Kandy instead of Ella (both Sri Lanka) for the other. The AI reviewer (16-bit, prompt v2) gave the same text as on the HPC for 2 of 32 images.

So results from the rented server are fine for demos, but are never mixed with the evaluation results.

