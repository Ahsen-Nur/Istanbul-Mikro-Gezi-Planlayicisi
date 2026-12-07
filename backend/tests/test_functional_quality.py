"""Focused geographic/category/NL regressions; providers and LLM are controlled."""
import json
import unittest
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import httpx
from app.planner import Planner
from app.planning_contracts import Intent, PlanRequest, TripPreferences
from app.travel.contracts import Coordinate, PlaceCandidate, Preferences, ItineraryStop
from app.travel.geography import area_radius, within_scope
from app.travel.heigit import HeiGIT, BASE_URL
from app.travel.discovery import discover
from app.travel.osm import OpenStreetMap
from app.travel.validation import validate
from test_mcp_tools import client


def place(name='Yer', lon=29.01, lat=41.0, **kwargs):
    return PlaceCandidate(place_id=f'openstreetmap:venue:node/{int(lon*100000)}', name=name,
        coordinate=Coordinate(longitude=lon,latitude=lat),region='İstanbul',district='Üsküdar',
        categories=['historic=monument'],source={'provider':'test','url':'https://example.test',
        'attribution':'test','retrieved_at':datetime.now(UTC)},**kwargs)


class ScopeTest(unittest.TestCase):
    def test_local_area_does_not_inherit_district_radius(self):
        anchor=place('Örnek Semt')
        self.assertEqual(area_radius('Örnek Semt'),750)
        self.assertEqual(area_radius('Üsküdar'),8000)
        self.assertTrue(within_scope(place(lon=29.011),'Örnek Semt',anchor))
        self.assertFalse(within_scope(place(lon=29.03),'Örnek Semt',anchor))
        self.assertTrue(within_scope(place(lon=29.03),'Üsküdar',anchor))

    def test_bounding_box_and_county_are_both_enforced(self):
        anchor=place('Örnek Mahalle',bounding_box=(29.005,40.995,29.015,41.005))
        self.assertTrue(within_scope(place(lon=29.011),'Örnek Mahalle',anchor))
        self.assertFalse(within_scope(place(lon=29.016),'Örnek Mahalle',anchor))
        wrong=place(lon=29.011);wrong.district='Kadıköy'
        self.assertFalse(within_scope(wrong,'Örnek Mahalle',anchor))

    def test_hard_category_is_a_validation_constraint(self):
        stop=ItineraryStop(place_id='fixture',arrival='2026-12-06T10:00:00+03:00',visit_minutes=30,category='gallery')
        result=validate([stop],Preferences(required_categories=['historic']),None)
        self.assertEqual(result.status,'failed')
        self.assertIn('required_category',[f.code for f in result.findings])
        soft=validate([stop],Preferences(preferred_categories=['historic']),None)
        self.assertNotEqual(soft.status,'failed')


