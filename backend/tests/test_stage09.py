"""Controlled providers and model; real MCP stdio for stage 09 regressions."""
import json
import re
import sys
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs
from unittest.mock import patch

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from app.mcp_server import create_server
from app.planner import Planner, listing_count
from app.planning_contracts import AgentToolDecision, Intent, PlanRequest
from app.planning_llm import LLMError
from app.travel.discovery import categories_for
from test_mcp_tools import fake_gateway


def gateway(pool):
    def handle(request):
        if request.url.path == '/pelias/v1/search' and request.url.params.get('text') == 'Fatih':
            return httpx.Response(200, json={'features': [{'geometry': {'type': 'Point', 'coordinates': [28.96,41.01]}, 'properties': {'gid': 'osm:county:1', 'name': 'Fatih', 'region': 'İstanbul', 'county': 'Fatih', 'layer': 'county'}}]})
        if request.url.host == 'overpass-api.de':
            query = parse_qs(request.content.decode())['data'][0]
            if 'area.scope' in query:
                return httpx.Response(200, json={'elements': [
                    {'type': 'node', 'id': 900+i, 'lat': 41.01+i*.0004, 'lon': 28.96,
                     'tags': {'name': f'Kontrollü Kütüphane {i}', 'amenity': 'library'}} for i in range(pool)]})
            ids = re.findall(r'node\(id:([\d,]+)\)', query)
            if ids:
                return httpx.Response(200, json={'elements': [{'type': 'node', 'id': int(i), 'tags': {'amenity': 'library'}} for group in ids for i in group.split(',')]})
        return fake_gateway(request)
    return handle


@asynccontextmanager
async def fixture(pool=25):
    params = StdioServerParameters(command=sys.executable,
        args=[str(Path(__file__).resolve()), 'serve', str(pool)],
        env={'ORS_API_KEY': '', 'PYTHONPATH': str(Path(__file__).resolve().parents[1])})
    async with stdio_client(params) as (incoming, outgoing), ClientSession(incoming, outgoing) as session:
        await session.initialize()
        yield session


class Model:
    def __init__(self, *, count=5, action='search', decision='valid'):
        self.count, self.action, self.decision = count, action, decision
        self.states = []
    async def interpret(self, *args):
        return Intent(action=self.action, queries=['Fatih kütüphane'], requested_result_count=self.count,
                      preferences={'search_area': 'Fatih', 'target_stop_count': 3}, search_context={'category': 'kütüphane'})
    async def select_tool(self, request, intent, state, discovered, allowed):
        self.states.append(state)
        if self.decision == 'error':
            raise LLMError('llm_unavailable', 'Kontrollü hata')
        return AgentToolDecision(tool_name='find_alternatives', arguments={'query_id': 'bad' if self.decision == 'invalid' else 'a0'}, reason='Önceki sonuç hedefe yetmedi; aynı bölgede alternatif ara.', done=False)


class Stage09Test(unittest.IsolatedAsyncioTestCase):
    async def run_search(self, message, pool=25, model=None):
        model = model or Model()
        with patch('app.planner.mcp_session', lambda: fixture(pool)):
            return await Planner(model).run(PlanRequest(message=message))

    def test_listing_count_is_distinct_from_duration_and_stops(self):
        for text, count in [('beş kütüphane',5),('7 kütüphane',7),('on iki kütüphane',12),('yirmi bir kafe',21),('yüz yedi müze',107),('2 saat çalışabileceğim kafeler',5),('üç duraklı gezi',5)]:
            self.assertEqual(listing_count(text,5),count)
        self.assertEqual(categories_for("Bahçelievler'de sosyal tesis"), [])

    async def test_five_and_seven_return_requested_counts_in_one_call(self):
        for message,count in [("Fatih'te beş kütüphane öner.",5),("Fatih'te yedi kütüphane öner.",7)]:
            result,state=await self.run_search(message)
            self.assertEqual((result.requested_result_count,len(result.candidates)),(count,count))
            self.assertEqual([c.tool_name for c in state.calls],['search_places'])
            self.assertEqual(result.preferences.target_stop_count,3)

    async def test_provider_page_limit_does_not_cap_aggregate_results(self):
        model=Model()
        result,state=await self.run_search("Fatih'te yirmi kütüphane öner.",model=model)
        self.assertEqual(len(result.candidates),20)
        self.assertEqual(len({p.place_id for p in result.candidates}),20)
        self.assertEqual([c.tool_name for c in state.calls],['search_places','find_alternatives','find_alternatives'])
        self.assertEqual(model.states[0]['found_result_count'],10)
        self.assertTrue(all(x.status=='accepted' for x in state.trace.decisions))

    async def test_shortfall_repeated_pool_terminates_with_honest_count(self):
        result,state=await self.run_search("Fatih'te yedi kütüphane öner.",pool=5)
        self.assertEqual((len(result.candidates),result.requested_result_count,result.missing_result_count),(5,7,2))
        self.assertEqual(len(state.calls),2)
        self.assertTrue(result.shortfall_reasons)
        self.assertEqual(state.trace.decisions[0].status,'accepted')
        self.assertEqual(state.observations[1]['arguments']['search_area'],'Fatih')

    async def test_excessive_count_is_capped_and_explained(self):
        result,state=await self.run_search("Fatih'te 1000 kütüphane öner.")
        self.assertEqual(result.effective_result_limit,20)
        self.assertEqual(len(result.candidates),20)
        self.assertTrue(any('en fazla 20' in s for s in result.assumptions))
        self.assertLessEqual(len(state.calls),4)

    async def test_llm_failure_and_invalid_selection_use_safe_alternative(self):
        for decision in ['error','invalid']:
            result,state=await self.run_search("Fatih'te yedi kütüphane öner.",pool=5,model=Model(decision=decision))
            self.assertEqual(len(result.candidates),5)
            self.assertEqual(len(state.calls),2)
            self.assertEqual(state.trace.selector_status,'fallback')

    async def test_unsupported_requests_do_not_become_parks(self):
        for message in ["Bahçelievler'de sosyal tesis öner.","İstanbul'da hastane öner.","Fatih'te eczane öner."]:
            with patch('app.planner.mcp_session',side_effect=AssertionError('No tools allowed')):
                result,state=await Planner(Model()).run(PlanRequest(message=message))
            self.assertEqual(result.kind,'answer');self.assertFalse(state.calls)
            self.assertIn('desteklemiyor',result.message)

    async def test_library_route_filters_unrequested_parks(self):
        model=Model(action='plan')
        # Library focus remains hard even though no 'yalnızca' keyword was used.
        with patch('app.planner.mcp_session', lambda: fixture(5)):
            result,state=await Planner(model).run(PlanRequest(message="Fatih'te kütüphane gezi rotası oluştur."))
        self.assertEqual(result.preferences.required_categories,['library'])
        self.assertTrue(result.stops)
        self.assertTrue(all('library' in s.details.place.categories for s in result.stops))
        self.assertTrue(all('park' not in s.query for s in state.trace.searches))


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='serve':
        create_server(api_key='test-only',transport=httpx.MockTransport(gateway(int(sys.argv[2])))).run(transport='stdio')
    else:
        unittest.main()
