from functools import lru_cache

from fastapi import Request
from huey import SqliteHuey

from mrui.queue import get_huey_client
from mrui.settings import Settings


@lru_cache
def server_settings() -> Settings:
    return Settings()


def get_settings(request: Request) -> Settings:
    return request.state.settings


def get_huey() -> SqliteHuey:
    return get_huey_client()
