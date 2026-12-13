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

## How it works

You POST a file to `/api/jobs` with algorithm parameters. The backend:
1. Saves your input file
2. Creates a job record (JSON on disk)
3. Enqueues it with Huey
4. Returns a job ID

The worker picks it up, runs the reconstruction, writes an H5 file, and updates the job status. The frontend polls job status and displays results.

**Key files:**
- `mrui/main.py` - HTTP API
- `mrui/jobs.py` - Worker task that runs reconstructions
- `mrui/algorithms/` - Algorithm definitions and registry
- `mrui/storage.py` - Reading/writing job metadata

## Reconstructions

Direct and iterative SENSE use MRtwo's built-in reconstructions. All methods
support Walsh, Inati and ESPIRiT sensitivity estimation or separate coil images.
ESPIRiT uses central calibration data. For ISMRMRD HDF5 measurements
marked as embedded calibration, MRui reads calibration lines separately.

## Reconstruction scripts

The worker loads ISMRMRD HDF5, ISMRMRD streams and MR2 k-space files with
`KData.from_file`. MR2 inputs carry their own trajectory. The worker saves the
returned `IData` as MR2 HDF5. Use H5 for the image and header or NumPy for the image tensor.

To add a reconstruction, create a module such as `mrui/algorithms/compressed.py`.

```python
from typing import Literal

from mr2.algorithms.reconstruction import DirectReconstruction
from mr2.data import IData, KData
from pydantic import Field

from mrui.algorithms.base import AlgorithmParamsBase, ReconstructionAlgorithm, ReconstructionTask


class CompressedParams(AlgorithmParamsBase, frozen=True):
    algorithm: Literal["compressed"] = "compressed"
    coils: int = Field(default=2, ge=1, description="Number of virtual coils")


class CompressedAlgorithm(ReconstructionAlgorithm[CompressedParams]):
    name = "Coil compression"
    description = "Compress receiver coils before direct reconstruction"
    params_model = CompressedParams

    def run(self, task: ReconstructionTask, kdata: KData, params: CompressedParams) -> IData:
        compressed = kdata.compress_coils(params.coils)
        reconstruction = DirectReconstruction(compressed, csm=params.csm_algorithm.resolve(compressed))
        return reconstruction(compressed)
```

Register one instance in `mrui/algorithms/__init__.py`.

```python
from mrui.algorithms.compressed import CompressedAlgorithm

ALGORITHMS = (*ALGORITHMS, CompressedAlgorithm())  # before building the lookup table
```

Call `algorithm.run(task, kdata, params)` to work with in-memory data. Calling
`algorithm(task, params)` also loads the input and saves the result. Keep the
algorithm ID stable because saved jobs use it. Give every parameter a default.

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
| `MRUI_INPUTS_DIR` | `/tmp/mrui/inputs` | Where uploaded files go |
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
