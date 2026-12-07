import json
import re
import sys
import unittest
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs
from unittest.mock import patch

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.mcp_server import create_server
from app.travel.catalog import place_details
from app.travel.contracts import OpeningWindow, PlaceCandidate
from app.travel.heigit import BASE_URL, HeiGIT, ProviderError
from app.travel.osm import (
    OpenStreetMap,
    categories_from_tags,
    is_visit_worthy,
    matches_category_preference,
    parse_opening_hours,
)

TOOLS = {
    "search_places", "geocode_location", "get_place_details", "get_route",
    "validate_itinerary", "find_alternatives",
}
FIRST = "openstreetmap:venue:node/101"
SECOND = "openstreetmap:venue:node/102"
THIRD = "openstreetmap:venue:node/103"
FOURTH = "openstreetmap:venue:node/104"
ORIGIN = "openstreetmap:venue:node/105"
DESTINATION = "openstreetmap:venue:node/106"


def feature(place_id: str, name: str, coordinates: list[float], category: str = "park") -> dict:
    return {
        "geometry": {"type": "Point", "coordinates": coordinates},
        "properties": {"name": name, "gid": place_id, "source": "openstreetmap", "category": [category], "region": "İstanbul", "county": "Ümraniye"},
    }


def fake_gateway(request: httpx.Request) -> httpx.Response:
    if request.url.host == "overpass-api.de":
        assert "Authorization" not in request.headers
        query = parse_qs(request.content.decode())["data"][0]
        elements = []
        if 'area.scope' in query:
            elements = [{'type': 'node', 'id': 101+i, 'lat': 40.991+i*0.005, 'lon': 29.011+i*0.005, 'tags': {'name': f'Test Mekânı {i}', **({'amenity': 'cafe'} if '["amenity"="cafe"]' in query else {'amenity': 'library'} if '["amenity"="library"]' in query else {'leisure': 'park'})}} for i in range(4)]
        for kind, values in re.findall(r"(node|way|relation)\(id:([\d,]+)\);", query):
            for value in values.split(","):
                object_id = int(value)
                tags = (
                    {"leisure": "park", "opening_hours": "Mo-Su 08:00-20:00",
                     "fee": "no", "wheelchair": "yes", "internet_access": "wlan",
                     "socket": "yes", "laptop_friendly": "yes"} if object_id in {401, 402, 403}
                    else {"historic": "monument"} if object_id in {501, 502, 505}
                    else {"tourism": "gallery"} if object_id == 503
                    else {"amenity": "place_of_worship"} if object_id == 504
                    else {"leisure": "park"} if object_id == 101
                    else {"leisure": "park"} if object_id == 102
                    else {"tourism": "museum", "opening_hours": "Mo-Su 09:00-18:00"} if object_id == 103
                    else {"historic": "monument"} if object_id == 104
                    else {"tourism": "museum"} if object_id == 107
                    else {} if object_id == 108
                    else {"amenity": "cafe"} if object_id == 301
                    else {"amenity": "university"} if object_id == 302
                    else {"tourism": "attraction"}
                )
                elements.append({"type": kind, "id": object_id, "tags": tags})
        return httpx.Response(200, json={"elements": elements})

    if request.url.host == "nominatim.openstreetmap.org":
        assert request.url.path == "/lookup"
        assert request.url.params["format"] == "jsonv2"
        assert request.url.params["extratags"] == "1"
        assert "Authorization" not in request.headers
        return httpx.Response(200, json=[])

    assert request.url.host == "api.heigit.org"
    assert request.headers["Authorization"] == "test-only"
    assert "api_key" not in request.url.params
    if request.url.path == "/pelias/v1/search":
        assert request.method == "GET"
        assert request.url.params["boundary.country"] == "TUR"
        query = request.url.params["text"]
        if query == "rate limit":
            return httpx.Response(429, json={"secret": "test-only"})
        if query == "__identity_only__":
            return httpx.Response(404, json={"error": "must not re-search this query"})
        if query == "missing":
            return httpx.Response(200, json={"features": []})
        if query in {"strict-history", "strict-history-full"}:
            return httpx.Response(200, json={"features": [
                feature(f"openstreetmap:venue:node/{501+i}", f"Kaynak Test Durağı {i}",
                        [29.01+i*0.005,40.99+i*0.005]) for i in range(5 if query.endswith("-full") else 4)
            ]})
        if query == "complete-evidence":
            return httpx.Response(200, json={"features": [
                feature(f"openstreetmap:venue:node/{401 + i}", f"Tam Veri Test Parkı {i + 1}",
                        [29.01 + i * 0.01, 40.99 + i * 0.01])
                for i in range(3)
            ]})
        if query == "unknown-category":
            return httpx.Response(200, json={"features": [
                feature("openstreetmap:venue:node/108", "Unverified venue", [29.04, 41.02], "unverified"),
            ]})
        if query == "business-only":
            return httpx.Response(200, json={"features": [
                feature("openstreetmap:venue:node/301", "Test Cafe", [29.01, 40.99], "cafe"),
                feature("openstreetmap:venue:node/302", "Test University", [29.02, 41.0], "university"),
            ]})
        if query == "many":
            return httpx.Response(200, json={"features": [
                feature(f"openstreetmap:venue:node/{200 + index}", f"Gezi Durağı {index}",
                        [29.01 + index * 0.003, 40.99 + index * 0.002])
                for index in range(1, 9)
            ]})
        if query == "few":
            return httpx.Response(200, json={"features": [
                feature(FIRST, "Test Parkı", [29.01, 40.99]),
                feature(SECOND, "Test Bahçesi", [29.02, 41.0]),
            ]})
        if query.startswith("duplicate-"):
            return httpx.Response(200, json={"features": [
                feature(FIRST, "Tekil Test Parkı", [29.01, 40.99]),
            ]})
        if query == "origin address":
            return httpx.Response(200, json={"features": [
                feature(ORIGIN, "Test Başlangıç Noktası", [29.005, 40.985]),
            ]})
        if query == "end address":
            return httpx.Response(200, json={"features": [
                feature(DESTINATION, "Test Bitiş Noktası", [29.05, 41.02]),
            ]})
        if query == "Ümraniye":
            return httpx.Response(200, json={"features": [
                feature("openstreetmap:venue:node/999", "Ümraniye", [29.01, 40.99], "locality"),
            ]})
        if query == "Ümraniye park":
            return httpx.Response(200, json={"features": [
                feature(FIRST, "Test Parkı", [29.011, 40.991]),
                feature(SECOND, "Test Bahçesi", [29.02, 41.0]),
                feature("openstreetmap:venue:node/999", "Uzak İlçe Parkı", [29.3, 41.3]),
            ]})
        if query.endswith("sanat galerisi"):
            return httpx.Response(200, json={"features": [
                feature(THIRD, "Test Sanat Galerisi", [29.03, 41.01], "gallery"),
            ]})
        if query == "origin duplicate":
            return httpx.Response(200, json={"features": [
                feature(ORIGIN, "Test Başlangıç Noktası", [29.005, 40.985]),
                feature("openstreetmap:venue:node/201", "Gezi Durağı 1", [29.013, 40.992]),
                feature("openstreetmap:venue:node/202", "Gezi Durağı 2", [29.016, 40.994]),
                feature("openstreetmap:venue:node/203", "Gezi Durağı 3", [29.019, 40.996]),
            ]})
        if query.startswith("full"):
            return httpx.Response(200, json={"features": [
                feature(FIRST, "Doğrulanmış Test Parkı", [29.01, 40.99]),
                feature(SECOND, "Doğrulanmış Test Bahçesi", [29.02, 41.0]),
                feature(THIRD, "Doğrulanmış Test Meydanı", [29.03, 41.01]),
            ]})
        if query == "replan":
            return httpx.Response(200, json={"features": [
                feature(FIRST, "Test Parkı", [29.01, 40.99]),
                feature("openstreetmap:venue:node/107", "Test Müzesi", [29.02, 41.0], "museum"),
                feature(THIRD, "Alternatif Müze", [29.03, 41.01], "museum"),
            ]})
        if query == "route retry":
            return httpx.Response(200, json={"features": [
                feature(SECOND, "Rota erişimi olmayan test durağı", [29.04, 41.0]),
                feature(THIRD, "Rota alternatifi", [29.03, 41.0]),
                feature(FOURTH, "İkinci rota alternatifi", [29.025, 41.0]),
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
    if body["coordinates"][1] == [29.04, 41.0]:
        return httpx.Response(404, json={"error": "test route is unavailable"})
    return httpx.Response(200, json={"features": [{
        "geometry": {"type": "LineString", "coordinates": body["coordinates"]},
        "properties": {"summary": {
            "distance": 1500 * (len(body["coordinates"]) - 1),
            "duration": 1140 * (len(body["coordinates"]) - 1),
        }},
    }]})


@asynccontextmanager
async def client(*, mocked: bool = True):
    args = [str(Path(__file__).resolve()), "--fixture-server"] if mocked else ["-m", "app.mcp_server"]
    params = StdioServerParameters(
        command=sys.executable, args=args,
        env={"ORS_API_KEY": "", "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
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
            self.assertEqual(results["search_places"]["osm_metadata_status"], "available")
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

    async def test_place_details_use_osm_hours_when_supported(self):
        async with client() as session:
            result = await session.call_tool("get_place_details", {
                "place_id": THIRD, "lookup_query": "route retry",
            })
        self.assertFalse(result.isError, result.content)
        details = result.structuredContent
        self.assertEqual(details["category"]["status"], "known")
        self.assertEqual(details["category"]["value"], "museum")
        self.assertEqual(details["opening_hours"]["status"], "known")
        self.assertEqual(len(details["opening_hours"]["value"]), 7)

    async def test_place_details_reuse_the_supplied_candidate_identity(self):
        async with client() as session:
            found = await session.call_tool("search_places", {"query": "park"})
            candidate = found.structuredContent["candidates"][0]
            await session.call_tool("search_places", {"query": "garden"})
            details = await session.call_tool("get_place_details", {
                "place_id": candidate["place_id"],
                "lookup_query": "__identity_only__",
                "candidate": candidate,
            })
        self.assertFalse(details.isError, details.content)
        self.assertEqual(details.structuredContent["place"]["place_id"], candidate["place_id"])

    async def test_place_details_reject_tampered_candidate_coordinates(self):
        async with client() as session:
            found = await session.call_tool("search_places", {"query": "park"})
            candidate = found.structuredContent["candidates"][0]
            candidate["coordinate"]["longitude"] += 0.1
            details = await session.call_tool("get_place_details", {
                "place_id": candidate["place_id"],
                "lookup_query": "__identity_only__",
                "candidate": candidate,
            })
        self.assertTrue(details.isError)
        self.assertIn("candidate_mismatch", str(details.content))

    async def test_place_details_reject_candidate_id_mismatch(self):
        async with client() as session:
            found = await session.call_tool("search_places", {"query": "park"})
            candidate = found.structuredContent["candidates"][0]
            wrong_candidate = found.structuredContent["candidates"][1]
            details = await session.call_tool("get_place_details", {
                "place_id": candidate["place_id"],
                "lookup_query": "__identity_only__",
                "candidate": wrong_candidate,
            })
        self.assertTrue(details.isError)
        self.assertIn("place_id_mismatch", str(details.content))

    async def test_missing_osm_facts_remain_unknown_for_supplied_candidate(self):
        async with client() as session:
            found = await session.call_tool("search_places", {"query": "unknown-category"})
            candidate = found.structuredContent["candidates"][0]
            details = await session.call_tool("get_place_details", {
                "place_id": candidate["place_id"],
                "lookup_query": "__identity_only__",
                "candidate": candidate,
            })
        self.assertFalse(details.isError, details.content)
        for field in ("opening_hours", "admission_fee", "wheelchair_accessible"):
            self.assertEqual(details.structuredContent[field]["status"], "unknown")
            self.assertIsNone(details.structuredContent[field]["value"])
        self.assertEqual(details.structuredContent["category"]["status"], "unknown")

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
    async def test_overpass_batch_enriches_categories_and_caches_results(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={"elements": [
                {"type": "node", "id": 101, "tags": {"tourism": "museum", "opening_hours": "Mo-Su 09:00-18:00"}}
            ]})

        place = PlaceCandidate.model_validate({
            "place_id": "openstreetmap:venue:node/101", "name": "Test Museum",
            "coordinate": {"longitude": 29.0, "latitude": 41.0},
            "source": {"provider": "heigit-pelias", "url": "https://example.test", "attribution": "test",
                       "retrieved_at": datetime.now(UTC)},
        })
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            overpass = OpenStreetMap(http)
            first, status = await overpass.tags_for([place])
            second, cached_status = await overpass.tags_for([place])
        self.assertEqual(status, "available")
        self.assertEqual(cached_status, "available")
        self.assertEqual(first["openstreetmap:venue:node/101"]["tourism"], "museum")
        self.assertEqual(second, first)
        self.assertEqual(len(requests), 1)
        self.assertNotIn("Authorization", requests[0].headers)

    async def test_overpass_failure_is_sanitized_and_not_retried(self):
        requests = []
        private_body = "PRIVATE_UPSTREAM_BODY"

        def handler(request):
            requests.append(request)
            return httpx.Response(503, text=private_body)

        place = PlaceCandidate.model_validate({
            "place_id": "openstreetmap:venue:node/101", "name": "Test",
            "coordinate": {"longitude": 29.0, "latitude": 41.0},
            "source": {"provider": "heigit-pelias", "url": "https://example.test", "attribution": "test",
                       "retrieved_at": datetime.now(UTC)},
        })
        with TemporaryDirectory() as cache_dir:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
                overpass = OpenStreetMap(
                    http, nominatim_cache_path=Path(cache_dir) / "osm-cache.sqlite3",
                )
                with self.assertLogs("app.travel.osm", level="WARNING") as captured:
                    first, status = await overpass.tags_for([place])
                    second, cached_status = await overpass.tags_for([place])
        self.assertEqual(first, {})
        self.assertEqual(second, {})
        self.assertEqual(status, "unavailable")
        self.assertEqual(cached_status, "unavailable")
        self.assertEqual([request.url.host for request in requests], [
            "overpass-api.de", "nominatim.openstreetmap.org",
        ])
        self.assertNotIn(private_body, "\n".join(captured.output))

    async def test_nominatim_lookup_enriches_osm_metadata_after_overpass_failure(self):
        requests = []

        def handler(request):
            requests.append(request)
            if request.url.host == "overpass-api.de":
                return httpx.Response(502, text="private Overpass response")
            return httpx.Response(200, json=[{
                "osm_type": "node",
                "osm_id": 101,
                "category": "leisure",
                "type": "park",
                "extratags": {"opening_hours": "Mo-Su 09:00-18:00", "fee": "no"},
            }])

        place = PlaceCandidate.model_validate({
            "place_id": "openstreetmap:venue:node/101", "name": "Test Park",
            "coordinate": {"longitude": 29.0, "latitude": 41.0},
            "source": {"provider": "heigit-pelias", "url": "https://example.test", "attribution": "test",
                       "retrieved_at": datetime.now(UTC)},
        })
        with TemporaryDirectory() as cache_dir:
            cache_path = Path(cache_dir) / "osm-cache.sqlite3"
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
                osm = OpenStreetMap(http, nominatim_cache_path=cache_path)
                tags, status = await osm.tags_for([place])
                persistent_tags, persistent_status = await OpenStreetMap(
                    http, nominatim_cache_path=cache_path,
                ).tags_for([place])

        self.assertEqual(status, "available")
        self.assertEqual(persistent_status, "available")
        self.assertEqual(persistent_tags, tags)
        self.assertEqual(tags[place.place_id]["leisure"], "park")
        self.assertEqual(tags[place.place_id]["opening_hours"], "Mo-Su 09:00-18:00")
        self.assertEqual(tags[place.place_id]["fee"], "no")
        lookup = requests[1]
        self.assertEqual(lookup.url.params["osm_ids"], "N101")
        self.assertIn("IstanbulMikroGeziPlanlayicisi", lookup.headers["User-Agent"])
        self.assertNotIn("Authorization", lookup.headers)
        self.assertEqual(sum(request.url.host == "nominatim.openstreetmap.org" for request in requests), 1)

    def test_osm_category_filter_and_opening_hours_subset(self):
        categories = categories_from_tags({"historic": "monument", "tourism": "museum"})
        self.assertIn("historic", categories)
        self.assertIn("museum", categories)
        attraction = PlaceCandidate.model_validate({
            "place_id": "openstreetmap:venue:node/1", "name": "Museum",
            "coordinate": {"longitude": 29.0, "latitude": 41.0}, "categories": categories,
            "source": {"provider": "test", "url": "https://example.test", "attribution": "test",
                       "retrieved_at": datetime.now(UTC)},
        })
        business = attraction.model_copy(update={"categories": ["amenity=cafe", "cafe"]})
        self.assertTrue(is_visit_worthy(attraction))
        self.assertTrue(is_visit_worthy(business))
        self.assertTrue(matches_category_preference(["Müze"], categories))
        self.assertTrue(matches_category_preference(["tarihi yapilar"], ["historic=monument"]))
        self.assertFalse(matches_category_preference(["müze"], ["amenity=cafe", "cafe"]))
        hours = parse_opening_hours("Mo-Fr 09:00-17:00; Sa,Su 10:00-18:00")
        self.assertEqual(len(hours), 7)
        self.assertIsNone(parse_opening_hours("Mo-Fr 09:00-17:00; PH off"))
        self.assertEqual(len(parse_opening_hours("24/7")), 7)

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


def fixture_details(candidate, engine, **kwargs):
    result = place_details(candidate, engine, **kwargs)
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
