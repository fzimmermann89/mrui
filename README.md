# <img src="frontend/public/logo.svg" width="32" vertical-align="middle"> MRui


A web UI for running [MRtwo](https://github.com/fzimmermann89/mr2) reconstructions. Upload data, pick an algorithm, get results. Uses Huey for background jobs so you can queue up work and come back later.

## Quick start

Use Python 3.12–3.14 with the locked PyTorch packages. On a machine with a newer default Python, run `uv sync --python 3.14` first.

```bash
# Everything (API + worker + frontend)
uv run dev

# Just API + worker (no frontend dev server)
uv run prod
```

Then open http://localhost:5173 (dev) or http://localhost:8000 (prod).

<table>
  <tr>
    <td><img src=".github/new_job.png" height="280" alt="New job" /></td>
    <td><img src=".github/result.png" height="280" alt="Result" /></td>
  </tr>
  <tr>
    <td align="center">New job</td>
    <td align="center">Result</td>
  </tr>
</table>

## Optional MCP server

Start MRui with `uv run prod`. From the repository root, use this command
as your MCP client's stdio server. It installs only the MCP dependency group.

```bash
uv run --isolated --only-group mcp python -m mrui.mcp_server
```

The server connects to `127.0.0.1:8000`. Set `MRUI_PORT` for both processes
if you use another port. Use `list_jobs()` to find an existing measurement and
`reconstruct_again(job_id=..., algorithm="tv")` to try another reconstruction.
The tools accept no file paths or URLs.

Call `list_algorithms()` to see the settings for each method. Pass the new job
`id` to `job_status(job_id=...)` and, once finished, `result_links(job_id=...)`
for local download links. Use `cancel_job(job_id=...)` to stop a pending or
running job.

## How it works

Submit a file to `/api/jobs` using multipart form data. Send the algorithm ID
in `algorithm` and the other settings as a JSON object in `params`.
The backend follows these steps.
1. Saves your input file
2. Creates a job record (JSON on disk)
3. Enqueues it with Huey
4. Returns a job ID

The worker picks it up, runs the reconstruction, writes an H5 file, and updates the job status. The frontend polls job status and displays results.

**Key files:**
- `mrui/main.py` - FastAPI application
- `mrui/api/` - Algorithms, jobs, results and k-space routes
- `mrui/jobs.py` - Worker task that runs reconstructions
- `mrui/algorithms/` - Algorithm definitions and registry
- `mrui/storage.py` - Reading/writing job metadata

## Reconstructions

Direct and iterative SENSE use MRtwo's built-in reconstructions. All methods
support Walsh, Inati and ESPIRiT sensitivity estimation or separate coil images.
ESPIRiT and GRAPPA use central calibration data. For ISMRMRD HDF5 measurements
marked as embedded calibration, MRui reads calibration lines separately.

- **Wavelet** uses a Daubechies-2 wavelet penalty.
- **TV** penalizes the magnitude of the spatial gradient.
- **TGV** uses second-order total generalized variation. The ratio controls
  the weight on the symmetrized gradient relative to the first-order term.
- **GRAPPA** requires Cartesian data with a shared sampling pattern and
  enough calibration samples for the selected kernel.
- **Plug-and-play** uses the pretrained SNRAware-small model on each complex
  image plane and a CG data consistency solve after each denoising step.

Wavelet, TV and TGV use PDHG in 2D for separate slices and in 3D for volumes.
Their regularization weights and the plug-and-play noise level are relative
to the 99th percentile of the initial CG image magnitude. The default 2%
noise level is a starting point, not an estimate from scanner noise data.

### SNRAware-small weights

On first use, the worker and exported scripts download the
[official Microsoft checkpoint](https://huggingface.co/microsoft/SNRAware/blob/2e42c3d3581fabb9b7472f65b04417ae9112a368/small/snraware_small_model.pts),
verify its SHA-256 and convert it to MRtwo format. They reuse the converted
weights at `.weights/snraware_small.pt` relative to the working directory.
Set `MRUI_SNRAWARE_WEIGHTS` to choose another cache file. For offline use,
point it to an existing converted state dictionary.

## Trying real data

Extract individual `.h5` or `.mrd` scans from the Zenodo archives before upload.
Start with **Direct reconstruction**. **Automatic** uses the last ISMRMRD HDF5
measurement's Cartesian encoding if declared, otherwise it reads stored
coordinates. For Cartesian streams or missing trajectory metadata, select
**Cartesian** manually. MR2 files always use their own trajectory.

| Sample | What to try |
| --- | --- |
| PTB [radial](https://zenodo.org/records/14617082) and [Cartesian](https://zenodo.org/records/15223816) | Compare 24, 96 and 402 spokes, or try iterative SENSE on the integrated mSENSE scan. |
| [IBT brain](https://zenodo.org/records/18847561) | Open one average and step through the three slices. |
| [OSI² ONE brain](https://zenodo.org/records/19661402) | Choose **Cartesian** for the partial Fourier scans, then **Linked** for the 3D volume. |
| [i3M knee](https://zenodo.org/records/20700288) and [Free.Max knee](https://zenodo.org/records/20516472) | Try the PD scans. For Free.Max use the standard raw data without Deep Resolve. |

## Viewing results

Scroll over an image or drag the slider to step through slices. For a 3D volume,
choose **Linked** and click a point to see the same voxel in all
three planes. The axes follow the stored image array. Pixel spacing comes from
the image header. A multi-slice 2D acquisition stays a stack of separate images.
Use the additional controls to select a contrast, repetition or other index.

Drag horizontally to change window width and vertically to change level.
Shift-drag a rectangle to window its pixels. The histogram shows the current
volume or slice stack. **Auto** uses the 1st and 99th percentiles, **Robust**
uses 0.1 and 99.9, **Full** uses the extrema and **Zero** starts at zero.
Phase defaults to −π through π radians. Manual limits stay fixed across slices.

Right-drag or Ctrl-scroll to zoom around the pointer. Middle-drag or hold
Space and drag to pan. Double-click or press **0** to fit. In both viewers,
press **M** or **P** for magnitude or phase, **+** and **−** to zoom, and
**?** for the shortcuts available in the current view. Hover over a dotted
setting label or focus it with Tab to read its explanation.
**Smooth** changes display interpolation only. Hover values always come from
the source pixel.

Magnitude defaults to root-sum-of-squares (RSS). For separate coils, choose
one coil to inspect its complex values. Switching from RSS to phase, real or
imaginary selects the first coil.

### Inspecting the measurement

Choose **K-space** to inspect the input, even while a job is running or after it
fails. Scroll to step through the selected dimension. Magnitude is in dB relative
to the peak of each plane. Phase is in radians. Hover to inspect a sample.

Cartesian scans with unambiguous grid positions show missing lines as gaps.
Other scans show readouts by sample index. Choose **Samples** to place
measurements at their kx and ky positions. Empty locations stay blank.
Where samples share a pixel, the strongest magnitude and its phase are shown.
Choose **Trajectory** to see their
kx and ky coordinates at equal scale. Hover or scroll to highlight a readout.
On large planes, each reduced pixel shows the strongest sample in its block
and the phase of that same sample.

## Reconstruction scripts

Choose **Export → Python script** on a finished job. Download the original input
and any noise or Pulseq files into the same folder as `reconstruct.py`. The
script lists the package versions and exposes the job settings in a dataclass.
The script records the trajectory source chosen for the input and whether the
header identifies embedded calibration. It does not repeat automatic detection.
Run `python reconstruct.py` to write `reconstruction.h5` without an MRui server
or installation.

The worker loads ISMRMRD HDF5, ISMRMRD streams and MR2 k-space files with
`KData.from_file`. MR2 inputs carry their own trajectory. The worker saves the
returned `IData` as MR2 HDF5. Use H5 for the image and header or NumPy for the image tensor.

To add a reconstruction, create a module such as `mrui/algorithms/compressed.py`.

```python
from typing import Literal

from mr2.algorithms.reconstruction import DirectReconstruction
from mr2.data import IData, KData
from pydantic import Field

from mrui.algorithms.base import AlgorithmParamsBase, ReconstructionAlgorithm, ReconstructionContext, coil_sensitivities


class CompressedParams(AlgorithmParamsBase, frozen=True):
    algorithm: Literal["compressed"] = "compressed"
    coils: int = Field(default=2, ge=1, description="Number of virtual coils")


class CompressedAlgorithm(ReconstructionAlgorithm[CompressedParams]):
    name = "Coil compression"
    description = "Compress receiver coils before direct reconstruction"
    params_model = CompressedParams

    def run(
        self, kdata: KData, params: CompressedParams,
        context: ReconstructionContext = ReconstructionContext(),
    ) -> IData:
        compressed = kdata.compress_coils(params.coils)
        reconstruction = DirectReconstruction(compressed, csm=coil_sensitivities(params.csm_algorithm, compressed))
        return reconstruction(compressed)
```

Register one instance in `mrui/algorithms/__init__.py`.

```python
from mrui.algorithms.compressed import CompressedAlgorithm

ALGORITHMS = (*ALGORITHMS, CompressedAlgorithm())  # before building the lookup table
```

Call `algorithm.run(kdata, params)` with prepared k-space in a notebook.
For file input, `algorithm(path, params)` also loads the measurement and applies
the selected preprocessing. Both return `IData`. The worker saves the result.
Keep the algorithm ID stable because saved jobs use it. Give every parameter a default.

For standalone export, keep numerical helper methods on the solver or use
module-level functions. Import shared functions directly from a numerical
module under `mrui.algorithms`. The exporter includes one level of shared
modules. Keep those modules independent of the web app and worker.

### Settings UI

Restart the API and worker and run `npm run typegen` in `frontend/`.
The default form reads numbers, booleans, strings and string enums from
`/api/algorithms`. Set labels, descriptions and inclusive numeric bounds with
Pydantic `Field`.

For a custom layout or a structured parameter, copy
`frontend/src/components/algorithms/SenseForm.tsx`. Bind controls with
`register("params.coils", { valueAsNumber: true })` and add
`compressed: CompressedForm` to `customForms` in the adjacent `registry.ts`.
The custom component owns all algorithm-specific controls. The parent still
renders trajectory, Pulseq upload and coil sensitivity settings.

## Configuration

All env vars start with `MRUI_`:

| Variable | Default | What it does |
|----------|---------|--------------|
| `MRUI_HOST` | `0.0.0.0` | API bind address |
| `MRUI_PORT` | `8000` | API port |
| `MRUI_INPUTS_DIR` | `/tmp/mrui/inputs` | Each job stores its inputs under `{job_id}/{filename}` |
| `MRUI_RESULTS_DIR` | `/tmp/mrui/results` | Where results and job metadata go |
| `MRUI_QUEUE_DB_PATH` | `/tmp/mrui/queue/huey.db` | Huey SQLite database |
| `MRUI_API_WORKERS` | `1` (dev) / `2` (prod) | Uvicorn workers |

## Development

Backend:
```bash
uv run ruff check .      # Lint
uv run pyright mrui      # Type check
uv run pytest            # Run tests
```

Frontend:
```bash
cd frontend
npm run typegen          # Regenerate API types from backend
npm run lint             # ESLint
npm run build            # Production build
```
