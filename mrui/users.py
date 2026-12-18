"""Local accounts and sessions in one private JSON file."""

import argparse
import hashlib
import json
import os
import secrets
import time
from contextlib import contextmanager
from fcntl import LOCK_EX, flock
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, TypedDict

from pydantic import Field, TypeAdapter

from mrui.settings import Settings

SESSION_SECONDS = 12 * 60 * 60


def _password_hash(password: str, salt: str) -> str:
    return hashlib.scrypt(
        password.encode(),
        salt=bytes.fromhex(salt),
        n=2**15,
        r=8,
        p=3,
        maxmem=64 * 1024**2,
    ).hex()


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Account(TypedDict):
    id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    salt: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    scrypt: Annotated[str, Field(pattern=r"^[a-f0-9]{128}$")]
    sessions: dict[str, int]


_accounts = TypeAdapter(dict[str, Account])


def _read(path: Path) -> dict[str, Account]:
    try:
        return _accounts.validate_json(path.read_bytes(), strict=True)
    except FileNotFoundError:
        return {}


@contextmanager
def _edit(path: Path):
    # The directory stays stable when we atomically replace the account file.
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        flock(directory_fd, LOCK_EX)
        accounts = _read(path)
        yield accounts
        with TemporaryDirectory(dir=path.parent) as directory:
            tmp = Path(directory) / "users.json"
            tmp.write_text(json.dumps(accounts, indent=2) + "\n")
            tmp.chmod(0o600)
            tmp.replace(path)
    finally:
        os.close(directory_fd)


def login(path: Path, username: str, password: str) -> str | None:
    try:
        account = _read(path).get(username)
    except (OSError, ValueError):
        return None
    digest = _password_hash(password, account["salt"] if account else "00" * 16)
    if not account or not secrets.compare_digest(account["scrypt"], digest):
        return None
    token = secrets.token_urlsafe(32)
    with _edit(path) as accounts:
        current = accounts.get(username)
        if not current or current["scrypt"] != digest:
            return None
        now = int(time.time())
        current["sessions"] = {
            key: expiry for key, expiry in current["sessions"].items() if expiry > now
        }
        current["sessions"][_digest(token)] = now + SESSION_SECONDS
    return token


def session(path: Path, token: str) -> tuple[str, str] | None:
    key = _digest(token)
    try:
        accounts = _read(path)
    except (OSError, ValueError):
        return None
    for username, account in accounts.items():
        if account["sessions"].get(key, 0) > time.time():
            return username, account["id"]
    return None


def logout(path: Path, token: str) -> None:
    key = _digest(token)
    with _edit(path) as accounts:
        for account in accounts.values():
            account["sessions"].pop(key, None)


def new_account(password: str, user_id: str | None = None) -> Account:
    salt = secrets.token_hex(16)
    return Account(
        id=user_id or secrets.token_hex(16),
        salt=salt,
        scrypt=_password_hash(password, salt),
        sessions={},
    )


def single_user(path: Path, username: str, password: str) -> None:
    with _edit(path) as accounts:
        accounts[username] = new_account(password)


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage local MRui accounts")
    parser.add_argument("action", choices=["add", "passwd", "remove"])
    parser.add_argument("username")
    args = parser.parse_args()
    path = Settings().users_file
    if not path:
        parser.error("Set MRUI_USERS_FILE to the account file path first")
    name = args.username
    if not name.strip():
        parser.error("Username cannot be empty")
    password = None
    if args.action != "remove":
        action = "Add user" if args.action == "add" else "Change password for"
        print(f"{action} {name}")
        password = getpass("New password: ")
        if not password or password != getpass("Repeat password: "):
            parser.error("Passwords must match and cannot be empty")

    try:
        with _edit(path) as accounts:
            account = accounts.get(name)
            if args.action == "add" and account:
                parser.error(
                    f"{name} already exists. Use passwd to change the password"
                )
            if args.action != "add" and not account:
                parser.error(f"Unknown user {name}")
            if password is None:
                del accounts[name]
                return

            accounts[name] = new_account(password, account["id"] if account else None)
    except (OSError, ValueError):
        parser.error(f"Cannot read or update account file {path}")


if __name__ == "__main__":
    main()
