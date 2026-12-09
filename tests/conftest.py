"""Offline tests never see the developer's .env or exported keys; `live` tests keep real access."""

import os

import pytest

from agent import settings

_CONFIG_PREFIXES = ("SHOPPER_", "ANTHROPIC_", "GOOGLE_", "GEMINI_", "LANGSMITH_", "LANGCHAIN_")


@pytest.fixture(autouse=True)
def isolated_settings(request, monkeypatch):
    if request.node.get_closest_marker("live"):
        yield
        return
    monkeypatch.setitem(settings.Settings.model_config, "env_file", None)
    for name in list(os.environ):
        if name.startswith(_CONFIG_PREFIXES):
            monkeypatch.delenv(name)
    settings.get_settings.cache_clear()
    yield
    settings.get_settings.cache_clear()


@pytest.fixture(scope="session")
def shop():
    """The real FreshCart on a free local port, shared by the test session; tests call shop.reset(**chaos)."""
    from tests.shop_server import ShopServer

    with ShopServer() as server:
        yield server
