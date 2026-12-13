# <img src="frontend/public/logo.svg" width="32" alt=""> MRui

MRui is a web interface for MRI reconstruction with [MRtwo](https://github.com/fzimmermann89/mr2).
Inspect k-space, compare results and export a standalone Python script to repeat a reconstruction.

![Linked views of an i3M knee scan in MRui](.github/result.png)

## Quick start

Install [uv](https://docs.astral.sh/uv/) and Node.js, then run these commands from the repository root.

```sh
npm ci --prefix frontend
uv run --python 3.14 dev
```

Open [localhost:5173](http://localhost:5173). Upload an ISMRMRD or MR2 file and select **Run reconstruction**.
Try the [i3M knee dataset](https://zenodo.org/records/20700288) shown above.

`uv run prod` starts the worker and API (port 8000) without the web UI.
For MCP, run `uv run --isolated --only-group mcp python -m mrui.mcp_server` alongside the API.

## Add an algorithm

Copy [SENSE](mrui/algorithms/sense.py) and register an instance in [ALGORITHMS](mrui/algorithms/__init__.py).
MRui generates the settings form from Pydantic fields. Refresh the API types with `npm run typegen --prefix frontend`.
For a custom layout, see
[SenseForm](frontend/src/components/algorithms/SenseForm.tsx) and the [form registry](frontend/src/components/algorithms/registry.ts).
