import json
import os
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from app.main import app, get_planner
from app.planner import Planner
from app.planning_contracts import Intent, PlanRequest
from app.planning_llm import ChatInterpreter, LLMError, LLMSettings
from test_mcp_tools import SECOND, THIRD, client


class ModelAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_model_interpretation_uses_configured_endpoint(self):
        http_client = httpx.AsyncClient

        def handler(request):
            payload = json.loads(request.content)
            self.assertEqual(str(request.url), "https://model.example/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer unit-test")
            self.assertEqual(payload["model"], "test-model")
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            answer = json.dumps({"action": "search", "queries": ["Kadıköy park"]})
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

        settings = LLMSettings(
            llm_api_key="unit-test", llm_model="test-model", llm_base_url="https://model.example/v1"
        )
        with patch("app.planning_llm.httpx.AsyncClient", lambda **kwargs: http_client(
            transport=httpx.MockTransport(handler), **kwargs
        )):
            intent = await ChatInterpreter(settings).interpret(
                PlanRequest(message="Kadıköy'de parkları bul"), None, None
            )
        self.assertEqual(intent.action, "search")
        self.assertEqual(intent.queries, ["Kadıköy park"])

    async def test_invalid_provider_body_is_sanitized(self):
        http_client = httpx.AsyncClient
        fake = httpx.MockTransport(lambda request: httpx.Response(200, text="provider internal data"))
        settings = LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1")
        with (
            patch("app.planning_llm.httpx.AsyncClient", lambda **kwargs: http_client(transport=fake, **kwargs)),
            self.assertRaises(LLMError) as raised,
        ):
            await ChatInterpreter(settings).interpret(PlanRequest(message="Gezi planla"), None, None)
        self.assertEqual(raised.exception.code, "llm_invalid_response")
        self.assertNotIn("provider internal data", str(raised.exception))


class PlannerTest(unittest.IsolatedAsyncioTestCase):
    async def run_plan(self, action, queries, preferences=None, *, mocked=True):
        interpreter = AsyncMock()
        interpreter.interpret.return_value = Intent(
            action=action, queries=queries, reply="Kısa yanıt",
            preferences=preferences or {},
        )
        with patch("app.planner.mcp_session", lambda: client(mocked=mocked)):
            return await Planner(interpreter).run(PlanRequest(message="Örnek istek"))

    async def test_real_protocol_multi_tool_and_estimate(self):
        result, state = await self.run_plan("plan", ["park", "bahçe"])
        self.assertEqual(result.status, "partial")
        self.assertEqual(len(result.stops), 2)
        self.assertEqual(result.stops[1].inbound_route.distance_m, 1500)
        self.assertEqual(result.estimated_duration_minutes, 79)
        self.assertIsNone(result.estimated_admission_try)
        self.assertEqual(state.iterations, 1)
        self.assertEqual([call.tool_name for call in state.calls], [
            "search_places", "search_places", "get_place_details", "get_place_details",
            "get_route", "validate_itinerary",
        ])

    async def test_replans_when_category_fails(self):
        result, state = await self.run_plan("plan", ["replan"], {"preferred_categories": ["museum"]})
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.stops[0].details.place.place_id, SECOND)
        self.assertEqual(state.iterations, 2)
        self.assertEqual([call.tool_name for call in state.calls].count("validate_itinerary"), 2)
        self.assertIn("find_alternatives", [call.tool_name for call in state.calls])

    async def test_complete_plan_passes_validation(self):
        result, state = await self.run_plan("plan", ["full-a", "full-b"], {
            "earliest_start": "2026-12-06T10:00:00+03:00",
        })
        self.assertEqual(result.status, "ready")
        self.assertEqual(result.validation.status, "passed")
        self.assertEqual(len(result.stops), 2)
        self.assertEqual(state.iterations, 1)

    async def test_route_failure_replans_and_validates_replacement(self):
        result, state = await self.run_plan("plan", ["park", "route retry"])
        self.assertEqual(result.stops[-1].details.place.place_id, THIRD)
        self.assertIsNotNone(result.stops[-1].inbound_route)
        self.assertEqual(state.iterations, 2)
        self.assertEqual([call.tool_name for call in state.calls].count("validate_itinerary"), 2)
        self.assertIn("find_alternatives", [call.tool_name for call in state.calls])

    async def test_replanning_stops_when_no_new_candidate_fits(self):
        result, state = await self.run_plan("plan", ["park"], {"max_total_minutes": 1})
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.stops, [])
        self.assertLessEqual(state.iterations, 3)

    async def test_search_uses_one_tool(self):
        result, state = await self.run_plan("search", ["park"])
        self.assertEqual(result.kind, "locations")
        self.assertEqual([call.tool_name for call in state.calls], ["search_places"])

    async def test_no_tools_for_answer_or_blocking_clarification(self):
        for action, kind in (("answer", "answer"), ("clarify", "clarification")):
            result, state = await self.run_plan(action, [])
            self.assertEqual(result.kind, kind)
            self.assertEqual(state.calls, [])

    async def test_api_key_error_is_safe_on_real_protocol(self):
        result, state = await self.run_plan("plan", ["park"], mocked=False)
        self.assertEqual(result.status, "failed")
        self.assertIn("ORS_API_KEY", result.message)
        self.assertEqual(state.calls[0].status, "failed")

    async def test_tool_error_does_not_store_upstream_payload(self):
        result, state = await self.run_plan("plan", ["rate limit"])
        self.assertEqual(result.status, "failed")
        self.assertIn("kota", result.message)
        self.assertNotIn("test-only", state.calls[0].result_summary)


