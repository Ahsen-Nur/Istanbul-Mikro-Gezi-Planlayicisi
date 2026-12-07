import json
import os
import ssl
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from app.main import app, get_planner, llm_error, repository
from app.planner import Planner, _safe_trace_text
from app.planning_contracts import (
    AgentRunTrace,
    AgentRunTraceResponse,
    AgentToolDecision,
    BudgetRejectionTrace,
    Intent,
    PlanRequest,
)
from app.planning_llm import ChatInterpreter, LLMError, LLMSettings
from test_mcp_tools import THIRD, client


class ModelAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_model_interpretation_uses_configured_endpoint(self):
        http_client = httpx.AsyncClient
        captured_payload = {}

        def handler(request):
            payload = json.loads(request.content)
            captured_payload.update(payload)
            self.assertEqual(str(request.url), "https://model.example/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer unit-test")
            self.assertEqual(payload["model"], "test-model")
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            self.assertIn("preferences.search_area", payload["messages"][0]["content"])
            self.assertIn("mekân adları uydurmak", payload["messages"][0]["content"])
            answer = json.dumps({"action": "search", "queries": ["Kadıköy park"]})
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

        settings = LLMSettings(
            llm_api_key="unit-test", llm_model="test-model", llm_base_url="https://model.example/v1"
        )
        with patch("app.planning_llm.httpx.AsyncClient", lambda **kwargs: http_client(
            transport=httpx.MockTransport(handler), **kwargs
        )):
            intent = await ChatInterpreter(settings).interpret(
                PlanRequest(message="Kadıköy'de parkları bul", preferences={"target_stop_count": 8}),
                None, None,
            )
        self.assertEqual(intent.action, "search")
        self.assertEqual(intent.queries, ["Kadıköy park"])
        self.assertEqual(
            json.loads(captured_payload["messages"][1]["content"])["target_stop_count"], 8,
        )

    async def test_tool_selection_sends_discovered_schemas_and_current_state(self):
        http_client = httpx.AsyncClient
        captured_payload = {}
        tool_definitions = [{
            "name": "search_places",
            "description": "Mekân arar.",
            "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
        }]
        planning_state = {
            "pending_search_queries": ["Kadıköy park"],
            "previous_tool_results": [{"tool_name": "search_places", "result": {"candidate_count": 0}}],
        }

        def handler(request):
            payload = json.loads(request.content)
            captured_payload.update(payload)
            answer = json.dumps({
                "tool_name": "search_places",
                "arguments": {"query": "Kadıköy park", "limit": 5},
                "reason": "Henüz uygun aday yok.",
                "done": False,
            })
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

        settings = LLMSettings(
            llm_api_key="unit-test", llm_model="test-model", llm_base_url="https://model.example/v1",
        )
        with patch("app.planning_llm.httpx.AsyncClient", lambda **kwargs: http_client(
            transport=httpx.MockTransport(handler), **kwargs
        )):
            decision = await ChatInterpreter(settings).select_tool(
                PlanRequest(message="Kadıköy'de gezilecek yerler bul"),
                Intent(action="plan", queries=["Kadıköy park"]),
                planning_state,
                tool_definitions,
                ["search_places"],
            )

        sent_context = json.loads(captured_payload["messages"][1]["content"])
        self.assertEqual(captured_payload["response_format"], {"type": "json_object"})
        self.assertEqual(sent_context["discovered_tools"], tool_definitions)
        self.assertEqual(sent_context["allowed_tool_names"], ["search_places"])
        self.assertEqual(sent_context["planning_state"], planning_state)
        self.assertEqual(decision.tool_name, "search_places")
        self.assertFalse(decision.done)
        system_prompt = captured_payload["messages"][0]["content"]
        self.assertIn('"tool_name":null', system_prompt)
        self.assertIn('"done":true', system_prompt)

    async def test_malformed_tool_decision_is_rejected(self):
        real_client = httpx.AsyncClient
        for content in (
            "not json",
            json.dumps({
                "tool_name": "search_places", "arguments": {"query": "private-user-value"},
                "done": False,
            }),
        ):
            fake = httpx.MockTransport(lambda request, content=content: httpx.Response(
                200, json={"choices": [{"message": {"content": content}}]},
            ))
            settings = LLMSettings(
                llm_api_key="unit-test", llm_base_url="https://model.example/v1",
            )

            def client_factory(**kwargs):
                kwargs["transport"] = fake
                return real_client(**kwargs)

            with (
                patch("app.planning_llm.httpx.AsyncClient", client_factory),
                self.assertLogs("app.planning_llm", level="WARNING") as captured,
                self.assertRaises(LLMError) as raised,
            ):
                await ChatInterpreter(settings).select_tool(
                    PlanRequest(message="Gezi planla"), Intent(action="plan"),
                    {}, [], ["search_places"],
                )
            self.assertEqual(raised.exception.code, "llm_invalid_response")
            diagnostics = "\n".join(captured.output)
            self.assertIn("loc", diagnostics)
            self.assertIn("type", diagnostics)
            self.assertIn("message", diagnostics)
            self.assertNotIn("private-user-value", diagnostics)

    async def test_invalid_provider_body_is_sanitized(self):
        http_client = httpx.AsyncClient
        fake = httpx.MockTransport(lambda request: httpx.Response(200, text="provider internal data"))
        settings = LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1")
        with (
            patch("app.planning_llm.httpx.AsyncClient", lambda **kwargs: http_client(transport=fake, **kwargs)),
            self.assertLogs("app.planning_llm", level="WARNING") as captured,
            self.assertRaises(LLMError) as raised,
        ):
            await ChatInterpreter(settings).interpret(PlanRequest(message="Gezi planla"), None, None)
        self.assertEqual(raised.exception.code, "llm_invalid_response")
        self.assertNotIn("provider internal data", str(raised.exception))
        self.assertNotIn("provider internal data", "\n".join(captured.output))

    async def test_http_statuses_are_classified_and_retries_are_bounded(self):
        real_client = httpx.AsyncClient
        for status, code, attempts_expected in (
            (400, "llm_bad_request", 1),
            (401, "llm_auth", 1),
            (403, "llm_forbidden", 1),
            (429, "llm_rate_limited", 2),
            (503, "llm_unavailable", 2),
        ):
            attempts = 0

            def handler(request, status=status):
                nonlocal attempts
                attempts += 1
                return httpx.Response(status, json={"internal": "do-not-leak"})

            settings = LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1")
            def client_factory(**kwargs):
                kwargs["transport"] = httpx.MockTransport(handler)
                return real_client(**kwargs)

            with patch("app.planning_llm.httpx.AsyncClient", client_factory), self.assertRaises(LLMError) as raised:
                await ChatInterpreter(settings).interpret(PlanRequest(message="Gezi planla"), None, None)
            self.assertEqual(raised.exception.code, code)
            self.assertEqual(attempts, attempts_expected)
            self.assertNotIn("do-not-leak", str(raised.exception))

    async def test_provider_error_logs_only_allowlisted_metadata(self):
        real_client = httpx.AsyncClient
        attempts = 0
        private_message = "PRIVATE_PROVIDER_MESSAGE_DO_NOT_LOG"

        def handler(request):
            nonlocal attempts
            attempts += 1
            return httpx.Response(503, json={"error": {
                "code": 503,
                "status": "UNAVAILABLE",
                "message": private_message,
                "details": [{"api_key": "PRIVATE_FIELD_DO_NOT_LOG"}],
            }})

        settings = LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1")

        def client_factory(**kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(**kwargs)

        with (
            patch("app.planning_llm.httpx.AsyncClient", client_factory),
            self.assertLogs("app.planning_llm", level="WARNING") as captured,
            self.assertRaises(LLMError) as raised,
        ):
            await ChatInterpreter(settings).interpret(PlanRequest(message="Gezi planla"), None, None)

        logs = "\n".join(captured.output)
        self.assertEqual(raised.exception.code, "llm_unavailable")
        self.assertEqual(attempts, 2)
        self.assertIn("provider_code=503", logs)
        self.assertIn("provider_status=UNAVAILABLE", logs)
        self.assertNotIn(private_message, logs)
        self.assertNotIn("PRIVATE_FIELD_DO_NOT_LOG", logs)
        self.assertNotIn("unit-test", logs)

    async def test_connection_error_retries_once_and_logs_no_transport_details(self):
        real_client = httpx.AsyncClient
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1
            raise httpx.ConnectError("private connection detail", request=request)

        settings = LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1")

        def client_factory(**kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(**kwargs)

        with (
            patch("app.planning_llm.httpx.AsyncClient", client_factory),
            self.assertLogs("app.planning_llm", level="WARNING") as captured,
            self.assertRaises(LLMError) as raised,
        ):
            await ChatInterpreter(settings).interpret(PlanRequest(message="Gezi planla"), None, None)
        self.assertEqual(raised.exception.code, "llm_connection")
        self.assertEqual(attempts, 2)
        self.assertNotIn("private connection detail", "\n".join(captured.output))

    async def test_tls_error_is_classified_without_retry_or_sensitive_details(self):
        real_client = httpx.AsyncClient
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1
            try:
                raise ssl.SSLCertVerificationError("private certificate detail")
            except ssl.SSLError as cause:
                raise httpx.ConnectError("private transport detail", request=request) from cause

        settings = LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1")

        def client_factory(**kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(**kwargs)

        with (
            patch("app.planning_llm.httpx.AsyncClient", client_factory),
            self.assertLogs("app.planning_llm", level="WARNING") as captured,
            self.assertRaises(LLMError) as raised,
        ):
            await ChatInterpreter(settings).interpret(PlanRequest(message="Gezi planla"), None, None)
        self.assertEqual(raised.exception.code, "llm_tls")
        self.assertEqual(attempts, 1)
        self.assertNotIn("private", "\n".join(captured.output))
        self.assertNotIn("private", str(raised.exception))

    async def test_connect_timeout_is_distinct_and_retries_once(self):
        real_client = httpx.AsyncClient
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1
            raise httpx.ConnectTimeout("private timeout detail", request=request)

        settings = LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1")

        def client_factory(**kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(**kwargs)

        with patch("app.planning_llm.httpx.AsyncClient", client_factory), self.assertRaises(LLMError) as raised:
            await ChatInterpreter(settings).interpret(PlanRequest(message="Gezi planla"), None, None)
        self.assertEqual(raised.exception.code, "llm_connect_timeout")
        self.assertEqual(attempts, 2)

    async def test_response_timeout_is_not_retried_and_details_are_sanitized(self):
        real_client = httpx.AsyncClient
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1
            raise httpx.ReadTimeout("private timeout")

        settings = LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1")
        def client_factory(**kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(**kwargs)

        with patch("app.planning_llm.httpx.AsyncClient", client_factory), self.assertRaises(LLMError) as raised:
            await ChatInterpreter(settings).interpret(PlanRequest(message="Gezi planla"), None, None)
        self.assertEqual(raised.exception.code, "llm_timeout")
        self.assertEqual(attempts, 1)
        self.assertNotIn("private timeout", str(raised.exception))


class LLMErrorMappingTest(unittest.IsolatedAsyncioTestCase):
    async def test_upstream_errors_map_to_gateway_statuses(self):
        for code, status in (
            ("llm_bad_request", 502),
            ("llm_auth", 502),
            ("llm_forbidden", 502),
            ("llm_invalid_response", 502),
            ("llm_rate_limited", 429),
            ("llm_connection", 503),
            ("llm_tls", 503),
            ("llm_timeout", 503),
        ):
            with self.subTest(code=code):
                response = await llm_error(None, LLMError(code, "safe provider error"))
                self.assertEqual(response.status_code, status)
                self.assertEqual(json.loads(response.body)["error"]["code"], code)


class PlannerTest(unittest.IsolatedAsyncioTestCase):
    def test_trace_accepts_rejections_beyond_previous_limit(self):
        rejection = BudgetRejectionTrace(
            place_id="openstreetmap:venue:node/101",
            max_total_minutes=120,
            reason="duration_exceeded",
            projected_total_minutes=150,
        )
        trace = AgentRunTrace(budget_rejections=[rejection] * 129)
        self.assertEqual(len(trace.budget_rejections), 129)

    def test_trace_text_redacts_sensitive_values(self):
        private_values = (
            "555 123 4567",
            "person@example.com",
            "api_key=SECRET_VALUE",
            "sk-test-0123456789abcdefgh",
            "12 Cadde",
            "No: 14",
            "29.123456, 41.123456",
        )
        safe = _safe_trace_text(" ".join(private_values))
        for value in private_values:
            self.assertNotIn(value, safe)

    async def run_plan(
        self, action, queries, preferences=None, *, request_preferences=None, mocked=True,
        interpreter=None,
    ):
        if interpreter is None:
            interpreter = AsyncMock()
            interpreter.interpret.return_value = Intent(
                action=action, queries=queries, reply="Kısa yanıt",
                preferences=preferences or {},
            )
        with patch("app.planner.mcp_session", lambda: client(mocked=mocked)):
            return await Planner(interpreter).run(
                PlanRequest(message="Örnek istek", preferences=request_preferences)
            )

    def dynamic_interpreter(self, decisions=None, *, invalid_tool=False, invalid_arguments=False):
        class FakeInterpreter:
            def __init__(self):
                self.select_contexts = []
                self.decision_index = 0

            async def interpret(self, request, previous, feedback):
                return Intent(action="plan", queries=["many", "park"])

            async def select_tool(self, request, intent, state, discovered_tools, allowed_tool_names):
                self.select_contexts.append({
                    "state": state,
                    "tools": discovered_tools,
                    "allowed": allowed_tool_names,
                })
                if decisions is not None:
                    decision = decisions[self.decision_index]
                    self.decision_index += 1
                    return decision
                if invalid_tool:
                    return AgentToolDecision(
                        tool_name="unknown_tool", arguments={}, reason="Invalid tool.", done=False,
                    )
                if invalid_arguments:
                    return AgentToolDecision(
                        tool_name="search_places",
                        arguments={"query": "not-an-allowed-query"},
                        reason="Invalid query.",
                        done=False,
                    )
                if not state["searched_queries"]:
                    return AgentToolDecision(
                        tool_name="search_places",
                        arguments={"query": state["pending_search_queries"][0], "limit": 10},
                        reason="Search the first requested category.",
                        done=False,
                    )
                query = state["available_alternative_queries"][0]
                selected = next(item for item in state["selected_stops"] if item["query"] == query)
                return AgentToolDecision(
                    tool_name="find_alternatives",
                    arguments={
                        "query": query,
                        "excluded_place_id": selected["place_id"],
                        "limit": 9,
                    },
                    reason="Use the search result to expand the candidate pool.",
                    done=False,
                )

        return FakeInterpreter()

    async def test_real_protocol_multi_tool_and_estimate(self):
        result, state = await self.run_plan("plan", ["park", "bahçe"])
        self.assertEqual(result.status, "partial")
        self.assertEqual(len(result.stops), 2)
        self.assertEqual(result.stops[1].inbound_route.distance_m, 1500)
        self.assertEqual(result.estimated_duration_minutes, 79)
        self.assertEqual(result.requested_stop_count, 5)
        self.assertEqual(result.missing_stop_count, 3)
        self.assertIsNone(result.estimated_admission_try)
        self.assertEqual(state.iterations, 1)
        self.assertEqual([call.tool_name for call in state.calls].count("find_alternatives"), 1)
        self.assertEqual([call.tool_name for call in state.calls].count("validate_itinerary"), 1)

    async def test_alternatives_prioritize_preferred_category(self):
        result, state = await self.run_plan(
            "plan", ["replan"], {"preferred_categories": ["museum"], "target_stop_count": 3},
        )
        self.assertEqual(result.status, "partial")
        self.assertGreaterEqual(
            sum(stop.details.category.value == "museum" for stop in result.stops), 2,
        )
        self.assertEqual(state.iterations, 1)
        self.assertEqual([call.tool_name for call in state.calls].count("validate_itinerary"), 1)
        self.assertIn("find_alternatives", [call.tool_name for call in state.calls])

    async def test_agent_selects_alternatives_from_search_result_and_terminates_at_target(self):
        result, state = await self.run_plan(
            "plan", ["many", "park"],
            {"preferred_categories": ["museum"], "target_stop_count": 3},
        )
        discovery_calls = [
            call.tool_name for call in state.calls
            if call.tool_name in {"search_places", "find_alternatives"}
        ]
        self.assertEqual(discovery_calls, ["search_places", "find_alternatives"])
        self.assertEqual(state.agent_steps, 2)
        self.assertEqual(len(result.stops), result.requested_stop_count)

    async def test_llm_selector_uses_search_result_to_choose_next_mcp_tool(self):
        interpreter = self.dynamic_interpreter()
        result, state = await self.run_plan(
            "plan", [], request_preferences={"target_stop_count": 3}, interpreter=interpreter,
        )
        self.assertEqual(
            [call.tool_name for call in state.calls if call.tool_name in {"search_places", "find_alternatives"}],
            ["search_places", "find_alternatives"],
        )
        self.assertEqual(len(interpreter.select_contexts), 2)
        self.assertEqual(interpreter.select_contexts[1]["allowed"], ["find_alternatives"])
        self.assertEqual(
            interpreter.select_contexts[1]["state"]["previous_tool_results"][-1]["tool_name"],
            "search_places",
        )
        self.assertEqual(
            {tool["name"] for tool in interpreter.select_contexts[0]["tools"]},
            {"search_places", "geocode_location", "get_place_details", "get_route", "validate_itinerary", "find_alternatives"},
        )
        self.assertEqual(len(result.stops), 3)
        self.assertEqual(state.trace.selector_status, "active")
        self.assertEqual([item.tool_name for item in state.trace.decisions], [
            "search_places", "find_alternatives",
        ])
        self.assertTrue(state.trace.searches)
        self.assertGreater(state.trace.searches[0].candidate_count, 0)

    async def test_invalid_llm_tool_and_query_fall_back_without_calling_them(self):
        for interpreter in (
            self.dynamic_interpreter(invalid_tool=True),
            self.dynamic_interpreter(invalid_arguments=True),
        ):
            with self.subTest(interpreter=interpreter):
                result, state = await self.run_plan(
                    "plan", [], request_preferences={"target_stop_count": 3}, interpreter=interpreter,
                )
                self.assertNotIn("unknown_tool", [call.tool_name for call in state.calls])
                self.assertNotIn(
                    "not-an-allowed-query",
                    [observation["arguments"].get("query") for observation in state.observations],
                )
                self.assertTrue(any("geçersiz" in item for item in result.assumptions))
                self.assertEqual(state.trace.selector_status, "fallback")
                self.assertIn(
                    state.trace.selector_fallback_reason,
                    {"tool_not_allowed", "search_query_not_allowed"},
                )

    async def test_llm_tool_selection_failure_uses_safe_planner_policy(self):
        class UnavailableInterpreter:
            async def interpret(self, request, previous, feedback):
                return Intent(action="plan", queries=["many", "park"])

            async def select_tool(self, request, intent, state, discovered_tools, allowed_tool_names):
                raise LLMError("llm_unavailable", "Dil modeli şu anda kullanılamıyor.")

        result, state = await self.run_plan(
            "plan", [], request_preferences={"target_stop_count": 3},
            interpreter=UnavailableInterpreter(),
        )
        self.assertEqual(result.status, "partial")
        self.assertTrue(any("Planner kurallarıyla" in item for item in result.assumptions))
        self.assertTrue(any(call.tool_name == "search_places" for call in state.calls))
        self.assertEqual(state.trace.selector_status, "fallback")
        self.assertEqual(state.trace.selector_fallback_reason, "llm_unavailable")

    async def test_duration_budget_counts_every_route_leg_and_visit(self):
        result, state = await self.run_plan(
            "plan", ["many"],
            request_preferences={"target_stop_count": 3, "max_total_minutes": 130},
        )
        self.assertEqual(len(result.stops), 3)
        self.assertEqual(result.estimated_duration_minutes, 128)
        self.assertEqual(result.validation.scheduled_minutes, 128)
        self.assertTrue(all(
            item.projected_total_minutes is None or item.projected_total_minutes <= 130
            for item in state.trace.selections
        ))

    async def test_duration_budget_rejects_candidate_combination_that_does_not_fit(self):
        result, state = await self.run_plan(
            "plan", ["many"],
            request_preferences={"target_stop_count": 3, "max_total_minutes": 120},
        )
        self.assertEqual(len(result.stops), 2)
        self.assertEqual(result.status, "partial")
        self.assertLessEqual(result.validation.scheduled_minutes, 120)
        self.assertTrue(any(
            item.reason == "duration_exceeded" and item.projected_total_minutes == 128
            for item in state.trace.budget_rejections
        ))
        self.assertTrue(any("Süre bütçesi" in item for item in result.shortfall_reasons))

    async def test_no_candidate_fitting_duration_budget_never_returns_success(self):
        result, state = await self.run_plan(
            "plan", ["many"],
            request_preferences={"target_stop_count": 3, "max_total_minutes": 20},
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.stops, [])
        self.assertTrue(state.trace.budget_rejections)
        self.assertTrue(any("Süre bütçesi" in item for item in result.shortfall_reasons))

    async def test_llm_done_still_runs_mandatory_itinerary_validation(self):
        interpreter = self.dynamic_interpreter(decisions=[
            AgentToolDecision(
                tool_name="search_places",
                arguments={"query": "many", "limit": 10},
                reason="Start with the available search.",
                done=False,
            ),
            AgentToolDecision(reason="Stop candidate discovery.", done=True),
        ])
        result, state = await self.run_plan(
            "plan", [], request_preferences={"target_stop_count": 3}, interpreter=interpreter,
        )
        self.assertEqual(result.status, "partial")
        self.assertEqual([call.tool_name for call in state.calls].count("validate_itinerary"), 1)

    async def test_agent_tool_step_limit_stops_discovery_safely(self):
        interpreter = self.dynamic_interpreter()
        with patch("app.planner.MAX_AGENT_STEPS", 1):
            result, state = await self.run_plan(
                "plan", [], request_preferences={"target_stop_count": 3}, interpreter=interpreter,
            )
        self.assertEqual(state.agent_steps, 1)
        self.assertEqual(
            [call.tool_name for call in state.calls if call.tool_name in {"search_places", "find_alternatives"}],
            ["search_places"],
        )
        self.assertEqual(result.status, "partial")
        self.assertTrue(any("sınırına ulaştı" in reason for reason in result.shortfall_reasons))

    async def test_soft_category_preference_does_not_discard_verified_attractions(self):
        result, _ = await self.run_plan(
            "plan", ["many"], {"preferred_categories": ["museum"], "target_stop_count": 3},
        )
        self.assertEqual(len(result.stops), 3)
        self.assertEqual(result.status, "partial")
        findings = [finding for finding in result.validation.findings if finding.code == "category_preference"]
        self.assertTrue(findings)
        self.assertTrue(all(finding.status == "passed" for finding in findings))

    async def test_non_attraction_businesses_are_not_planned_as_stops(self):
        result, _ = await self.run_plan(
            "plan", ["business-only"],
            request_preferences={"target_stop_count": 3},
        )
        self.assertEqual(result.status, "partial")
        self.assertEqual([stop.details.place.name for stop in result.stops], ["Test Cafe"])
        self.assertNotIn("Test University", [stop.details.place.name for stop in result.stops])

    async def test_planner_uses_bounded_category_fallbacks_for_missing_stops(self):
        result, _ = await self.run_plan(
            "plan", ["business-only"],
            request_preferences={"target_stop_count": 3, "search_area": "Ümraniye"},
        )
        self.assertEqual(len(result.stops), 3)
        self.assertEqual(result.missing_stop_count, 0)
        self.assertEqual(result.shortfall_reasons, [])
        self.assertTrue(any("Park" in stop.details.place.name for stop in result.stops))
        self.assertTrue(any("ek kategori aramaları" in item for item in result.assumptions))

    async def test_complete_plan_passes_validation(self):
        result, state = await self.run_plan("plan", ["full-a", "full-b", "full-c"], {
            "target_stop_count": 3,
            "earliest_start": "2026-12-06T10:00:00+03:00",
        })
        self.assertEqual(result.status, "ready")
        self.assertEqual(result.validation.status, "passed")
        self.assertEqual(len(result.stops), 3)
        self.assertEqual(result.missing_stop_count, 0)
        self.assertEqual(state.iterations, 1)

    async def test_complete_plan_with_source_backed_constraints_is_ready(self):
        """Controlled provider data, real MCP; this is not live venue evidence."""
        result, state = await self.run_plan("plan", ["complete-evidence"], {
            "target_stop_count": 3,
            "earliest_start": "2026-12-06T10:00:00+03:00",
            "latest_end": "2026-12-06T13:00:00+03:00",
            "max_total_minutes": 150,
            "max_admission_try": "0",
            "wheelchair_required": True,
            "transport_profile": "foot-walking",
            "preferred_categories": ["park"],
        })
        self.assertEqual(result.status, "ready")
        self.assertEqual(result.validation.status, "passed")
        self.assertEqual(result.validation.findings, [])
        self.assertEqual(len(result.stops), 3)
        self.assertEqual(result.missing_stop_count, 0)
        self.assertEqual(result.estimated_duration_minutes, 128)
        self.assertEqual(result.estimated_admission_try, 0)
        self.assertTrue(all(stop.inbound_route for stop in result.stops[1:]))
        for stop in result.stops:
            for field in ("category", "opening_hours", "admission_fee",
                          "wheelchair_accessible", "wifi", "power_outlets", "laptop_friendly"):
                fact = getattr(stop.details, field)
                self.assertEqual(fact.status, "known", field)
                self.assertIsNotNone(fact.source, field)
                self.assertIsNotNone(fact.verified_at, field)
            self.assertEqual(stop.details.visit_minutes.status, "estimated")
        calls = {call.tool_name for call in state.calls}
        self.assertTrue({"search_places", "find_alternatives", "get_place_details",
                         "get_route", "validate_itinerary"}.issubset(calls))
        self.assertTrue(all(call.status == "succeeded" for call in state.calls))

    async def test_accessibility_preference_reaches_itinerary_validation(self):
        result, _ = await self.run_plan(
            "plan", ["full-a", "full-b", "full-c"],
            {"target_stop_count": 3, "wheelchair_required": True, "transport_profile": "foot-walking"},
        )
        self.assertEqual(result.status, "partial")
        self.assertIn("accessibility", {finding.code for finding in result.validation.findings})

    async def test_route_failure_replans_and_validates_replacement(self):
        result, state = await self.run_plan(
            "plan", ["park", "route retry"], request_preferences={"target_stop_count": 3},
        )
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.stops[-1].details.place.place_id, THIRD)
        self.assertTrue(all(stop.inbound_route is not None for stop in result.stops[1:]))
        self.assertEqual(state.iterations, 2)
        self.assertEqual([call.tool_name for call in state.calls].count("validate_itinerary"), 2)
        self.assertIn("find_alternatives", [call.tool_name for call in state.calls])

    async def test_replanned_replacement_must_fit_duration_budget(self):
        async def projected_total(tools, selected, origin, destination, profile):
            return 150 if any(place.place_id == THIRD for _, place in selected) else 30

        with patch("app.planner._projected_total_minutes", side_effect=projected_total):
            result, state = await self.run_plan(
                "plan", ["park", "route retry"],
                request_preferences={"target_stop_count": 3, "max_total_minutes": 120},
            )

        self.assertNotIn(THIRD, {stop.details.place.place_id for stop in result.stops})
        self.assertTrue(any(
            item.place_id == THIRD and item.reason == "duration_exceeded"
            for item in state.trace.budget_rejections
        ))

    async def test_replanning_stops_when_no_new_candidate_fits(self):
        result, state = await self.run_plan("plan", ["park"], {"max_total_minutes": 1})
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.stops, [])
        self.assertEqual(result.missing_stop_count, 5)
        self.assertIn("Süre bütçesi nedeniyle uygun adaylar plana eklenmedi.", result.shortfall_reasons)
        self.assertLessEqual(state.iterations, 3)

    async def test_default_three_and_eight_stop_targets(self):
        default_result, _ = await self.run_plan("plan", ["many"])
        three_result, _ = await self.run_plan(
            "plan", ["many"], request_preferences={"target_stop_count": 3},
        )
        eight_result, _ = await self.run_plan(
            "plan", ["many"], request_preferences={"target_stop_count": 8},
        )
        self.assertEqual((default_result.requested_stop_count, len(default_result.stops)), (5, 5))
        self.assertEqual((three_result.requested_stop_count, len(three_result.stops)), (3, 3))
        self.assertEqual((eight_result.requested_stop_count, len(eight_result.stops)), (8, 8))
        self.assertEqual(default_result.end_point.place_id, default_result.stops[-1].details.place.place_id)
        self.assertIsNone(default_result.ending_route)

    async def test_successful_later_search_does_not_report_obsolete_shortfall(self):
        result, _ = await self.run_plan(
            "plan", ["missing", "many"], request_preferences={"target_stop_count": 3},
        )
        self.assertEqual(len(result.stops), 3)
        self.assertEqual(result.missing_stop_count, 0)
        self.assertEqual(result.shortfall_reasons, [])

    async def test_start_location_is_not_repeated_as_a_visit(self):
        result, _ = await self.run_plan(
            "plan", ["origin duplicate"],
            request_preferences={"start_location": "origin address", "target_stop_count": 3},
        )
        self.assertEqual(result.start_point.place_id, "openstreetmap:venue:node/105")
        self.assertNotIn(result.start_point.place_id, {stop.details.place.place_id for stop in result.stops})
        self.assertEqual(result.end_point.place_id, result.stops[-1].details.place.place_id)

    async def test_search_area_is_geocoded_and_excludes_distant_results(self):
        result, state = await self.run_plan(
            "plan", ["park"],
            {"target_stop_count": 3, "search_area": "Ümraniye"},
        )
        self.assertEqual(result.preferences.search_area, "Ümraniye")
        self.assertEqual(len(result.stops), 3)
        self.assertEqual(result.missing_stop_count, 0)
        self.assertNotIn(
            "openstreetmap:venue:node/999",
            {stop.details.place.place_id for stop in result.stops},
        )
        self.assertEqual(
            [call.tool_name for call in state.calls].count("geocode_location"),
            1,
        )

    async def test_duplicate_search_results_are_removed_and_shortfall_is_explained(self):
        result, _ = await self.run_plan(
            "plan", ["duplicate-a", "duplicate-b", "duplicate-c"],
            request_preferences={"target_stop_count": 3},
        )
        place_ids = [stop.details.place.place_id for stop in result.stops]
        self.assertEqual(len(place_ids), len(set(place_ids)))
        self.assertLess(len(place_ids), result.requested_stop_count)
        self.assertEqual(result.missing_stop_count, result.requested_stop_count - len(place_ids))
        self.assertTrue(result.shortfall_reasons)
        self.assertIn("kısmi plan", result.message)

    async def test_requested_end_location_is_a_route_endpoint_not_a_stop(self):
        result, state = await self.run_plan(
            "plan", ["many"],
            request_preferences={"target_stop_count": 3, "end_location": "end address"},
        )
        self.assertEqual(result.end_point.place_id, "openstreetmap:venue:node/106")
        self.assertNotIn(result.end_point.place_id, {stop.details.place.place_id for stop in result.stops})
        self.assertIsNotNone(result.ending_route)
        self.assertIn("get_route", [call.tool_name for call in state.calls])

    async def test_return_to_start_adds_final_route_and_keeps_origin_out_of_stops(self):
        result, state = await self.run_plan(
            "plan", ["many"], request_preferences={
                "target_stop_count": 3, "start_location": "origin address", "return_to_start": True,
            },
        )
        self.assertEqual(result.end_point.place_id, result.start_point.place_id)
        self.assertIsNotNone(result.ending_route)
        self.assertNotIn(result.start_point.place_id, {stop.details.place.place_id for stop in result.stops})
        self.assertEqual([call.tool_name for call in state.calls].count("get_route"), 4)

    async def test_search_uses_one_tool(self):
        model = AsyncMock()
        model.interpret.return_value = Intent(action="search", queries=["park"], requested_result_count=1)
        result, state = await self.run_plan("search", ["park"], interpreter=model)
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

    async def test_search_failure_preserves_existing_candidates_without_retrying(self):
        result, state = await self.run_plan(
            "plan", ["few", "rate limit"],
            request_preferences={"target_stop_count": 3},
        )
        discovery_calls = [
            call.tool_name for call in state.calls
            if call.tool_name in {"search_places", "find_alternatives"}
        ]
        self.assertEqual(discovery_calls, ["search_places", "search_places"])
        self.assertEqual(len(result.stops), 1)
        self.assertEqual(result.status, "partial")
        self.assertTrue(any("kota" in item for item in result.assumptions))


class APITest(unittest.TestCase):
    def test_openapi_health_schema_and_consistent_errors(self):
        with TestClient(app) as http:
            self.assertEqual(http.get("/api/v1/health").json(), {"status": "ok"})
            self.assertEqual(http.get("/health").status_code, 200)
            schema = http.get("/openapi.json").json()
            api_paths = {path for path in schema["paths"] if path.startswith("/api/v1")}
            self.assertEqual(api_paths, {
                "/api/v1/plans", "/api/v1/plans/{plan_id}", "/api/v1/plans/{plan_id}/revisions",
                "/api/v1/places/search", "/api/v1/agent-runs/{run_id}/tool-calls",
                "/api/v1/agent-runs/{run_id}/trace", "/api/v1/health",
            })
            self.assertEqual(
                schema["paths"]["/api/v1/plans"]["post"]["responses"]["422"]["content"]
                ["application/json"]["schema"]["$ref"], "#/components/schemas/ErrorResponse",
            )
            invalid = http.post("/api/v1/plans", json={"message": "  "})
            self.assertEqual(invalid.status_code, 422)
            self.assertEqual(invalid.json()["error"]["code"], "invalid_request")
            for count in (2, 9):
                invalid_count = http.post("/api/v1/plans", json={
                    "message": "Gezi planla", "preferences": {"target_stop_count": count},
                })
                self.assertEqual(invalid_count.status_code, 422)
                self.assertIn("preferences.target_stop_count", invalid_count.json()["error"]["message"])

    def test_agent_run_trace_endpoint_exposes_safe_trace(self):
        run_id = uuid4()
        record = AgentRunTraceResponse(
            run_id=run_id,
            status="succeeded",
            trace=AgentRunTrace(
                selector_status="fallback",
                selector_fallback_reason="llm_invalid_response",
                searches=[{
                    "tool_name": "search_places", "query": "Ümraniye park",
                    "candidate_count": 4, "eligible_candidate_count": 2, "status": "succeeded",
                }],
            ),
            tool_calls=[],
        )

        class FakeStorage:
            def run_trace(self, requested_run_id):
                return record if requested_run_id == run_id else None

        app.dependency_overrides[repository] = lambda: FakeStorage()
        self.addCleanup(app.dependency_overrides.clear)
        with TestClient(app) as http:
            response = http.get(f"/api/v1/agent-runs/{run_id}/trace")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["trace"]["selector_fallback_reason"], "llm_invalid_response")
        self.assertEqual(response.json()["trace"]["searches"][0]["candidate_count"], 4)

    def test_return_preferences_require_unambiguous_endpoints(self):
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            PlanRequest(message="Dönüşlü gezi", preferences={"return_to_start": True})
        with self.assertRaises(ValidationError):
            PlanRequest(message="Dönüşlü gezi", preferences={
                "start_location": "Üsküdar", "end_location": "Kadıköy", "return_to_start": True,
            })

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
            Intent(action="search", queries=["park"], requested_result_count=1),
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
            trace = http.get(f"/api/v1/agent-runs/{revision['run_id']}/trace")
            self.assertEqual(trace.status_code, 200, trace.text)
            self.assertIn("selector_status", trace.json()["trace"])
            self.assertEqual(trace.json()["trace"]["plan_status"], revision["status"])
            self.assertEqual(trace.json()["trace"]["goal_met"], revision["status"] == "ready")
            self.assertEqual(http.get(f"/api/v1/plans/{uuid4()}").json()["error"]["code"], "plan_not_found")
            listing_response = http.post('/api/v1/plans', json={'message': 'Bir park öner.'})
            self.assertEqual(listing_response.status_code, 200)
            listing = listing_response.json()
            self.assertEqual(listing['kind'], 'locations')
            self.assertEqual(listing['requested_result_count'], 1)
            self.assertEqual(http.get(f"/api/v1/plans/{listing['plan_id']}").json(), listing)
            self.assertEqual(listing['candidates'][0]['coordinate'], http.get(f"/api/v1/plans/{listing['plan_id']}").json()['candidates'][0]['coordinate'])