class QualityPlannerTest(unittest.IsolatedAsyncioTestCase):
    async def test_strict_history_never_fills_with_gallery_or_modern_worship(self):
        model=AsyncMock();model.interpret.return_value=Intent(action='plan',queries=['strict-history'],
            preferences=TripPreferences(target_stop_count=3))
        with patch('app.planner.mcp_session',client):
            result,state=await Planner(model).run(PlanRequest(message='Tarihi yapılardan oluşan üç duraklı gezi planla.'))
        self.assertEqual(result.preferences.required_categories,['historic'])
        self.assertEqual(result.status,'partial');self.assertEqual(len(result.stops),2)
        self.assertEqual(result.missing_stop_count,1)
        self.assertEqual({s.details.place.place_id for s in result.stops}, {'openstreetmap:venue:node/501','openstreetmap:venue:node/502'})
        self.assertTrue(all('historic' in p.details.place.categories for p in result.stops))
        self.assertNotIn('sanat galerisi',[s.query for s in state.trace.searches])

    async def test_enough_verified_historic_candidates_reach_target(self):
        model=AsyncMock();model.interpret.return_value=Intent(action='plan',queries=['strict-history-full'],
            preferences=TripPreferences(target_stop_count=3,required_categories=['historic']))
        with patch('app.planner.mcp_session',client):
            result,state=await Planner(model).run(PlanRequest(message='Yalnızca tarihi yapılardan oluşan üç duraklı gezi.'))
        self.assertEqual(len(result.stops),3);self.assertEqual(result.missing_stop_count,0)
        self.assertEqual(result.status,'partial')  # Unknown hours remain unknown.
        self.assertEqual({s.details.place.place_id for s in result.stops},
            {'openstreetmap:venue:node/501','openstreetmap:venue:node/502','openstreetmap:venue:node/505'})

    async def test_broad_transit_work_search_asks_for_station_without_tools(self):
        model=AsyncMock();model.interpret.return_value=Intent(action='search',queries=['uzun karmaşık metin'],
            search_context={'category':'kafe','geographic_region':'Anadolu Yakası','transit_line':'Marmaray',
                'activity':'çalışma','usage_duration_minutes':360,'requested_features':['priz']})
        with patch('app.planner.mcp_session',side_effect=AssertionError('must not call tools')):
            result,state=await Planner(model).run(PlanRequest(message='Marmaray üzerinde 5-6 saat çalışmalık kafeler?'))
        self.assertEqual(result.kind,'clarification');self.assertEqual(state.calls,[])
        self.assertIn('istasyon',result.message);self.assertIn('doğrulanmadı',result.message)

    async def test_venue_query_is_short_and_usage_does_not_claim_trip_budget(self):
        model=AsyncMock();model.interpret.return_value=Intent(action='search',queries=['altı saat prizli çalışmalık uzun sorgu'],
            search_context={'category':'kafe','activity':'çalışma','usage_duration_minutes':360})
        with patch('app.planner.mcp_session',client):
            result,state=await Planner(model).run(PlanRequest(message='Kafede altı saat çalışmak istiyorum.'))
        self.assertEqual(result.kind,'locations');self.assertEqual(len(state.calls),1)
        self.assertEqual(state.observations[0]['arguments']['query'],'kafe')
        self.assertTrue(any('gezi bütçesi değildir' in n for n in result.assumptions))

    async def test_broad_region_without_transit_also_requires_narrowing(self):
        model=AsyncMock();model.interpret.return_value=Intent(action='search',search_context={'category':'kafe','geographic_region':'Anadolu Yakası'})
        with patch('app.planner.mcp_session',side_effect=AssertionError('must not expand region')):
            result,state=await Planner(model).run(PlanRequest(message='Anadolu yakasında kafeler?'))
        self.assertEqual(result.kind,'clarification');self.assertEqual(state.calls,[])

    async def test_context_region_and_requested_features_are_retained(self):
        model=AsyncMock();model.interpret.return_value=Intent(action='search',search_context={
            'category':'kafe','geographic_region':'Ümraniye','requested_features':['sessiz çalışma alanı']})
        with patch('app.planner.mcp_session',client):
            result,state=await Planner(model).run(PlanRequest(message='Sessiz çalışma alanı olan kafeler?'))
        self.assertEqual(state.observations[0]['arguments']['search_area'],'Ümraniye')
        self.assertEqual(state.observations[0]['arguments']['query'],'Ümraniye kafe')
        self.assertTrue(any('sessiz çalışma alanı' in n and 'doğrulanmadı' in n for n in result.assumptions))


