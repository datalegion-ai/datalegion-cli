"""Shared fixtures for all tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx
import pytest

from datalegion_cli.client import LegionClient
from tests._conventions import refuse_network_beyond_this_machine

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _no_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reaches a host beyond this machine, but a live one: it calls our API on purpose."""
    if request.node.get_closest_marker("live") is None:
        refuse_network_beyond_this_machine(monkeypatch)


@pytest.fixture(autouse=True)
def _no_saved_settings(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Each test but a live one has its own settings, never this machine's or another test's."""
    if request.node.get_closest_marker("live") is None:
        monkeypatch.setattr("datalegion_cli.config.CONFIG_DIR", tmp_path)
        monkeypatch.setattr("datalegion_cli.config.CONFIG_FILE", tmp_path / "config.toml")


@pytest.fixture
def tmp_config_dir(tmp_path, monkeypatch):
    """Return this test's own settings folder, which subprocesses use too."""
    monkeypatch.setenv("LEGION_CONFIG_DIR", str(tmp_path))
    # CI sets the SDKs' variable for its live tests; the CLI reads it last, after the saved key
    monkeypatch.delenv("DATALEGION_API_KEY", raising=False)
    return tmp_path


@pytest.fixture
def mock_api_key(monkeypatch):
    """Provide a fake API key via env so the client doesn't raise."""
    monkeypatch.setenv(
        "LEGION_API_KEY",
        "legion_test1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcd",
    )
    return "legion_test1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcd"


def make_response(
    status_code: int = 200,
    json_body: Any = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """Build a fake httpx.Response."""
    hdrs = {"content-type": "application/json"}
    if headers:
        hdrs.update(headers)
    return httpx.Response(
        status_code=status_code,
        json=json_body or {},
        headers=hdrs,
    )


@pytest.fixture
def mock_client(mock_api_key):
    """Return a LegionClient with a mocked transport (no real HTTP)."""
    client = LegionClient(base_url="https://test.api.local", api_key=mock_api_key)
    return client