class APITest(unittest.TestCase):
    def test_openapi_health_schema_and_consistent_errors(self):
        with TestClient(app) as http:
            self.assertEqual(http.get("/api/v1/health").json(), {"status": "ok"})
            self.assertEqual(http.get("/health").status_code, 200)
            schema = http.get("/openapi.json").json()
            api_paths = {path for path in schema["paths"] if path.startswith("/api/v1")}
            self.assertEqual(api_paths, {
                "/api/v1/plans", "/api/v1/plans/{plan_id}", "/api/v1/plans/{plan_id}/revisions",
                "/api/v1/places/search", "/api/v1/agent-runs/{run_id}/tool-calls", "/api/v1/health",
            })
            self.assertEqual(
                schema["paths"]["/api/v1/plans"]["post"]["responses"]["422"]["content"]
                ["application/json"]["schema"]["$ref"], "#/components/schemas/ErrorResponse",
            )
            invalid = http.post("/api/v1/plans", json={"message": "  "})
            self.assertEqual(invalid.status_code, 422)
            self.assertEqual(invalid.json()["error"]["code"], "invalid_request")

    def test_greeting_works_without_llm_database_or_tools(self):
        with patch("app.planner.mcp_session", side_effect=AssertionError("unexpected MCP call")), TestClient(app) as http:
            reply = http.post("/api/v1/plans", json={"message": "Selam!"})
            self.assertEqual(reply.status_code, 200)
            self.assertEqual(reply.json()["kind"], "answer")
            self.assertIsNone(reply.json()["run_id"])

    def test_missing_llm_configuration_has_safe_json(self):
        app.dependency_overrides[get_planner] = lambda: Planner(ChatInterpreter(LLMSettings(llm_api_key="")))
        self.addCleanup(app.dependency_overrides.clear)
        with TestClient(app) as http:
            reply = http.post("/api/v1/plans", json={"message": "Kadıköy'de bir plan yap"})
            self.assertEqual(reply.status_code, 503)
            self.assertEqual(reply.json()["error"]["code"], "llm_not_configured")

    def test_places_rest_uses_discovered_tool(self):
        with patch("app.planner.mcp_session", client), TestClient(app) as http:
            reply = http.get("/api/v1/places/search", params={"query": "park", "limit": 1})
            self.assertEqual(reply.status_code, 200)
            self.assertEqual(len(reply.json()["candidates"]), 1)

    @unittest.skipUnless(os.getenv("NLP_TEST_POSTGRES") == "1", "requires isolated migrated PostgreSQL")
    def test_saved_plan_and_immutable_revision_with_safe_tool_calls(self):
        llm = AsyncMock()
        llm.interpret.side_effect = [
            Intent(action="plan", queries=["park", "bahçe"]),
            Intent(action="plan", queries=["replan"], preferences={"preferred_categories": ["museum"]}),
        ]
        app.dependency_overrides[get_planner] = lambda: Planner(llm)
        self.addCleanup(app.dependency_overrides.clear)
        with patch("app.planner.mcp_session", client), TestClient(app) as http:
            response = http.post("/api/v1/plans", json={"message": "İki duraklı gezi"})
            self.assertEqual(response.status_code, 200, response.text)
            initial = response.json()
            plan_id = initial["plan_id"]
            self.assertEqual(http.get(f"/api/v1/plans/{plan_id}").json(), initial)
            revised = http.post(f"/api/v1/plans/{plan_id}/revisions", json={"feedback": "Bir müzeye gidelim."})
            self.assertEqual(revised.status_code, 200, revised.text)
            revision = revised.json()
            self.assertNotEqual(revision["plan_id"], plan_id)
            self.assertEqual(revision["parent_plan_id"], plan_id)
            self.assertEqual(http.get(f"/api/v1/plans/{plan_id}").json(), initial)
            calls = http.get(f"/api/v1/agent-runs/{revision['run_id']}/tool-calls").json()["tool_calls"]
            self.assertTrue(calls)
            self.assertIn("find_alternatives", [call["tool_name"] for call in calls])
            self.assertEqual(set(calls[0]), {"tool_name", "status", "started_at", "duration_ms", "result_summary"})
            self.assertEqual(http.get(f"/api/v1/plans/{uuid4()}").json()["error"]["code"], "plan_not_found")
