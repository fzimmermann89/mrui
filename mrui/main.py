from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.gzip import GZipMiddleware

from mrui import users
from mrui.api import algorithms, auth, jobs, kspace, results
from mrui.deps import server_settings

app = FastAPI(title="mrui")
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def user_workspace(
    request: Request, call_next: RequestResponseEndpoint
) -> Response:
    """Authenticate before parsing uploads and scope every job path to the account."""
    settings = server_settings()
    request.state.username = None
    request.state.settings = settings
    if not settings.auth_file:
        return await call_next(request)
    path = request.scope["path"].removeprefix(request.scope.get("root_path", ""))
    if not path.startswith("/api/"):
        return await call_next(request)

    if request.method not in {"GET", "HEAD"}:
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Invalid origin"}, status_code=403)

    if path not in {"/api/login", "/api/health"}:
        token = request.cookies.get(auth.COOKIE)
        account = (
            await run_in_threadpool(users.session, settings.auth_file, token)
            if token
            else None
        )
        if not account:
            return JSONResponse({"detail": "Sign in required"}, status_code=401)
        username, user_id = account
        request.state.username = username
        if settings.users_file:
            request.state.settings = settings.model_copy(
                update={
                    "inputs_dir": str(Path(settings.inputs_dir) / user_id),
                    "results_dir": str(Path(settings.results_dir) / user_id),
                }
            )

    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


for router in (
    auth.router,
    algorithms.router,
    jobs.router,
    results.router,
    kspace.router,
):
    app.include_router(router, prefix="/api")


class HealthResponse(BaseModel):
    status: str


@app.get("/api/health", response_model=HealthResponse, operation_id="health")
def health() -> HealthResponse:
    """Return API health status."""
    return HealthResponse(status="ok")


# Register the UI last so API routes take precedence.
app.mount(
    "/", StaticFiles(directory=Path(__file__).with_name("static"), html=True), name="ui"
)
