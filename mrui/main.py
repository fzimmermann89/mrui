from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.gzip import GZipMiddleware

from mrui.api import algorithms, jobs, kspace, results

app = FastAPI(title="mrui")
app.add_middleware(GZipMiddleware, minimum_size=1000)
for router in (algorithms.router, jobs.router, results.router, kspace.router):
    app.include_router(router, prefix="/api")


class HealthResponse(BaseModel):
    status: str


@app.get("/api/health", response_model=HealthResponse, operation_id="health")
def health() -> HealthResponse:
    """Return API health status."""
    return HealthResponse(status="ok")


# Register the UI last so API routes take precedence.
app.mount("/", StaticFiles(directory=Path(__file__).with_name("static"), html=True), name="ui")
