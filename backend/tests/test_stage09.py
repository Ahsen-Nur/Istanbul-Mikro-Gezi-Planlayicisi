"""Controlled providers and model; real MCP stdio for stage 09 regressions."""
import re
import sys
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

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
            self.assertEqual(result.kind,'answer')
            self.assertFalse(state.calls)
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


class Stage11VenueMetadataTest(unittest.IsolatedAsyncioTestCase):
    def test_extended_opening_hours_parses_real_museum_and_cafe_rules(self):
        from app.travel.osm import parse_opening_hours
        # Museum closed on Monday + quoted comment + trailing semicolon
        museum = parse_opening_hours('Tu-Su 09:00-18:00; Mo off;')
        self.assertIsNotNone(museum)
        self.assertEqual([w.weekday for w in museum], [1, 2, 3, 4, 5, 6])
        # Override rule (Friday late closing) + single-digit hour + en-dash
        override = parse_opening_hours('Mo-Su 9:00–19:00; Fr 10:00-22:00 "Cuma"')
        self.assertIsNotNone(override)
        friday = [w for w in override if w.weekday == 4]
        self.assertEqual((friday[0].opens.hour, friday[0].closes.hour), (10, 22))
        # Comma-separated weekday blocks
        cafe = parse_opening_hours('Mo-Fr 08:00-22:00, Sa,Su 09:30-23:00')
        self.assertIsNotNone(cafe)
        self.assertEqual(len(cafe), 7)
        # Holiday/astronomical/seasonal rules remain None for strict validation safety
        self.assertIsNone(parse_opening_hours('Mo-Fr 09:00-17:00; PH off'))
        self.assertIsNone(parse_opening_hours('sunrise-sunset'))
        self.assertIsNone(parse_opening_hours('May-Sep 09:00-19:00'))

    async def test_heigit_poi_partial_tags_are_enriched_and_unverified_fees_are_not_fabricated(self):
        from datetime import UTC, datetime

        from app.travel.catalog import place_details
        from app.travel.contracts import Coordinate, PlaceCandidate, Source
        from app.travel.heigit import BASE_URL, HeiGIT
        from app.travel.osm import OpenStreetMap, enriched_candidate

        def handler(req: httpx.Request) -> httpx.Response:
            if req.url.host == 'overpass-api.de':
                return httpx.Response(200, json={'elements': [{
                    'type': 'node', 'id': 8801,
                    'tags': {
                        'name': 'Zengin Kafe', 'amenity': 'cafe',
                        'opening_hours': 'Mo-Fr 08:00-22:00, Sa-Su 09:00-23:00',
                        'internet_access': 'wlan;wired', 'internet_access:fee': 'no',
                        'socket:schuko': '6', 'laptop': 'yes', 'wheelchair': 'limited',
                    },
                }, {
                    'type': 'way', 'id': 8802,
                    'tags': {
                        'name': 'Zengin Müze', 'tourism': 'museum',
                        'opening_hours': 'Tu-Su 09:00-17:00; Mo off',
                        'fee': 'yes', 'wheelchair': 'designated',
                    },
                }]})
            if req.url.path == '/pelias/v1/search':
                return httpx.Response(200, json={'features': [{
                    'geometry': {'type': 'Point', 'coordinates': [28.97, 41.01]},
                    'properties': {
                        'gid': 'openstreetmap:venue:node/8803', 'name': 'Addendum Kafe',
                        'region': 'İstanbul', 'county': 'Fatih', 'category': ['cafe'],
                        'addendum': {'osm': {'wifi': 'free', 'opening_hours': '24/7'}},
                    },
                }]})
            raise AssertionError(f'Unexpected request: {req.url}')

        src = Source(provider='heigit-poi', url='https://www.openstreetmap.org/node/8801',
                     attribution='© OSM', dataset='openstreetmap', retrieved_at=datetime.now(UTC))
        cafe = PlaceCandidate(place_id='openstreetmap:venue:node/8801', name='Zengin Kafe',
                              coordinate=Coordinate(longitude=28.98, latitude=41.02),
                              categories=['amenity=cafe', 'cafe'], region='İstanbul', district='Fatih', source=src)
        museum = PlaceCandidate(place_id='openstreetmap:venue:way/8802', name='Zengin Müze',
                                coordinate=Coordinate(longitude=28.98, latitude=41.01),
                                categories=['tourism=museum', 'museum'], region='İstanbul', district='Fatih',
                                source=src.model_copy(update={'url': 'https://www.openstreetmap.org/way/8802'}))

        async with httpx.AsyncClient(base_url=BASE_URL, transport=httpx.MockTransport(handler)) as http:
            osm = OpenStreetMap(http)
            # Simulate partial HeiGIT POI tags seeded during discovery:
            osm.seed_partial_tags(cafe.place_id, {'name': 'Zengin Kafe', 'amenity': 'cafe'})
            osm.seed_partial_tags(museum.place_id, {'name': 'Zengin Müze', 'tourism': 'museum'})
            tags, status = await osm.tags_for([cafe, museum])
            self.assertEqual(status, 'available')
            enriched_cafe = enriched_candidate(cafe, tags[cafe.place_id], osm_metadata_status=status)
            self.assertEqual(enriched_cafe.facts.opening_hours.status, 'known')
            self.assertEqual(enriched_cafe.facts.wifi.value, True)
            self.assertEqual(enriched_cafe.facts.power_outlets.value, True)
            self.assertEqual(enriched_cafe.facts.laptop_friendly.value, True)
            self.assertEqual(enriched_cafe.facts.wheelchair_accessible.status, 'unknown')
            self.assertIn('sınırlı', enriched_cafe.facts.wheelchair_accessible.note)

            museum_details = place_details(museum, None, osm_tags=tags[museum.place_id], osm_metadata_status=status)
            self.assertEqual(museum_details.opening_hours.status, 'known')
            self.assertEqual(len(museum_details.opening_hours.value), 6)
            self.assertEqual(museum_details.admission_fee.status, 'unknown')
            self.assertIsNone(museum_details.admission_fee.value)
            self.assertIn('ücretli', museum_details.admission_fee.note)
            self.assertEqual(museum_details.wheelchair_accessible.value, True)

            heigit = HeiGIT(http, 'test-only')
            pelias_items = await heigit.search('Addendum Kafe', limit=1)
            self.assertEqual(heigit.addendum_tags[pelias_items[0].place_id]['wifi'], 'free')


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='serve':
        create_server(api_key='test-only',transport=httpx.MockTransport(gateway(int(sys.argv[2])))).run(transport='stdio')
    else:
        unittest.main()
