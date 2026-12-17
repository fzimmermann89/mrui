from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, SecretStr

from mrui import users
from mrui.deps import server_settings

router = APIRouter()
COOKIE = "mrui_session"


class Credentials(BaseModel):
    username: str
    password: SecretStr


@router.post("/login", status_code=204)
def login(credentials: Credentials, request: Request, response: Response) -> None:
    path = server_settings().users_file
    if not path:
        raise HTTPException(404)
    token = users.login(
        path, credentials.username, credentials.password.get_secret_value()
    )
    if not token:
        raise HTTPException(401, "Incorrect username or password")
    response.set_cookie(
        COOKIE,
        token,
        max_age=users.SESSION_SECONDS,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
        path="/api",
    )


@router.get("/session")
def current_user(request: Request) -> str | None:
    return request.state.username


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    path = server_settings().users_file
    if path:
        users.logout(path, request.cookies[COOKIE])
    response.delete_cookie(COOKIE, path="/api")
