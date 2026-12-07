"""Gemini provider envelopes are classified without retaining private payloads."""
import json
import unittest
from unittest.mock import patch

import httpx

from app.planning_contracts import PlanRequest
from app.planning_llm import (
    ChatInterpreter,
    LLMError,
    LLMSettings,
    _safe_provider_error_metadata,
)


class ProviderEnvelopeTest(unittest.TestCase):
    def test_google_single_item_array_has_safe_code_and_status(self):
        reply=httpx.Response(503,json=[{'error':{'code':503,'status':'UNAVAILABLE',
            'message':'PRIVATE_MESSAGE','details':[{'api_key':'PRIVATE_KEY'}]}}])
        self.assertEqual(_safe_provider_error_metadata(reply),('503','UNAVAILABLE'))

    def test_array_does_not_bypass_size_status_or_type_guards(self):
        for payload in [[],[None],[{'error':'PRIVATE_KEY'}],
            [{'error':{'code':'PRIVATE_KEY','status':'PRIVATE status value'}}],
            [{'error':{'code':503,'status':'UNAVAILABLE'}},{}],
            [{'error':{'code':503,'status':'UNAVAILABLE','message':'x'*9000}}]]:
            with self.subTest(payload_type=type(payload).__name__):
                self.assertEqual(_safe_provider_error_metadata(httpx.Response(503,json=payload)),('unknown','unknown'))


class ProviderConnectionTest(unittest.IsolatedAsyncioTestCase):
    async def test_array_503_keeps_bounded_retry_and_logs_no_private_fields(self):
        original_client=httpx.AsyncClient
        count=0
        def handler(request):
            nonlocal count
            count+=1
            return httpx.Response(503,json=[{'error':{'code':503,'status':'UNAVAILABLE',
                'message':'PRIVATE_MESSAGE','details':[{'api_key':'PRIVATE_KEY'}]}}])
        def factory(**kwargs):
            return original_client(transport=httpx.MockTransport(handler),**kwargs)
        model=ChatInterpreter(LLMSettings(llm_api_key='unit-test',llm_base_url='https://model.example/v1'))
        with (
            patch('app.planning_llm.httpx.AsyncClient', factory),
            self.assertLogs('app.planning_llm', level='WARNING') as logs,
            self.assertRaises(LLMError) as raised,
        ):
            await model.interpret(PlanRequest(message='Kafeleri listele.'), None, None)
        self.assertEqual(raised.exception.code,'llm_unavailable')
        self.assertEqual(count,2)
        text=' '.join(logs.output)
        self.assertIn('provider_code=503',text)
        self.assertIn('provider_status=UNAVAILABLE',text)
        for private in ['PRIVATE_MESSAGE','PRIVATE_KEY','unit-test']:
            self.assertNotIn(private,text)
            self.assertNotIn(private,str(raised.exception))

    async def test_intent_json_mode_nulls_and_empty_optional_fields_normalize_safely(self):
        original_client = httpx.AsyncClient
        raw_intent = json.dumps({
            "action": "plan",
            "reply": None,
            "queries": ["Kadıköy sahil", "", "Kadıköy kafe", None],
            "preferences": {
                "max_total_minutes": 120,
                "max_admission_try": "",
                "preferred_categories": ["sahil", "", "kafe"],
                "required_categories": None,
                "wheelchair_required": None,
                "transport_profile": "walking",
                "earliest_start": "",
                "latest_end": "",
                "start_location": "",
                "end_location": "",
                "search_area": "Kadıköy",
                "return_to_start": True,
                "target_stop_count": 3,
                "extra_llm_note": "ignored",
            },
            "search_context": {
                "category": "",
                "geographic_region": "Kadıköy",
                "transit_line": "",
                "station": "",
                "activity": "",
                "requested_features": None,
                "usage_duration_minutes": 0,
            },
        })

        def handler(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": raw_intent}}]})

        model = ChatInterpreter(LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1"))
        with patch(
            "app.planning_llm.httpx.AsyncClient",
            lambda **kwargs: original_client(transport=httpx.MockTransport(handler), **kwargs),
        ):
            intent = await model.interpret(
                PlanRequest(message="Kadıköy'de iki saatlik, üç duraklı sahil ve kafe gezisi planla."),
                None,
                None,
            )
        self.assertEqual(intent.action, "plan")
        self.assertEqual(intent.reply, "")
        self.assertEqual(intent.queries, ["Kadıköy sahil", "Kadıköy kafe"])
        self.assertEqual(intent.preferences.transport_profile, "foot-walking")
        self.assertEqual(intent.preferences.search_area, "Kadıköy")
        self.assertEqual(intent.preferences.target_stop_count, 3)
        self.assertEqual(intent.preferences.max_total_minutes, 120)
        self.assertFalse(intent.preferences.return_to_start)
        self.assertIsNone(intent.search_context.transit_line)
        self.assertIsNone(intent.search_context.usage_duration_minutes)

    async def test_invalid_intent_action_still_fails_and_redacts_values(self):
        original_client = httpx.AsyncClient
        bad_intent = json.dumps({"action": "PRIVATE_INVALID_ACTION", "queries": ["PRIVATE_QUERY"]})

        def handler(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": bad_intent}}]})

        model = ChatInterpreter(LLMSettings(llm_api_key="unit-test", llm_base_url="https://model.example/v1"))
        with (
            patch(
                "app.planning_llm.httpx.AsyncClient",
                lambda **kwargs: original_client(transport=httpx.MockTransport(handler), **kwargs),
            ),
            self.assertLogs("app.planning_llm", level="WARNING") as logs,
            self.assertRaises(LLMError) as raised,
        ):
            await model.interpret(PlanRequest(message="Gezi planla"), None, None)
        self.assertEqual(raised.exception.code, "llm_invalid_response")
        joined = " ".join(logs.output)
        self.assertNotIn("PRIVATE_INVALID_ACTION", joined)
        self.assertNotIn("PRIVATE_QUERY", joined)