class ProviderScopeTest(unittest.IsolatedAsyncioTestCase):
    async def test_layer_bbox_and_local_discovery_remain_local(self):
        calls=[]
        def handler(req):
            calls.append(req)
            if req.url.host=='api.heigit.org':
                return httpx.Response(200,json={'features':[{'bbox':[29.005,40.995,29.015,41.005],
                    'geometry':{'type':'Point','coordinates':[29.01,41.0]},
                    'properties':{'gid':'osm:neighbourhood:42','name':'Örnek Mahalle','region':'İstanbul','county':'Üsküdar','layer':'neighbourhood'}}]})
            return httpx.Response(200,json={'elements':[
                {'type':'node','id':1,'lat':41.,'lon':29.011,'tags':{'name':'Kaynak Anıtı','historic':'monument'}},
                {'type':'node','id':2,'lat':41.,'lon':29.02,'tags':{'name':'Dışarıdaki Anıt','historic':'monument'}}]})
        async with httpx.AsyncClient(base_url=BASE_URL,transport=httpx.MockTransport(handler)) as http:
            h=HeiGIT(http,'test-only');anchor=(await h.search('Örnek Mahalle',limit=5))[0]
            self.assertEqual(anchor.geographic_level,'neighbourhood');self.assertIsNotNone(anchor.bounding_box)
            pois,status=await discover(OpenStreetMap(http),'Örnek Mahalle tarihi yapılar','Örnek Mahalle',None,h)
        self.assertEqual(status,'available');self.assertEqual([p.name for p in pois],['Kaynak Anıtı'])
        overpass=next(r for r in calls if r.url.host=='overpass-api.de')
        self.assertIn('around%3A1500',overpass.content.decode())

    async def test_local_fallback_uses_source_historic_group_and_rejects_outside(self):
        def handler(req):
            if req.url.host=='overpass-api.de':
                return httpx.Response(503)
            if req.url.path.endswith('/search'):
                return httpx.Response(200,json={'features':[{'bbox':[29.005,40.995,29.015,41.005],
                    'geometry':{'type':'Point','coordinates':[29.01,41.0]},
                    'properties':{'gid':'osm:neighbourhood:42','name':'Örnek Mahalle','region':'İstanbul','county':'Üsküdar','layer':'neighbourhood'}}]})
            if req.url.path.endswith('/reverse'):
                return httpx.Response(200,json={'features':[{'properties':{'region':'İstanbul','county':'Üsküdar'}}]})
            payload=json.loads(req.content)
            self.assertEqual(payload['filters'],{'category_group_ids':[220]})
            self.assertEqual(payload['geometry']['buffer'],1500)
            self.assertEqual(payload['sortby'],'distance')
            return httpx.Response(200,json={'features':[{
                'geometry':{'coordinates':[lon,41.0]},'properties':{'osm_id':i,'osm_type':1,
                'osm_tags':{'name':name},'category_ids':{str(category):{'category_name':kind,'category_group':group}}}}
                for i,lon,name,category,kind,group in [(1,29.011,'Kaynak Yapı',230,'building','historic'),
                    (2,29.02,'Dış Yapı',230,'building','historic'),(3,29.011,'Modern İbadet Yeri',135,'place_of_worship','arts_and_culture')]]})
        async with httpx.AsyncClient(base_url=BASE_URL,transport=httpx.MockTransport(handler)) as http:
            pois,status=await discover(OpenStreetMap(http),'Örnek Mahalle tarihi yapılar','Örnek Mahalle',None,HeiGIT(http,'test-only'))
        self.assertEqual(status,'available');self.assertEqual([p.name for p in pois],['Kaynak Yapı'])
        self.assertIn('historic=building',pois[0].categories)


class LegacyDiscoveryOrderTest(unittest.IsolatedAsyncioTestCase):
    async def test_district_coast_keeps_provider_category_order(self):
        def handler(req):
            if req.url.host=='overpass-api.de':
                return httpx.Response(503)
            if req.url.path.endswith('/reverse'):
                return httpx.Response(200,json={'features':[{'properties':{'region':'İstanbul','county':'Üsküdar'}}]})
            payload=json.loads(req.content)
            self.assertNotIn('sortby',payload)
            self.assertEqual(payload['geometry']['buffer'],2000)
            return httpx.Response(200,json={'features':[{'geometry':{'coordinates':[29.01,41.0]},
                'properties':{'osm_id':123,'osm_type':1,'osm_tags':{'name':'Kaynak Plajı'},
                'category_ids':{'332':{'category_name':'beach','category_group':'natural'}}}}]})
        async with httpx.AsyncClient(base_url=BASE_URL,transport=httpx.MockTransport(handler)) as http:
            pois,status=await discover(OpenStreetMap(http),'Üsküdar sahil','Üsküdar',Coordinate(longitude=29.01,latitude=41.),HeiGIT(http,'test-only'))
        self.assertEqual(status,'available');self.assertEqual([p.name for p in pois],['Kaynak Plajı'])
