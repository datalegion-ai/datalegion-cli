"""Retries (``retries``, ``LEGION_RETRIES``) and the exit codes scripts act on. No live API."""

from __future__ import annotations

import httpx
import pytest
from typer.testing import CliRunner

from datalegion_cli import client as client_mod
from datalegion_cli.client import APIError, LegionClient
from datalegion_cli.main import app

runner = CliRunner()


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Sleeps recorded, never slept; the clock moves by each one."""
    slept: list[float] = []
    now = [1000.0]
    monkeypatch.setattr(client_mod.time, "monotonic", lambda: now[0])

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(client_mod.asyncio, "sleep", sleep)
    return slept


def _client(monkeypatch, steps, retries: int, retry_after: str | None = None, timeout=60.0):
    """A client whose transport gives each status in turn ("refused" fails to connect)."""
    monkeypatch.setenv("LEGION_RETRIES", str(retries))
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        step = steps[min(len(calls), len(steps) - 1)]
        calls.append(1)
        if step == "refused":
            raise httpx.ConnectError("Connection refused", request=request)
        headers = {"Retry-After": retry_after} if retry_after else {}
        return httpx.Response(step, json={"ok": step == 200, "error": "x"}, headers=headers)

    client = LegionClient(base_url="https://test.api.local", api_key="legion_k", timeout=timeout)
    client._client = httpx.AsyncClient(
        base_url="https://test.api.local", transport=httpx.MockTransport(handler)
    )
    return client, calls


@pytest.mark.parametrize("first", [429, 503, "refused"])
async def test_off_by_default(first, monkeypatch, waits, tmp_config_dir) -> None:
    client, calls = _client(monkeypatch, [first, 200], retries=0)
    with pytest.raises(APIError):
        await client.request("GET", "/credits/balance")
    assert (len(calls), waits) == (1, [])


@pytest.mark.parametrize("first", [429, 503, "refused"])
async def test_a_429_a_503_and_a_refusal_are_tried_again(first, monkeypatch, waits, tmp_config_dir):
    client, calls = _client(monkeypatch, [first, first, 200], retries=2)
    assert await client.request("GET", "/credits/balance") == {"ok": True, "error": "x"}
    assert (len(calls), waits) == (3, [1.0, 2.0])


@pytest.mark.parametrize("status", [500, 502, 504, 408, 402, 400])
async def test_an_answer_that_may_have_been_charged_is_final(
    status, monkeypatch, waits, tmp_config_dir
):
    client, calls = _client(monkeypatch, [status, 200], retries=2)
    with pytest.raises(APIError):
        await client.request("GET", "/credits/balance")
    assert (len(calls), waits) == (1, [])


async def test_retry_after_and_the_timeout(monkeypatch, waits, tmp_config_dir) -> None:
    """A 429 asking for 42 seconds with a 10-second timeout: the error at once."""
    client, calls = _client(monkeypatch, [429, 200], retries=2, retry_after="42", timeout=10.0)
    with pytest.raises(APIError):
        await client.request("GET", "/credits/balance")
    assert (len(calls), waits) == (1, [])
    client, calls = _client(monkeypatch, [429, 200], retries=2, retry_after="7")
    await client.request("GET", "/credits/balance")
    assert waits == [7.0]


async def test_a_wait_over_a_minute_is_none(monkeypatch, waits, tmp_config_dir) -> None:
    client, calls = _client(monkeypatch, [429, 200], retries=2, retry_after="3600", timeout=7200.0)
    with pytest.raises(APIError):
        await client.request("GET", "/credits/balance")
    assert len(calls) == 1


@pytest.mark.parametrize(("value", "retries"), [("2", 2), ("1", 1), ("0", 0), ("x", 0)])
def test_config_set_retries(value, retries, tmp_config_dir, monkeypatch) -> None:
    """`config set` stores "1" as true: still one retry."""
    monkeypatch.delenv("LEGION_RETRIES", raising=False)
    assert runner.invoke(app, ["config", "set", "retries", value]).exit_code == 0
    assert client_mod.get_retries() == retries


@pytest.mark.parametrize(
    ("status", "code"), [(401, 3), (402, 4), (429, 5), (404, 1), (403, 1), (500, 1)]
)
def test_exit_codes(status, code, monkeypatch, tmp_config_dir) -> None:
    monkeypatch.setenv("LEGION_API_KEY", "legion_k")

    async def fail(self, method, endpoint, *, payload=None, params=None):
        raise APIError(status, "x", "no")

    monkeypatch.setattr(LegionClient, "request", fail)
    assert runner.invoke(app, ["credits", "balance"]).exit_code == code


def test_no_key_is_a_sign_in_exit(monkeypatch, tmp_config_dir) -> None:
    monkeypatch.delenv("LEGION_API_KEY", raising=False)
    assert runner.invoke(app, ["credits", "balance"]).exit_code == 3


async def test_a_connection_dropped_mid_request_is_final(monkeypatch, waits, tmp_config_dir):
    """It may have been charged: only a connection that never opened is tried again."""
    monkeypatch.setenv("LEGION_RETRIES", "2")
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.RemoteProtocolError("Server disconnected", request=request)

    client = LegionClient(base_url="https://test.api.local", api_key="legion_k")
    client._client = httpx.AsyncClient(
        base_url="https://test.api.local", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(APIError) as caught:
        await client.request("GET", "/credits/balance")
    assert (len(calls), waits, caught.value.error) == (1, [], "connection_error")


async def test_a_negative_retry_after_waits_nothing(monkeypatch, waits, tmp_config_dir) -> None:
    client, calls = _client(monkeypatch, [429, 200], retries=2, retry_after="-5")
    await client.request("GET", "/credits/balance")
    assert (len(calls), waits) == (2, [0.0])


def test_no_answer_is_json_and_exit_1(monkeypatch, tmp_config_dir) -> None:
    """A script reads the same JSON error shape whether the API answered or not."""
    import json

    monkeypatch.setenv("LEGION_API_KEY", "legion_k")
    import socket

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    # Closed again: nothing listens there
    monkeypatch.setenv("LEGION_API_URL", f"http://127.0.0.1:{port}")
    result = runner.invoke(app, ["credits", "balance"])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"] == "connection_error"
