"""Async HTTP client for the Data Legion API."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from loguru import logger

from datalegion_cli import __version__
from datalegion_cli.config import get_api_key, get_base_url, get_retries, get_sandbox

# Exit codes a script can act on; 1 is no match and everything else, 2 a wrong command
EXIT_SIGN_IN = 3
EXIT_CREDITS = 4
EXIT_LIMIT = 5

# Answers no credits were spent on: a rate limit, and the API not taking requests
_RETRY_STATUSES = frozenset({429, 503})
# Our limits can run by the month: a longer wait is no wait at all
_LONGEST_WAIT = 60.0


class APIError(Exception):
    """Raised on non-2xx API responses."""

    def __init__(self, status_code: int, error: str, message: str, details: Any = None) -> None:
        """Keep the API's status, error code, message and details."""
        self.status_code = status_code
        self.error = error
        self.message = message
        self.details = details
        super().__init__(f"[{status_code}] {error}: {message}")

    def to_dict(self) -> dict[str, Any]:
        """The error as JSON output: status_code, error, message, and details when there are any."""
        d: dict[str, Any] = {
            "status_code": self.status_code,
            "error": self.error,
            "message": self.message,
        }
        if self.details:
            d["details"] = self.details
        return d


def _unreached(exc: httpx.TransportError) -> APIError:
    """No answer from the API, as the same error the commands report for any other."""
    return APIError(0, "connection_error", f"Could not reach the API: {exc}")


def exit_code(error: APIError) -> int:
    """The exit code for an API error: sign-in, credits and limits each have one, the rest 1."""
    return {401: EXIT_SIGN_IN, 402: EXIT_CREDITS, 429: EXIT_LIMIT}.get(error.status_code, 1)


def _retry_wait(
    attempt: int, retries: int, response: httpx.Response | None, deadline: float
) -> float | None:
    """Seconds to wait before trying again, or None when this answer is final.

    ``response`` None is a refused connection: nothing reached the API. A 500, 502, 504 or a
    timeout is never tried again, since the request may have been charged. A wait that would end
    after ``deadline`` (``time.monotonic()``) is none.
    """
    if attempt >= retries:
        return None
    if response is not None and response.status_code not in _RETRY_STATUSES:
        return None
    asked = _seconds(response.headers.get("Retry-After")) if response is not None else None
    wait = max(0.0, asked) if asked is not None else float(2**attempt)
    if wait > _LONGEST_WAIT or time.monotonic() + wait > deadline:
        return None
    return wait


def _seconds(value: str | None) -> float | None:
    """A header's whole seconds; None when missing or not a number."""
    try:
        return float(int(value)) if value is not None else None
    except ValueError:
        return None


# Endpoints the API mirrors under /sandbox/: sample records (Jane Sandbox, Sandbox Corp), no
# credits. Utilities, reports, credits and dynamic bulk have no sandbox and call the real API.
SANDBOX_PATHS = frozenset(
    f"/{entity}/{op}"
    for entity in ("person", "company")
    for op in ("enrich", "enrich/bulk", "search", "search/count", "discover")
)


