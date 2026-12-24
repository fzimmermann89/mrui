# <img src="frontend/public/logo.svg" width="32" alt=""> MRui

Run [MRtwo](https://github.com/fzimmermann89/mr2) MRI reconstructions from a web browser.
Inspect raw k-space, compare reconstructions of the same scan and export the Python code behind a result.

![Three linked planes of an i3M knee scan](.github/result.png)

## Quick start

Install [uv](https://docs.astral.sh/uv/) and run this from the repository root.

```sh
uv run --python 3.14 prod
```

Open [localhost:8000](http://localhost:8000). The command starts the web UI, API and reconstruction worker.
The built frontend is included, so you don't need Node.js.

Upload an ISMRMRD, MR2 or Siemens Twix (`.dat`) file, or drop a Bruker ParaVision
scan folder or single-scan ZIP. You can also paste a public Zenodo file link and click **Load**.
Choose **Direct reconstruction** and click **Run reconstruction**.
Jobs run in the background. You can close the tab and return later.

Twix uses the last measurement. For non-Cartesian Twix, supply a matching Pulseq sequence.
Bruker scans need `acqp`, `method` and `fid` or `rawdata.job0`. MRui uses `traj` when present.

MRui stores jobs under `/tmp/mrui` by default. To keep scans and results across reboots,
set `MRUI_INPUTS_DIR` and `MRUI_RESULTS_DIR` to persistent directories before starting the server.

## Docker

```sh
docker run -d --name mrui -p 127.0.0.1:8000:8000 -v mrui-data:/data \
  ghcr.io/fzimmermann89/mrui:latest
```

Open [localhost:8000](http://localhost:8000). Add `--gpus all` before the image
name to use CUDA with the NVIDIA Container Toolkit. The Linux amd64 image
includes the UI and worker. The volume keeps scans, results, weights and the queue.

The command above runs without a login. See [Authentication](#authentication)
for both login options. For private accounts, use [compose.yaml](compose.yaml) and run
`docker compose up -d`, then `docker compose exec mrui python -m mrui.users add alice`.
The initial account file is empty. To supply your own, mount a directory writable
by UID 1000 at `/data/config` with `users.json` inside.

Each commit on `main` gets a UTC image tag like `0.261216.0830` and a
`sha-<full commit hash>` tag. Use the SHA to distinguish builds in the same minute.

### Mount an algorithm

Mount a trusted folder with `-v "$PWD/algorithms:/algorithms:ro"` or uncomment
the mount in [compose.yaml](compose.yaml). Copy [sense.py](mrui/algorithms/sense.py)
into that folder, replace both occurrences of `"sense"` with a unique ID and
change the display name. Register the instance at the end of the file.

```python
algorithm = SenseAlgorithm()
```

Restart MRui after editing the files. Each Python file supplies one algorithm.
The UI builds its controls from the parameter model. The API and worker both
execute this code, so only administrators should have write access. Outside
Docker, set `MRUI_ALGORITHMS_DIR` to the folder.

## Cloud Run demo

Sign in with `gcloud auth login` and select a billing-enabled project with
`gcloud config set project PROJECT_ID`. Run setup once, then deploy from the repository root.
Set `MRUI_IMAGE` to deploy a specific image instead of the published `latest` tag.

```sh
./deploy-cloudrun.sh --setup  # Set a password for the demo user
./deploy-cloudrun.sh          # CPU, or use --gpu for an NVIDIA L4
```

Open the URL printed by `gcloud` and sign in as `demo`. Setup stores the account
in Secret Manager. The public sign-in page can wake the service and incur charges.
The service scales to zero when idle. **Jobs, files and sessions disappear when
the instance stops.** Use public demo data only. For scans over the 32 MiB
HTTP/1 request limit, use a Zenodo link.

## Authentication

By default, anyone who can reach MRui can access all jobs. Choose one of these
options to protect the UI and API.

**Single user** keeps the existing workspace. Set `MRUI_PASSWORD` and optionally
`MRUI_USERNAME` (default `mrui`). Replace the example password.

```yaml
environment:
  MRUI_USERNAME: mriu
  MRUI_PASSWORD: mrui
```

**User file** gives each account private jobs and files. Leave `MRUI_PASSWORD` and
`MRUI_USERNAME` unset. Point the server and account commands at the same file
in a private, writable directory.

```sh
export MRUI_USERS_FILE="$HOME/.local/share/mrui/users.json"
uv run python -m mrui.users add alice
uv run prod
```

Use `uv run python -m mrui.users passwd alice` to change a password and sign
that user out. `uv run python -m mrui.users remove alice` revokes access and
leaves the files on disk. If the configured account file is missing or invalid,
access is blocked.

### Shared servers

For a shared server, keep MRui on localhost behind an HTTPS proxy that forwards
the original `Host`, sets `X-Forwarded-Proto: https` and rate-limits `/api/login`.
In Docker, set `FORWARDED_ALLOW_IPS` to the proxy IP seen by the container
so HTTPS sign-in works. See [Uvicorn settings](https://uvicorn.dev/settings/#http).

API clients can POST
`username` and `password` as JSON to `/api/login` and reuse the session cookie
for 12 hours. For MCP, set `MRUI_USERNAME` and `MRUI_PASSWORD` in the client environment.

## Try a radial scan

Use the 96-spoke scan from the [PTB radial dataset](https://zenodo.org/records/14617082).
Open **K-space** and switch from **Readouts** to **Samples** to see where each measurement
falls in k-space. Choose **Trajectory** to follow a single spoke.

![Magnitude of one coil's samples along 96 radial spokes](.github/kspace.png)

### Change the reconstruction

Choose **Reconstruct again** to reuse the input. Select **Wavelet** and run the job with
the defaults (regularization `0.005`, `60` iterations). The original result stays available.

![Wavelet reconstruction settings for the PTB scan](.github/new_job.png)

You can also try iterative SENSE, GRAPPA, TV or TGV.
**Low rank** reconstructs related frames, echoes or contrasts together, globally or in local patches.
GRAPPA needs Cartesian data with enough calibration samples.

**PnP-ADMM** denoises at each iteration. **Postprocessing** can denoise once
after reconstruction, before any quantitative fit. Optional CLAHE changes saved
image intensities and is unavailable for quantitative mapping.

SNRAware-small downloads its weights on first use. For score-qmri, put the MR2 EMA
checkpoint (run 829982) at `.weights/score-qmri.pt` (`/data/weights/score-qmri.pt`
in Docker) or set `MRUI_SCORE_QMRI_WEIGHTS`. Exported scripts need the same weights.

Common settings include CPU or CUDA, coil compression and sensitivity estimation
with Walsh, Inati or ESPIRiT. For noise prewhitening, use an embedded noise scan
or upload a separate noise file.

### Map relaxation times

Choose **Quantitative mapping** and select any image reconstruction. Its usual
settings appear below the selector. Low rank uses the same series axis as the fit.
Select T2 or T2* decay, T1 inversion recovery, T1 saturation recovery or MOLLI.
MOLLI fixes the correction factor `c` at 1.5 by default. Choose **Fit on grid**
for `c` to fit it alongside T1. You can then fix T1 to fit only `c`.
Set the series axis and enter comma-separated times in milliseconds in frame order.
For ordered contrast indices starting at zero, leave the field blank to use TE for
decay or TI for inversion recovery and MOLLI. Always enter saturation times.

Choose a linear or logarithmic grid for each fitted parameter. The product of
the sample counts can be at most 65,536. Provide at least two distinct times
for one fitted parameter and three for two.
Magnitude matching uses absolute values for both measured and simulated signals.
Complex matching needs stable phase across frames and a single coil or shared
sensitivity maps. The series axis becomes a map axis with one map per fitted
parameter, followed by amplitude magnitude (arbitrary units) and relative residual
(error norm divided by signal norm). Zero-signal voxels are zero in every map.

For the [Free.Max knee dataset](https://zenodo.org/records/20516472), extract
the raw files from `Subject11.zip`. Use the published times in set order, including
repeated preparation times. The MOLLI header contains only the last inversion delay.

| Scan | Signal model | Times (ms) |
| --- | --- | --- |
| `t1map_MOLLI_Left.mrd` | T1 MOLLI | `100,1100,2100,3100,180,1180,2180,260,1260,340,1340` |
| `t2map_trufi_Left.mrd` | T2 decay | `0,25,55,0,25,60` |

### Compare results

Open **Compare** and choose the direct reconstruction. Both views share the slice
position, pan and zoom. Adjust each image's contrast independently by dragging
horizontally for window width and vertically for level.

![Wavelet reconstruction on the left and direct reconstruction on the right](.github/compare.png)

## More scans to try

| Dataset | Try this |
| --- | --- |
| [i3M knee](https://zenodo.org/records/20700288) | Open the PD scan shown above. Choose **Linked** and click a point to locate it in all three planes. |
| [IBT brain](https://zenodo.org/records/18847561) | Scroll through the three slices of a single average. |
| [PTB Cartesian](https://zenodo.org/records/15223816) | Compare GRAPPA and iterative SENSE on the integrated mSENSE scan. |

Press **?** for viewer shortcuts. On touchscreens, pinch to zoom and drag with two fingers to pan.

## Export a reconstruction

Choose **Export → Python script**. Save the input and any noise or Pulseq files beside
`reconstruct.py`. Install the dependencies listed in the script and run
`python reconstruct.py` to write `reconstruction.h5` without MRui.
To try different settings, rename `reconstruction.h5`, edit the `Settings` dataclass and rerun the script.

**Export → K-space (MR2)** saves the imaging samples and trajectory before prewhitening
or coil compression. Keep the original input for separate calibration and noise scans.
For the reconstructed image alone, export MR2 HDF5, NumPy, NIfTI or DICOM.

## Development

For live frontend updates, install Node.js and run `npm ci --prefix frontend`, then
`uv run --python 3.14 dev`. Open [localhost:5173](http://localhost:5173).
After frontend changes, run `npm run build --prefix frontend` and commit the updated `mrui/static/` files.

**Add an algorithm** by copying [SENSE](mrui/algorithms/sense.py) and registering an instance in
[IMAGE_ALGORITHMS](mrui/algorithms/images.py). This makes it available both on its own and
for mapping. Keep each method and its settings in one file under
`mrui/algorithms/`. Shared preprocessing, initialization and postprocessing live in [mrui/reconstruction/](mrui/reconstruction/).

**Add a signal model** in [signals.py](mrui/algorithms/signals.py). Subclass
`SignalParams` and add the class to `SIGNAL_MODELS`. Give it a unique literal
`model`, a display label, a timing source (`"te"`, `"ti"` or `None` for manual
times) and an MRtwo operator. The matcher supplies amplitude as the first argument.
Name other fields after the operator's keyword arguments. Field titles become map
labels, so include units. The default `build` passes delays in milliseconds.

Use a `Grid` for a fitted parameter or a number for a fixed one. To let users
switch, follow `MOLLIParams` and declare both types. The field default selects
the initial mode and `json_schema_extra` supplies the alternative grid or fixed
value. The form, map order and exported script follow the model definition.

MRui builds the settings form from Pydantic fields.
See [algorithm forms](frontend/src/components/algorithms/README.md) for conditional settings and custom layouts.

Explore the [API docs](http://localhost:8000/docs) while MRui is running.
For MCP over stdio, run `uv run --isolated --only-group mcp python -m mrui.mcp_server` from the repository root.
