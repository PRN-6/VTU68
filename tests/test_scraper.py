from __future__ import annotations

import httpx
import pytest
import respx

from vtu68.scraper import RateLimitedError, VTUApiClient, parse_retry_after


def test_parse_retry_after() -> None:
    assert parse_retry_after("15") == 15.0
    assert parse_retry_after(None) is None
    assert parse_retry_after("bad") is None


@respx.mock
async def test_pagination_preserves_params_and_retries_503() -> None:
    seen: list[dict[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(dict(req.url.params))
        page = int(req.url.params.get("page", "1"))
        if page == 1:
            return httpx.Response(
                200,
                headers={"X-RateLimit-Remaining": "295"},
                json={
                    "success": True,
                    "data": [{"id": 1, "slug": "1-a"}],
                    "meta": {
                        "pagination": {"current_page": 1, "last_page": 2, "has_more": True},
                        "links": {"next": "https://vtuapi.internyet.in/api/v2/internships?page=2"},
                    },
                },
            )
        return httpx.Response(200, json={"success": True, "data": [{"id": 2, "slug": "2-b"}], "meta": {"pagination": {"current_page": 2, "last_page": 2, "has_more": False}}})

    respx.get("https://vtuapi.internyet.in/api/v2/internships").mock(side_effect=handler)
    respx.get("https://vtuapi.internyet.in/api/v2/internships/1-a").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json={"success": True, "data": {"id": 1}})]
    )

    async with VTUApiClient(api_base_url="https://vtuapi.internyet.in/api", portal_origin="https://vtu.internyet.in", request_delay_seconds=0.0, max_retries=2) as api:
        items = await api.fetch_all_listings()
        assert [i["id"] for i in items] == [1, 2]
        assert seen[1]["internship_type"] == "Free"
        assert seen[1]["internship_mode"] == "Remote"
        assert (await api.fetch_internship_detail("1-a"))["id"] == 1


@respx.mock
async def test_429_raises_rate_limited_when_exhausted() -> None:
    respx.get("https://vtuapi.internyet.in/api/v2/internships").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "0"}, json={"message": "Rate limited"})
    )
    async with VTUApiClient(api_base_url="https://vtuapi.internyet.in/api", portal_origin="https://vtu.internyet.in", request_delay_seconds=0.0, max_retries=1) as api:
        with pytest.raises(RateLimitedError):
            await api.fetch_listings_page()
