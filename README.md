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

Upload an ISMRMRD or MR2 measurement, or paste a public Zenodo file link and click **Load**.
For ZIP archives, extract the scan first. Choose **Direct reconstruction** and click **Run reconstruction**.
Jobs run in the background. You can close the tab and return later.

MRui stores jobs under `/tmp/mrui` by default. To keep scans and results across reboots,
set `MRUI_INPUTS_DIR` and `MRUI_RESULTS_DIR` to persistent directories before starting the server.

## Try a radial scan

Use the 96-spoke scan from the [PTB radial dataset](https://zenodo.org/records/14617082).
Open **K-space** and switch from **Readouts** to **Samples** to see where each measurement
falls in k-space. Choose **Trajectory** to follow a single spoke.

![Magnitude of one coil's samples along 96 radial spokes](.github/kspace.png)

### Change the reconstruction

Choose **Reconstruct again** to reuse the input. Select **Wavelet** and run the job with
the defaults (regularization `0.005`, `60` iterations). The original result stays available.

![Wavelet reconstruction settings for the PTB scan](.github/new_job.png)

You can also try iterative SENSE, GRAPPA, TV, [TGV](https://github.com/fzimmermann89/mr2/blob/v0.261213/examples/scripts/tgv_reconstruction.py)
or plug-and-play with SNRAware-small. To compare TV and TGV on the knee scan above,
use **Reconstruct again** and change the algorithm. TGV lets you adjust the penalty
on changes in slope with **Second-order weight ratio**.
GRAPPA needs Cartesian data with enough calibration samples. SNRAware downloads and
caches its weights on first use.

Common settings include CPU or CUDA, coil compression and sensitivity estimation
with Walsh, Inati or ESPIRiT. For noise prewhitening, use an embedded noise scan
or upload a separate noise file.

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

For the reconstructed image alone, export MR2 HDF5, NumPy, NIfTI or DICOM.

## Development

For live frontend updates, install Node.js and run `npm ci --prefix frontend`, then
`uv run --python 3.14 dev`. Open [localhost:5173](http://localhost:5173).
After frontend changes, run `npm run build --prefix frontend` and commit the updated `mrui/static/` files.

**Add an algorithm** by copying [SENSE](mrui/algorithms/sense.py) and registering an instance in
[ALGORITHMS](mrui/algorithms/__init__.py). Keep each method and its settings in one file under
`mrui/algorithms/`. Shared preprocessing and initialization live in [mrui/reconstruction/](mrui/reconstruction/).

MRui builds the settings form from Pydantic fields.
For a custom form, see [SenseForm](frontend/src/components/algorithms/SenseForm.tsx) and the
[form registry](frontend/src/components/algorithms/registry.ts).

Explore the [API docs](http://localhost:8000/docs) while MRui is running.
For MCP over stdio, run `uv run --isolated --only-group mcp python -m mrui.mcp_server` from the repository root.
