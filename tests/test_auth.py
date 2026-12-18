import os
import sys
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from mrui import dev, users
from mrui.deps import get_huey, server_settings
from mrui.main import app


def test_private_jobs(tmp_path, monkeypatch):
    path = tmp_path / "users.json"
    settings = server_settings()
    monkeypatch.setattr(settings, "inputs_dir", str(tmp_path / "inputs"))
    monkeypatch.setattr(settings, "results_dir", str(tmp_path / "results"))
    monkeypatch.setattr(get_huey(), "enqueue", lambda task: None)
    client = TestClient(app, base_url="https://testserver")
    assert client.get("/api/session").json() is None
    monkeypatch.setattr(settings, "users_file", path)
    assert client.get("/api/jobs").status_code == 401
    assert client.post("/api/jobs").status_code == 401

    monkeypatch.setenv("MRUI_USERS_FILE", str(path))

    def manage(action, name, password="test-password"):
        monkeypatch.setattr(sys, "argv", ["mrui.users", action, name])
        monkeypatch.setattr(users, "getpass", lambda prompt: password)
        users.main()

    def sign_in(name, password="test-password"):
        credentials = {"username": name, "password": password}
        assert client.post("/api/login", json=credentials).status_code == 204
        assert client.get("/api/session").json() == name

    manage("add", "alice")
    with pytest.raises(SystemExit):
        manage("add", "alice", "different")
    sign_in("alice")
    assert (
        client.post(
            "/api/login", json={"username": "alice", "password": "incorrect"}
        ).status_code
        == 401
    )
    response = client.post("/api/jobs", files={"file": ("scan.h5", b"private")})
    job_id = response.json()["job"]["id"]
    job = f"/api/jobs/{job_id}"
    assert client.get(f"{job}/input").content == b"private"
    assert (
        client.post("/api/logout", headers={"origin": "https://other.test"}).status_code
        == 403
    )
    token = client.cookies["mrui_session"]
    assert token not in path.read_text() and "test-password" not in path.read_text()
    assert client.post("/api/logout").status_code == 204
    assert users.session(path, token) is None

    manage("add", "bob")
    sign_in("bob")
    assert client.get("/api/jobs").json()["jobs"] == []
    for suffix in ("", "/input", "/script", "/kspace", "/download"):
        assert client.get(job + suffix).status_code == 404
    assert client.post("/api/jobs", data={"source_job_id": job_id}).status_code == 404
    assert client.post(f"{job}/abort").status_code == 404
    assert client.delete(job).status_code == 404
    manage("remove", "bob")
    assert client.get("/api/jobs").status_code == 401
    sign_in("alice")
    assert client.get(f"{job}/input").content == b"private"
    manage("passwd", "alice", "changed-password")
    assert client.get("/api/jobs").status_code == 401
    sign_in("alice", "changed-password")
    assert client.get(f"{job}/input").content == b"private"
    path.write_text("{")
    assert client.get("/api/jobs").status_code == 401
    path.unlink()
    assert client.get("/api/jobs").status_code == 401


@pytest.mark.parametrize("username", [None, "terra"])
def test_single_user_login(monkeypatch, tmp_path, username):
    expected = username or "mrui"

    def run(mode):
        server_settings.cache_clear()
        client = TestClient(app)
        assert client.get("/api/jobs").status_code == 401
        credentials = {"username": expected, "password": "test-password"}
        assert client.post("/api/login", json=credentials).status_code == 204
        assert client.get("/api/session").json() == expected
        assert client.get("/api/jobs").status_code == 200
        return 0

    monkeypatch.setattr(dev, "_run", run)
    with patch.dict(
        os.environ,
        MRUI_PASSWORD="test-password",
        MRUI_RESULTS_DIR=str(tmp_path),
    ):
        if username is None:
            os.environ.pop("MRUI_USERNAME", None)
        else:
            os.environ["MRUI_USERNAME"] = username
        try:
            dev.main(["prod"])
        finally:
            server_settings.cache_clear()