class LegionClient:
    """Async client wrapping the Data Legion API."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        """Use the given base URL and key, else the configured ones (``config set``, ``LEGION_*``).

        Raises:
            SystemExit: no API key is given or configured.
        """
        self._base_url = base_url or get_base_url()
        self._api_key = (api_key or "").strip() or get_api_key()
        self._timeout = timeout
        self._sandbox = get_sandbox()
        self._retries = get_retries()
        self._client: httpx.AsyncClient | None = None
        self.last_credits_used: str | None = None
        self.last_credits_remaining: str | None = None
        self.last_search_warning: str | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                headers={
                    "API-Key": self._api_key,
                    "Content-Type": "application/json",
                    # Lets the API tell CLI traffic apart
                    "User-Agent": f"datalegion-cli/{__version__}",
                },
            )
        return self._client

    async def close(self) -> None:
        """Close the HTTP connection, if one is open."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    async def request(
        self,
        method: str,
        endpoint: str,
        *,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call the API and return its JSON body, via /sandbox/ in sandbox mode where it exists.

        Raises:
            APIError: the API answered 400 or above.
            APIError: also with status 0 and error ``timeout`` or ``connection_error`` when no
                answer came, so every command reports it as JSON like any other error.

        With ``retries`` set (``config set retries 2``, ``LEGION_RETRIES``), a 429, a 503 or a
        refused connection is tried again, as ``_retry_wait`` says.
        """
        client = await self._get_client()
        if self._sandbox and endpoint in SANDBOX_PATHS:
            endpoint = f"/sandbox{endpoint}"
        logger.debug("{} {}", method.upper(), endpoint)

        deadline = time.monotonic() + self._timeout
        for attempt in range(self._retries + 1):
            try:
                if method.upper() == "GET":
                    resp = await client.get(endpoint, params=params)
                else:
                    resp = await client.post(endpoint, json=payload, params=params)
            except httpx.TimeoutException as exc:
                raise APIError(0, "timeout", f"No answer within {self._timeout:g}s") from exc
            except httpx.ConnectError as exc:
                if (wait := _retry_wait(attempt, self._retries, None, deadline)) is None:
                    raise _unreached(exc) from exc
                logger.info("Connection refused; trying again in {}s", wait)
                await asyncio.sleep(wait)
                continue
            except httpx.TransportError as exc:
                raise _unreached(exc) from exc
            if (wait := _retry_wait(attempt, self._retries, resp, deadline)) is None:
                break
            logger.info("API answered {}; trying again in {}s", resp.status_code, wait)
            await asyncio.sleep(wait)

        if resp.status_code >= 400:
            logger.warning("API error {}: {}", resp.status_code, endpoint)
            try:
                body = resp.json()
                raise APIError(
                    status_code=resp.status_code,
                    error=body.get("error", "unknown"),
                    message=body.get("message", body.get("detail", resp.text)),
                    details=body.get("details"),
                )
            except (ValueError, KeyError) as exc:
                raise APIError(
                    status_code=resp.status_code,
                    error="unknown",
                    message=resp.text,
                ) from exc

        self.last_credits_used = resp.headers.get("Credits-Used")
        self.last_credits_remaining = resp.headers.get("Credits-Remaining")
        # search/discover: why a filter was flagged and what to change
        self.last_search_warning = resp.headers.get("Search-Warning")

        return resp.json()

    async def person_enrich(self, **kwargs: Any) -> dict[str, Any]:
        """POST /person/enrich with the given identifiers; the API's response."""
        return await self.request("POST", "/person/enrich", payload=_strip(kwargs))

    async def person_search(self, **kwargs: Any) -> dict[str, Any]:
        """POST /person/search; the API's response."""
        return await self.request("POST", "/person/search", payload=_strip(kwargs))

    async def person_count(self, **kwargs: Any) -> dict[str, Any]:
        """POST /person/search/count (free); the API's response."""
        return await self.request("POST", "/person/search/count", payload=_strip(kwargs))

    async def person_discover(self, **kwargs: Any) -> dict[str, Any]:
        """POST /person/discover; the API's response."""
        return await self.request("POST", "/person/discover", payload=_strip(kwargs))

    async def person_bulk(self, **kwargs: Any) -> dict[str, Any]:
        """POST /person/enrich/bulk; the API's response."""
        return await self.request("POST", "/person/enrich/bulk", payload=_strip(kwargs))

    async def company_enrich(self, **kwargs: Any) -> dict[str, Any]:
        """POST /company/enrich with the given identifiers; the API's response."""
        return await self.request("POST", "/company/enrich", payload=_strip(kwargs))

    async def company_search(self, **kwargs: Any) -> dict[str, Any]:
        """POST /company/search; the API's response."""
        return await self.request("POST", "/company/search", payload=_strip(kwargs))

    async def company_count(self, **kwargs: Any) -> dict[str, Any]:
        """POST /company/search/count (free); the API's response."""
        return await self.request("POST", "/company/search/count", payload=_strip(kwargs))

    async def company_discover(self, **kwargs: Any) -> dict[str, Any]:
        """POST /company/discover; the API's response."""
        return await self.request("POST", "/company/discover", payload=_strip(kwargs))

    async def company_bulk(self, **kwargs: Any) -> dict[str, Any]:
        """POST /company/enrich/bulk; the API's response."""
        return await self.request("POST", "/company/enrich/bulk", payload=_strip(kwargs))

    async def utility_clean(self, **kwargs: Any) -> dict[str, Any]:
        """POST /utility/clean; the API's response."""
        return await self.request("POST", "/utility/clean", payload=_strip(kwargs))

    async def utility_hash(self, email: str) -> dict[str, Any]:
        """POST /utility/hash/email; the email's hashes."""
        return await self.request("POST", "/utility/hash/email", payload={"email": email})

    async def utility_validate(self, **kwargs: Any) -> dict[str, Any]:
        """POST /utility/validate; the API's response."""
        return await self.request("POST", "/utility/validate", payload=_strip(kwargs))

    async def utility_report(self, kind: str, **kwargs: Any) -> dict[str, Any]:
        """POST /utility/report/{kind} (``person`` or ``company``); the API's response."""
        return await self.request("POST", f"/utility/report/{kind}", payload=_strip(kwargs))

    async def utility_report_status(self, report_id: int) -> dict[str, Any]:
        """GET /utility/report/{report_id}: a report the team submitted, with its status."""
        return await self.request("GET", f"/utility/report/{int(report_id)}")

    async def credits_balance(self) -> dict[str, Any]:
        """GET /credits: the team's balance per contract."""
        return await self.request("GET", "/credits")

    async def credits_usage(self, **kwargs: Any) -> dict[str, Any]:
        """GET /credits/usage with the given filters; the API's response."""
        return await self.request("GET", "/credits/usage", params=_strip(kwargs))


def _strip(d: dict[str, Any]) -> dict[str, Any]:
    """Remove None values for clean payloads."""
    return {k: v for k, v in d.items() if v is not None}
