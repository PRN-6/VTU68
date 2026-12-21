"""Polite async HTTPX client for the official VTU Internyet v2 public API."""

from __future__ import annotations

import asyncio
import email.utils
import logging
import random
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = {500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 120.0


class PortalScraperError(RuntimeError):
    """Raised when portal API retrieval fails."""


class RateLimitedError(PortalScraperError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    raw = header_value.strip()
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        target = email.utils.parsedate_to_datetime(raw)
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return max(0.0, (target - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


@dataclass(slots=True)
class FetchStats:
    api_requests: int = 0
    rate_limit_remaining: int | None = None
    rate_limit_limit: int | None = None
    pages_fetched: int = 0
    details_fetched: int = 0


class VTUApiClient:
    def __init__(
        self,
        *,
        api_base_url: str,
        portal_origin: str,
        timeout_seconds: float = 25.0,
        request_delay_seconds: float = 0.35,
        max_retries: int = 3,
        max_pages: int = 50,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_base_url = api_base_url.rstrip("/")
        self.portal_origin = portal_origin.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.request_delay_seconds = request_delay_seconds
        self.max_retries = max_retries
        self.max_pages = max_pages
        self._external_client = http_client
        self._client: httpx.AsyncClient | None = http_client
        self.stats = FetchStats()

    async def __aenter__(self) -> VTUApiClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=self.timeout_seconds, write=10.0, pool=10.0),
                headers={
                    "User-Agent": "VTU68-Internship-Monitor/1.0",
                    "Accept": "application/json",
                    "Origin": self.portal_origin,
                    "Referer": f"{self.portal_origin}/internships",
                },
                follow_redirects=True,
            )
        return self

    async def __aexit__(self, *_args: object) -> None:
        if self._client is not None and self._external_client is None:
            await self._client.aclose()
            self._client = None

    def _update_rate_limits(self, headers: httpx.Headers) -> None:
        rem = headers.get("x-ratelimit-remaining")
        lim = headers.get("x-ratelimit-limit")
        if rem is not None and rem.isdigit():
            self.stats.rate_limit_remaining = int(rem)
        if lim is not None and lim.isdigit():
            self.stats.rate_limit_limit = int(lim)

    async def _polite_sleep(self) -> None:
        delay = self.request_delay_seconds
        if self.stats.rate_limit_remaining is not None and self.stats.rate_limit_remaining < 30:
            delay = max(delay, 1.5)
        if delay > 0:
            await asyncio.sleep(delay)

    async def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._client is None:
            raise RuntimeError("VTUApiClient must be used inside 'async with'")

        url = f"{self.api_base_url}/{path.lstrip('/')}"
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                self.stats.api_requests += 1
                response = await self._client.get(url, params=params)
                self._update_rate_limits(response.headers)

                if response.status_code == 429:
                    retry_after = parse_retry_after(response.headers.get("retry-after"))
                    wait = min(retry_after if retry_after is not None else (2.0 ** (attempt + 1)), MAX_RETRY_AFTER_SECONDS)
                    msg = f"HTTP 429 from {path} (Retry-After={retry_after})"
                    logger.warning("%s; attempt %d/%d", msg, attempt + 1, self.max_retries + 1)
                    if attempt >= self.max_retries:
                        raise RateLimitedError(msg, retry_after=retry_after)
                    await asyncio.sleep(wait + random.uniform(0.0, 0.4))
                    continue

                if response.status_code in RETRYABLE_STATUS_CODES:
                    msg = f"HTTP {response.status_code} from {path}"
                    logger.warning("%s; attempt %d/%d", msg, attempt + 1, self.max_retries + 1)
                    last_error = PortalScraperError(msg)
                    if attempt >= self.max_retries:
                        raise last_error
                    await asyncio.sleep((1.5 * (2**attempt)) + random.uniform(0.0, 0.5))
                    continue

                if response.status_code == 404:
                    raise PortalScraperError(f"Not found (404): {path}")

                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise PortalScraperError(f"Unexpected JSON root type from {path}")
                if payload.get("success") is False:
                    raise PortalScraperError(f"API error on {path}: {payload.get('message') or payload.get('code')}")
                return payload

            except RateLimitedError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = PortalScraperError(f"Network error on {path}: {exc.__class__.__name__}")
                logger.warning("Network error on %s (%s); attempt %d/%d", path, exc.__class__.__name__, attempt + 1, self.max_retries + 1)
                if attempt >= self.max_retries:
                    raise last_error from exc
                await asyncio.sleep((1.5 * (2**attempt)) + random.uniform(0.0, 0.5))
            except httpx.HTTPStatusError as exc:
                raise PortalScraperError(f"HTTP {exc.response.status_code} on {path}") from exc
            except ValueError as exc:
                raise PortalScraperError(f"Invalid JSON from {path}") from exc

        raise last_error or PortalScraperError(f"Failed to fetch {path}")

    async def fetch_listings_page(
        self,
        *,
        internship_type: str = "Free",
        internship_mode: str = "Remote",
        sort_by: str = "latest",
        page: int = 1,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        params: dict[str, Any] = {
            "internship_type": internship_type,
            "internship_mode": internship_mode,
            "sort_by": sort_by,
            "page": page,
        }
        payload = await self._get_json("v2/internships", params=params)
        self.stats.pages_fetched += 1
        data = payload.get("data")
        if not isinstance(data, list):
            raise PortalScraperError(f"Expected list in 'data' for page {page}")
        pagination = ((payload.get("meta") or {}).get("pagination")) or {}
        return data, pagination

    async def fetch_all_listings(
        self,
        *,
        internship_type: str = "Free",
        internship_mode: str = "Remote",
        sort_by: str = "latest",
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        page = 1
        while page <= self.max_pages:
            if page > 1:
                await self._polite_sleep()
            page_items, pagination = await self.fetch_listings_page(
                internship_type=internship_type,
                internship_mode=internship_mode,
                sort_by=sort_by,
                page=page,
            )
            if not page_items:
                break
            for raw in page_items:
                raw_id = raw.get("id")
                if raw_id is not None:
                    try:
                        iid = int(raw_id)
                        if iid in seen_ids:
                            continue
                        seen_ids.add(iid)
                    except (TypeError, ValueError):
                        pass
                items.append(raw)
            has_more = bool(pagination.get("has_more", False))
            last_page = pagination.get("last_page")
            if not has_more or (isinstance(last_page, int) and page >= last_page):
                break
            page += 1
        return items

    async def fetch_internship_detail(self, slug: str) -> dict[str, Any]:
        await self._polite_sleep()
        payload = await self._get_json(f"v2/internships/{slug}")
        self.stats.details_fetched += 1
        data = payload.get("data")
        if not isinstance(data, dict):
            raise PortalScraperError(f"Expected dict in detail response for {slug}")
        return data
