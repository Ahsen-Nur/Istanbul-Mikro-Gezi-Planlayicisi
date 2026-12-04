import json
import sys
import unittest
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.mcp_server import create_server
from app.travel.catalog import place_details
from app.travel.contracts import OpeningWindow
from app.travel.heigit import BASE_URL, HeiGIT, ProviderError

TOOLS = {
    "search_places", "geocode_location", "get_place_details", "get_route",
    "validate_itinerary", "find_alternatives",
}
FIRST = "openstreetmap:venue:node/101"
SECOND = "openstreetmap:venue:node/102"
THIRD = "openstreetmap:venue:node/103"


def feature(place_id: str, name: str, coordinates: list[float], category: str = "park") -> dict:
    return {
        "geometry": {"type": "Point", "coordinates": coordinates},
        "properties": {"name": name, "gid": place_id, "source": "openstreetmap", "category": [category]},
    }


def fake_gateway(request: httpx.Request) -> httpx.Response:
    assert request.url.host == "api.heigit.org"
    assert request.headers["Authorization"] == "test-only"
    assert "api_key" not in request.url.params
    if request.url.path == "/pelias/v1/search":
        assert request.method == "GET"
        assert request.url.params["boundary.country"] == "TUR"
        query = request.url.params["text"]
        if query == "rate limit":
            return httpx.Response(429, json={"secret": "test-only"})
        if query == "missing":
            return httpx.Response(200, json={"features": []})
        if query == "route retry":
            return httpx.Response(200, json={"features": [
                feature(SECOND, "Rota erişimi olmayan test durağı", [29.04, 41.0]),
                feature(THIRD, "Rota alternatifi", [29.03, 41.0]),
            ]})
        if query == "address":
            assert "layers" not in request.url.params
        else:
            assert request.url.params["layers"] == "venue"
        label = "Doğrulanmış " if query.startswith("full") else ""
        return httpx.Response(200, json={"features": [
            feature(FIRST, f"{label}Test Parkı", [29.01, 40.99]),
            feature(SECOND, f"{label}Test Bahçesi", [29.02, 41.0], "museum" if query == "replan" else "park"),
            feature("outside", "Kapsam Dışı", [35.0, 40.0]),
        ]})
    assert request.method == "POST"
    assert request.url.path == "/openrouteservice/v2/directions/foot-walking/geojson"
    body = json.loads(request.content)
    assert body["coordinates"][0] == [29.01, 40.99]
    if body["coordinates"][1] == [29.04, 41.0]:
        return httpx.Response(404, json={"error": "test route is unavailable"})
    assert body["coordinates"][1] in ([29.02, 41.0], [29.03, 41.0])
    return httpx.Response(200, json={"features": [{
        "geometry": {"type": "LineString", "coordinates": body["coordinates"]},
        "properties": {"summary": {"distance": 1500, "duration": 1140}},
    }]})


@asynccontextmanager
async def client(*, mocked: bool = True):
    args = [str(Path(__file__).resolve()), "--fixture-server"] if mocked else ["-m", "app.mcp_server"]
    params = StdioServerParameters(command=sys.executable, args=args, env={"ORS_API_KEY": ""})
    async with stdio_client(params) as (incoming, outgoing), ClientSession(incoming, outgoing) as session:
        await session.initialize()
        yield session


