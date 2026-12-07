import json
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

import httpx

from app.planner import Planner, _normalized_name, _same_place
from app.planning_contracts import AgentToolDecision, Intent, PlanRequest
from app.travel.catalog import place_details
from app.travel.contracts import Coordinate, PlaceCandidate, Source
from app.travel.discovery import discover
from app.travel.geography import in_istanbul, same_region
from app.travel.osm import OpenStreetMap, is_visit_worthy
from test_mcp_tools import client


def candidate(name='Kadıköy', **changes):
    return PlaceCandidate(place_id='openstreetmap:venue:node/1', name=name,
        coordinate=Coordinate(longitude=29.06, latitude=40.98), region='İstanbul', district='Kadıköy',
        source=Source(provider='test',url='https://example.test',attribution='test',retrieved_at=datetime.now(UTC)),
        **changes)


class GeographyRegressionTest(unittest.TestCase):
    def test_turkish_ascii_district_names_are_equal(self):
        for first, second in [('Kadıköy','KADIKOY'),('Şişli','Sisli'),('Üsküdar','USKUDAR'),('Kağıthane','Kagithane')]:
            self.assertEqual(_normalized_name(first), _normalized_name(second))

    def test_same_name_wrong_province_is_rejected(self):
        good=candidate()
        bad=good.model_copy(update={'region':'Kocaeli','district':'İzmit'})
        self.assertTrue(in_istanbul(good))
        self.assertFalse(in_istanbul(bad))
        self.assertTrue(same_region(good,'kadikoy'))
        self.assertFalse(same_region(bad,'Kadıköy'))

    def test_nearby_wrong_district_and_unknown_context_are_rejected(self):
        self.assertFalse(same_region(candidate().model_copy(update={'district':'Üsküdar'}),'Kadıköy'))
        self.assertFalse(in_istanbul(candidate().model_copy(update={'region':None})))

    def test_coordinate_duplicates_and_misleading_artwork_are_rejected(self):
        original=candidate('Müze',categories=['museum'])
        self.assertTrue(_same_place(original, original.model_copy(update={'place_id':'other','name':'Different'})))
        self.assertFalse(is_visit_worthy(candidate('Kadıköy Düğün Salonu',categories=['tourism=artwork'])))
        self.assertFalse(is_visit_worthy(candidate('Petrol',categories=['amenity=fuel','tourism=attraction'])))
        self.assertTrue(is_visit_worthy(candidate('Kafe',categories=['amenity=cafe'])))

    def test_unverified_amenities_are_not_inferred(self):
        result=place_details(candidate('Kafe',categories=['cafe']),None)
        for name in ['wifi','power_outlets','laptop_friendly','opening_hours','admission_fee','wheelchair_accessible']:
            value=getattr(result,name)
            self.assertEqual(value.status,'unknown')
            self.assertIsNone(value.value)
        result=place_details(candidate(),None,osm_tags={'internet_access':'wlan','socket':'yes'})
        self.assertTrue(result.wifi.value)
        self.assertTrue(result.power_outlets.value)
        self.assertIsNone(result.laptop_friendly.value)


class DiscoveryRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def test_admin_scoped_poi_discovery_is_cached_and_deduplicated(self):
        calls=[]
        def handler(request):
            from urllib.parse import parse_qs
            q=parse_qs(request.content.decode())['data'][0]
            self.assertIn('TR-34',q)
            self.assertIn('Kartal',q)
            self.assertIn('amenity',q)
            self.assertNotIn('Authorization',request.headers)
            calls.append(q)
            node={'type':'node','id':1,'lat':40.9,'lon':29.2,'tags':{'name':'Gerçek Kaynak Kafesi','amenity':'cafe'}}
            return httpx.Response(200,json={'elements':[node,node]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            osm=OpenStreetMap(http)
            first,status=await discover(osm,'Kartal kafe','Kartal',None)
            second,_=await discover(osm,'Kartal kafeler','Kartal',None)
        self.assertEqual(status,'available')
        self.assertEqual(len(first),1)
        self.assertEqual(first,second)
        self.assertEqual(len(calls),1)
        self.assertEqual(first[0].district,'Kartal')

    async def test_failed_discovery_never_fabricates_places(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:httpx.Response(503))) as http:
            result,status=await discover(OpenStreetMap(http),'Fatih kafe','Fatih',None)
        self.assertEqual(result,[])
        self.assertEqual(status,'unavailable')


class DynamicDecisionRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def test_query_ids_drive_two_valid_decisions_over_real_mcp(self):
        class Model:
            def __init__(self): self.snapshots=[]
            async def interpret(self,*args): return Intent(action='plan',queries=['many','park'])
            async def select_tool(self,request,intent,state,discovered,allowed):
                self.snapshots.append(state)
                if not state['selected_stops']:
                    return AgentToolDecision(tool_name='search_places',arguments={'query_id':state['query_options'][0]['query_id']},reason='İlk aramayı yap.',done=False)
                return AgentToolDecision(tool_name='find_alternatives',arguments={'query_id':state['alternative_options'][0]['query_id']},reason='Önceki sonuç bir durak verdi; benzersiz alternatif ekle.',done=False)
        model=Model()
        with patch('app.planner.mcp_session',client):
            result,state=await Planner(model).run(PlanRequest(message='Üç durak',preferences={'target_stop_count':3}))
        self.assertEqual(len(result.stops),3)
        self.assertEqual([d.status for d in state.trace.decisions],['accepted','accepted'])
        self.assertTrue(model.snapshots[1]['previous_tool_results'])
        self.assertEqual([c.tool_name for c in state.calls][:2],['search_places','find_alternatives'])

    async def test_invalid_query_id_is_rejected_with_safe_trace(self):
        class Model:
            async def interpret(self,*args): return Intent(action='plan',queries=['many'])
            async def select_tool(self,*args):
                return AgentToolDecision(tool_name='search_places',arguments={'query_id':'q99'},reason='Geçersiz seçim.',done=False)
        with patch('app.planner.mcp_session',client):
            _,state=await Planner(Model()).run(PlanRequest(message='Üç durak',preferences={'target_stop_count':3}))
        self.assertEqual(state.trace.decisions[0].status,'rejected')
        self.assertEqual(state.trace.decisions[0].rejection_code,'search_query_not_allowed')


class ProviderContextRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def test_wrong_province_is_removed_even_inside_old_coordinate_bounds(self):
        from app.travel.heigit import HeiGIT
        def handler(request):
            return httpx.Response(200,json={'features':[
                {'geometry':{'type':'Point','coordinates':[29.93,40.76]},'properties':{'gid':'wrong','name':'Kadıköy','region':'Kocaeli','county':'İzmit'}},
                {'geometry':{'type':'Point','coordinates':[29.06,40.98]},'properties':{'gid':'right','name':'Kadiköy','region':'Istanbul','county':'Kadiköy'}},
            ]})
        async with httpx.AsyncClient(base_url='https://api.heigit.org',transport=httpx.MockTransport(handler)) as http:
            found=await HeiGIT(http,'test-only').search('Kadıköy',limit=5)
        self.assertEqual([c.place_id for c in found],['right'])


class HeiGITPOIFallbackTest(unittest.IsolatedAsyncioTestCase):
    async def test_overpass_failure_uses_category_pois_and_reverse_admin_context(self):
        from app.travel.heigit import HeiGIT
        calls=[]
        def handler(request):
            calls.append(request.url.path)
            if request.url.host == 'overpass-api.de':
                self.assertNotIn('Authorization',request.headers)
                return httpx.Response(503)
            self.assertEqual(request.headers['Authorization'],'test-only')
            if request.url.path == '/openpoiservice/v0/pois':
                self.assertEqual(json.loads(request.content)['filters']['category_ids'],[564])
                return httpx.Response(200,json={'features':[
                    {'geometry':{'coordinates':[28.95,41.02]},'properties':{'osm_id':11,'osm_type':1,'osm_tags':{'name':'Kaynaklı Kafe'},'category_ids':{'564':{'category_name':'cafe'}}}},
                    {'geometry':{'coordinates':[29.94,40.76]},'properties':{'osm_id':12,'osm_type':1,'osm_tags':{'name':'Yanlış Şehir'},'category_ids':{'564':{'category_name':'cafe'}}}},
                ]})
            self.assertEqual(request.url.path,'/pelias/v1/reverse')
            self.assertEqual(request.url.params['layers'],'county')
            props={'region':'İstanbul','county':'Fatih'} if request.url.params['point.lon']=='28.95' else {'region':'Kocaeli','county':'İzmit'}
            return httpx.Response(200,json={'features':[{'properties':props}]})
        async with httpx.AsyncClient(base_url='https://api.heigit.org',transport=httpx.MockTransport(handler)) as http:
            osm=OpenStreetMap(http)
            heigit=HeiGIT(http,'test-only')
            first,status=await discover(osm,'Fatih kafe','Fatih',Coordinate(longitude=28.95,latitude=41.02),heigit)
            second,_=await discover(osm,'Fatih kafeler','Fatih',None,heigit)
        self.assertEqual(status,'available')
        self.assertEqual([c.name for c in first],['Kaynaklı Kafe'])
        self.assertEqual(first,second)
        self.assertEqual(calls.count('/openpoiservice/v0/pois'),1)
        self.assertEqual(first[0].district,'Fatih')
        self.assertEqual(osm._cache[first[0].place_id]['amenity'],'cafe')


class BudgetFocusRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def test_budgeted_search_follows_selected_stop_without_changing_scope(self):
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock
        calls=[]
        @asynccontextmanager
        async def tracked():
            async with client() as session:
                class Proxy:
                    async def list_tools(self): return await session.list_tools()
                    async def call_tool(self,name,args):
                        calls.append((name,args))
                        return await session.call_tool(name,args)
                yield Proxy()
        model=AsyncMock()
        model.interpret.return_value=Intent(action='plan',queries=['many','park'])
        with patch('app.planner.mcp_session',tracked):
            result,_=await Planner(model).run(PlanRequest(message='Üç durak',preferences={'target_stop_count':3,'max_total_minutes':180}))
        searches=[a for n,a in calls if n in {'search_places','find_alternatives'}]
        self.assertNotIn('near',searches[0])
        self.assertEqual(searches[1]['near'],result.stops[0].details.place.coordinate.model_dump(mode='json'))
        self.assertLessEqual(result.estimated_duration_minutes,180)


class POICacheRegressionTest(unittest.TestCase):
    def test_public_cache_expires_and_preserves_provenance(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace

        from app.travel import poi_cache
        with TemporaryDirectory() as folder:
            osm = SimpleNamespace(persistent_poi_cache=True, nominatim_cache_path=Path(folder)/'cache.sqlite', url='https://overpass-api.de/api/interpreter', _cache={})
            item = candidate('Kaynaklı kafe', categories=['cafe'])
            key = ('Kadıköy', ('cafe',), None)
            osm._cache[item.place_id] = {'name': item.name, 'amenity': 'cafe'}
            poi_cache.write(osm,key,[item])
            found,status = poi_cache.read(osm,key)
            self.assertEqual(found,[item])
            self.assertEqual(status,'available')
            self.assertEqual(poi_cache.cache_path(osm,key).stat().st_mode & 0o777,0o600)
            os.utime(poi_cache.cache_path(osm,key),(0,0))
            self.assertIsNone(poi_cache.read(osm,key))
            self.assertFalse(poi_cache.cooling_down(osm))
            poi_cache.mark_unavailable(osm)
            self.assertTrue(poi_cache.cooling_down(osm))


class EmptyDiscoveryFallbackTest(unittest.IsolatedAsyncioTestCase):
    async def test_empty_overpass_pool_tries_existing_provider_poi_strategy(self):
        from unittest.mock import AsyncMock
        item=candidate('Kaynaklı Kafe',categories=['cafe'])
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'elements':[]}))) as http:
            with patch('app.travel.discovery._heigit_discover',new=AsyncMock(return_value=([item],'available'))) as fallback:
                found,status=await discover(OpenStreetMap(http),'Kadıköy kafe','Kadıköy',None,object())
        self.assertEqual(found,[item])
        self.assertEqual(status,'available')
        fallback.assert_awaited_once()


class AmbiguousDistrictRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def test_suffixes_work_and_multiple_districts_require_clarification(self):
        from unittest.mock import AsyncMock

        from app.travel.geography import district_in
        self.assertEqual(district_in('kadikoyde kafeler'),'Kadıköy')
        self.assertEqual(district_in('uskudardan'),'Üsküdar')
        self.assertIsNone(district_in('Kadıköy veya Üsküdar'))
        model=AsyncMock()
        model.interpret.return_value=Intent(action='plan',queries=['park'],preferences={'search_area':'Kadıköy veya Üsküdar'})
        with patch('app.planner.mcp_session',side_effect=AssertionError('Ambiguous request must not start MCP')):
            result,_=await Planner(model).run(PlanRequest(message='Bir gezi'))
        self.assertEqual(result.kind,'clarification')
        self.assertEqual(result.clarification_field,'search_area')
