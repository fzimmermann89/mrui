"""Optional stdio tools for a local MRui API."""

import json
import os
from typing import Any
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP

server = FastMCP("MRui")
api = httpx.Client(
    base_url=f"http://127.0.0.1:{int(os.getenv('MRUI_PORT', '8000'))}/api/",
    trust_env=False,
    timeout=60,
)


def _request(
    method: str, path: str, data: dict[str, Any] | None = None
) -> dict[str, Any]:
    response = api.request(method, path, data=data)
    if response.status_code == 401 and (username := os.getenv("MRUI_USERNAME")):
        api.post(
            "login",
            json={"username": username, "password": os.environ["MRUI_PASSWORD"]},
        ).raise_for_status()
        response = api.request(method, path, data=data)
    if response.is_client_error:
        raise ValueError(response.json()["detail"])
    return response.raise_for_status().json()


@server.tool()
def list_algorithms() -> dict[str, Any]:
    """List reconstruction algorithms, default parameters and setting constraints."""
    return _request("GET", "algorithms")


@server.tool()
def job_status(job_id: UUID) -> dict[str, Any]:
    """Get job progress, errors and result availability."""
    return _request("GET", f"jobs/{job_id}")


@server.tool()
def list_jobs() -> list[dict[str, Any]]:
    """Find existing jobs and inputs available for reconstruction."""
    jobs = _request("GET", "jobs")["jobs"]
    keys = ("id", "name", "algorithm", "status", "input_available")
    return [{key: job[key] for key in keys} for job in jobs]


@server.tool()
def reconstruct_again(
    job_id: UUID,
    algorithm: str | None = None,
    params: dict[str, Any] | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """Reuse a job's input. Override its settings or select a new algorithm with fresh defaults."""
    source = job_status(job_id)
    algorithm = algorithm or source["algorithm"]
    settings = source["params"].copy() if algorithm == source["algorithm"] else {}
    settings.pop("algorithm", None)
    settings.pop("noise_filename", None)
    settings.pop("pulseq_filename", None)
    solver = (params or {}).get("reconstruction")
    if (
        settings
        and algorithm == "quantitative"
        and solver
        and solver != settings.get("reconstruction")
    ):
        # Match the form: keep mapping settings and shared fields supported by the new solver.
        keep = {"signal_model"}
        for item in list_algorithms()["algorithms"]:
            if item["id"] == algorithm:
                keep.update(field["key"] for field in item["fields"])
            elif item["id"] == solver:
                keep.update(
                    field["key"]
                    for field in item["fields"]
                    if field["group"] == "preprocessing"
                )
        settings = {key: value for key, value in settings.items() if key in keep}
    settings.update(params or {})
    response = _request(
        "POST",
        "jobs",
        data={
            "source_job_id": str(job_id),
            "algorithm": algorithm,
            "params": json.dumps(settings),
            "name": name or source["name"],
        },
    )
    return response["job"]


@server.tool()
def cancel_job(job_id: UUID) -> dict[str, Any]:
    """Request cancellation of a queued or running job."""
    return _request("POST", f"jobs/{job_id}/abort")


@server.tool()
def result_links(job_id: UUID) -> dict[str, str]:
    """Return local download URLs. Private jobs require browser sign-in at 127.0.0.1."""
    job = job_status(job_id)
    if not job["result_available"]:
        raise ValueError(f"Result unavailable (job status: {job['status']})")
    links = {
        fmt: f"{api.base_url}jobs/{job_id}/download?format={fmt}"
        for fmt in job["available_formats"]
    }
    if job["input_available"]:
        links["kspace"] = f"{api.base_url}jobs/{job_id}/kspace.mr2"
    return links


if __name__ == "__main__":
    server.run(transport="stdio")