class MCPToolsTest(unittest.IsolatedAsyncioTestCase):
    async def test_all_six_tools_via_stdio(self):
        async with client() as session:
            tools = (await session.list_tools()).tools
            self.assertEqual({item.name for item in tools}, TOOLS)
            for item in tools:
                self.assertTrue(item.description)
                self.assertEqual(item.inputSchema["type"], "object")
                self.assertNotIn("ctx", item.inputSchema["properties"])
                self.assertIsNotNone(item.outputSchema)

            cases = {
                "search_places": {"query": "park"},
                "geocode_location": {"query": "address", "limit": 1},
                "get_place_details": {"place_id": FIRST, "lookup_query": "park"},
                "get_route": {
                    "profile": "foot-walking",
                    "coordinates": [
                        {"longitude": 29.01, "latitude": 40.99},
                        {"longitude": 29.02, "latitude": 41.0},
                    ],
                },
                "validate_itinerary": {
                    "stops": [{"place_id": FIRST, "arrival": "2026-12-04T10:00:00+03:00", "visit_minutes": 30}]
                },
                "find_alternatives": {"query": "park", "excluded_place_id": FIRST},
            }
            results = {}
            for name, arguments in cases.items():
                with self.subTest(tool=name):
                    result = await session.call_tool(name, arguments)
                    self.assertFalse(result.isError, result.content)
                    results[name] = result.structuredContent

            self.assertEqual([p["place_id"] for p in results["search_places"]["candidates"]], [FIRST, SECOND])
            self.assertEqual(results["geocode_location"]["candidates"][0]["coordinate"]["longitude"], 29.01)
            self.assertEqual(len(results["geocode_location"]["candidates"]), 1)
            self.assertEqual(results["get_place_details"]["category"]["value"], "park")
            self.assertEqual(results["get_place_details"]["visit_minutes"]["status"], "estimated")
            self.assertEqual(results["get_place_details"]["visit_minutes"]["value"], 30)
            for key in ("opening_hours", "admission_fee"):
                self.assertEqual(results["get_place_details"][key]["status"], "unknown")
                self.assertIsNone(results["get_place_details"][key]["value"])
            self.assertEqual(results["get_route"]["geometry"]["type"], "LineString")
            self.assertEqual(results["get_route"]["distance_m"], 1500)
            self.assertEqual(results["get_route"]["duration_seconds"], 1140)
            self.assertEqual(results["validate_itinerary"]["status"], "unknown")
            self.assertEqual(results["find_alternatives"]["status"], "requires_validation")
            self.assertEqual([p["place_id"] for p in results["find_alternatives"]["candidates"]], [SECOND])

    async def test_protocol_errors_and_empty_result(self):
        async with client() as session:
            empty = await session.call_tool("search_places", {"query": "missing"})
            self.assertFalse(empty.isError)
            self.assertEqual(empty.structuredContent["candidates"], [])
            for name, arguments, code in (
                ("search_places", {"query": "  "}, None),
                ("search_places", {"query": "rate limit"}, "provider_quota"),
                ("get_place_details", {"place_id": "unknown", "lookup_query": "park"}, "place_not_found"),
                ("get_route", {"profile": "foot-walking", "coordinates": []}, None),
            ):
                with self.subTest(tool=name, args=arguments):
                    result = await session.call_tool(name, arguments)
                    self.assertTrue(result.isError)
                    self.assertNotIn("test-only", str(result.content))
                    if code:
                        self.assertIn(code, str(result.content))

    async def test_production_entry_point_without_key(self):
        async with client(mocked=False) as session:
            self.assertEqual({item.name for item in (await session.list_tools()).tools}, TOOLS)
            result = await session.call_tool("search_places", {"query": "park"})
            self.assertTrue(result.isError)
            self.assertIn("provider_not_configured", str(result.content))


class ProviderTest(unittest.IsolatedAsyncioTestCase):
    async def test_retry_then_success(self):
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise httpx.ReadTimeout("internal error must remain private")
            return httpx.Response(200, json={"features": []})

        async with httpx.AsyncClient(base_url=BASE_URL, transport=httpx.MockTransport(handler)) as http:
            self.assertEqual(await HeiGIT(http, "test-only").search("park", limit=2), [])
        self.assertEqual(attempts, 2)

    async def test_reject_invalid_provider_data_without_retry(self):
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1
            return httpx.Response(200, json={"features": [None]})

        async with httpx.AsyncClient(base_url=BASE_URL, transport=httpx.MockTransport(handler)) as http:
            with self.assertRaises(ProviderError) as raised:
                await HeiGIT(http, "test-only").search("park", limit=2)
        self.assertEqual(raised.exception.code, "provider_invalid_response")
        self.assertEqual(attempts, 1)

    async def test_server_error_has_bounded_retry_and_sanitized_message(self):
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1
            return httpx.Response(503, text="private upstream response")

        async with httpx.AsyncClient(base_url=BASE_URL, transport=httpx.MockTransport(handler)) as http:
            with self.assertRaises(ProviderError) as raised:
                await HeiGIT(http, "test-only").search("park", limit=2)
        self.assertEqual(raised.exception.code, "provider_unavailable")
        self.assertNotIn("private upstream response", str(raised.exception))
        self.assertEqual(attempts, 2)


def fixture_details(candidate, engine):
    result = place_details(candidate, engine)
    if candidate.name.startswith("Doğrulanmış"):
        result.opening_hours.status = "known"
        result.opening_hours.source = "https://example.test/hours"
        result.opening_hours.verified_at = datetime(2026, 12, 4, tzinfo=UTC)
        result.opening_hours.value = [
            OpeningWindow(weekday=day, opens="08:00", closes="20:00") for day in range(7)
        ]
    return result


if __name__ == "__main__" and sys.argv[1:] == ["--fixture-server"]:
    with patch("app.mcp_server.place_details", fixture_details):
        create_server("test-only", transport=httpx.MockTransport(fake_gateway)).run(transport="stdio")
