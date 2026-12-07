"""Bounded category POI discovery inside Istanbul's OSM administrative areas."""
import asyncio
import json
from datetime import UTC, datetime

import httpx
from pydantic import ValidationError

from . import poi_cache
from .contracts import Coordinate, PlaceCandidate, Source
from .geography import (
    area_radius,
    area_scale,
    district_in,
    in_istanbul,
    normalize,
    within_scope,
)
from .heigit import ProviderError

CATEGORY_TAGS = {
    'cafe': [('amenity', 'cafe')],
    'library': [('amenity', 'library')],
    'park': [('leisure', 'park'), ('leisure', 'garden')],
    'museum': [('tourism', 'museum')],
    'historic': [
        ('historic', 'building'), ('historic', 'tomb'), ('historic', 'city_gate'),
        ('historic', 'citywalls'), ('historic', 'monastery'), ('historic', 'monument'),
        ('historic', 'memorial'), ('historic', 'castle'), ('historic', 'ruins'),
        ('historic', 'archaeological_site'), ('historic', 'palace'), ('historic', 'manor'),
        ('historic', 'fort'), ('historic', 'aqueduct'), ('historic', 'heritage'),
    ],
    'gallery': [('tourism', 'gallery'), ('amenity', 'arts_centre')],
    'coast': [('natural', 'beach'), ('leisure', 'park')],
    'worship': [('amenity', 'place_of_worship')],
    'viewpoint': [('tourism', 'viewpoint')],
}
ALIASES = {
    'cafe': ('kafe', 'cafe', 'kahve'),
    'library': ('kutuphane', 'library', 'kitaplik'),
    'park': ('park', 'bahce'),
    'museum': ('muze', 'museum'),
    'historic': ('tarih', 'historic', 'anit', 'saray', 'kasir', 'kosk', 'turbe'),
    'gallery': ('galeri', 'gallery', 'sanat', 'kulturmerkez'),
    'coast': ('sahil', 'kiyi', 'beach', 'coast'),
    'worship': ('cami', 'ibadet'),
    'viewpoint': ('manzara', 'viewpoint'),
}


def categories_for(query: str) -> list[str]:
    term = normalize(query)
    # District names (e.g. Bahçelievler) are geography, not category tokens.
    from .geography import districts_in
    for district in districts_in(query):
        term = term.replace(normalize(district), "")
    kinds = [kind for kind, words in ALIASES.items() if any(word in term for word in words)]
    if 'kultur' in term and 'kulturmerkez' not in term:
        for cultural_kind in ('museum', 'historic', 'gallery', 'worship'):
            if cultural_kind not in kinds:
                kinds.append(cultural_kind)
    if 'coast' in kinds and 'park' in kinds:
        kinds.remove('park')
    return kinds


async def resolve_local_area(osm, heigit, area):
    if not hasattr(osm, '_area_anchors'):
        osm._area_anchors = {}
    key = normalize(area)
    if key not in osm._area_anchors:
        try:
            anchors = await heigit.search(area, limit=5)
            exact = [a for a in anchors if normalize(a.name) == key and in_istanbul(a)]
            osm._area_anchors[key] = exact[0] if len(exact) == 1 else None
        except ProviderError:
            osm._area_anchors[key] = None
    return osm._area_anchors[key]


async def discover(osm, query: str, area: str | None, near: Coordinate | None, heigit=None):
    district = district_in(area or query)
    kinds = categories_for(query)
    if not kinds:
        return None  # A named venue is still resolved with Pelias.
    local_anchor = None
    radius = 2000
    if area and area_scale(area) == 'local' and heigit:
        local_anchor = await resolve_local_area(osm, heigit, area)
        if local_anchor is None or not local_anchor.district:
            return [], 'unavailable'
        district = district_in(local_anchor.district)
        near = local_anchor.coordinate
        radius = area_radius(area, local_anchor)
    if not district and 'istanbul' not in normalize(area or query):
        return None
    key = (district, tuple(sorted(kinds)), normalize(area) if local_anchor else None)
    if not hasattr(osm, '_poi_cache'):
        osm._poi_cache = {}
    if key not in osm._poi_cache and (getattr(osm, '_poi_unavailable', False) or (not local_anchor and await asyncio.to_thread(poi_cache.cooling_down, osm))):
        return await _heigit_discover(osm, heigit, district, kinds, near, radius, area if local_anchor else None, local_anchor) if heigit else ([], 'unavailable')
    if key not in osm._poi_cache:
        scope = '' if local_anchor else 'area["ISO3166-2"="TR-34"]->.scope;'
        if district and not local_anchor:
            scope += f'rel(area.scope)["boundary"="administrative"]["admin_level"="6"]["name"={json.dumps(district, ensure_ascii=False)}];map_to_area->.scope;'
        selectors = []
        for kind in kinds:
            for tag, value in CATEGORY_TAGS[kind]:
                extra = '["name"~"[Ss]ahil|[Kk]ıyı|[Kk]iyi"]' if kind == 'coast' and tag == 'leisure' else ''
                proximity = f'(around:{radius},{near.latitude},{near.longitude})' if local_anchor else ''
                selectors.append(f'nwr{"" if local_anchor else "(area.scope)"}{proximity}["{tag}"="{value}"]["name"]{extra};')
        statement = '[out:json][timeout:8];' + scope + '(' + ''.join(selectors) + ');out center tags 100;'
        try:
            async with asyncio.timeout(12):
                response = await osm.client.post(osm.url, data={'data': statement},
                    headers={'User-Agent': 'IstanbulMikroGeziPlanlayicisi/0.1', 'Accept': 'application/json'},
                    timeout=httpx.Timeout(10, connect=3))
                response.raise_for_status()
                if len(response.content) > 2_000_000:
                    raise ValueError('response_size')
                payload = response.json()
                if not isinstance(payload, dict) or payload.get('remark'):
                    raise ValueError('incomplete_response')
                elements = payload.get('elements', [])
                if not isinstance(elements, list):
                    raise ValueError('elements_type')
            from .osm import (
                categories_from_tags,
                is_visit_worthy,
                matches_category_preference,
            )
            candidates = []
            for element in elements:
                if not isinstance(element, dict):
                    continue
                tags = element.get('tags', {})
                center = element.get('center', element)
                if not isinstance(tags, dict) or not isinstance(tags.get('name'), str) or not isinstance(center, dict) or 'lat' not in center or 'lon' not in center:
                    continue
                tags = {k: v for k, v in tags.items() if isinstance(k, str) and isinstance(v, str)}
                if tags.get('addr:province') and normalize(tags['addr:province']) != 'istanbul':
                    continue
                if district and tags.get('addr:district') and normalize(tags['addr:district']) != normalize(district):
                    continue
                kind, identity = element.get('type'), element.get('id')
                if kind not in {'node', 'way', 'relation'} or type(identity) is not int:
                    continue
                coord = Coordinate(longitude=center['lon'], latitude=center['lat'])
                place_id = f'openstreetmap:venue:{kind}/{identity}'
                candidate = PlaceCandidate(place_id=place_id, name=tags['name'],
                    address_label=', '.join(v for v in [tags.get('addr:street'), district, 'İstanbul', 'Türkiye'] if v),
                    coordinate=coord, categories=categories_from_tags(tags), region='İstanbul', district=district,
                    source=Source(provider='openstreetmap-overpass', url=f'https://www.openstreetmap.org/{kind}/{identity}',
                                  attribution='© OpenStreetMap contributors', retrieved_at=datetime.now(UTC), dataset='openstreetmap'))
                if 'coast' in kinds and tags.get('leisure') == 'park' and any(w in normalize(candidate.name) for w in ('sahil', 'kiyi')):
                    candidate.categories.append('coast')
                if (local_anchor and not within_scope(candidate, area, local_anchor)) or not is_visit_worthy(candidate) or not matches_category_preference(kinds, candidate.categories):
                    continue
                if any(c.place_id == place_id or (normalize(c.name) == normalize(candidate.name) and abs(c.coordinate.latitude-coord.latitude)+abs(c.coordinate.longitude-coord.longitude)<0.0003) for c in candidates):
                    continue
                if hasattr(osm, 'store_full_tags'):
                    osm.store_full_tags(place_id, tags)
                else:
                    osm._cache[place_id] = tags
                candidates.append(candidate)
            osm._poi_cache[key] = candidates
        except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, ValidationError):
            osm._poi_cache[key] = None
            osm._poi_unavailable = True
            await asyncio.to_thread(poi_cache.mark_unavailable, osm)
    result = osm._poi_cache[key]
    if result is None or (not result and heigit is not None):
        return await _heigit_discover(osm, heigit, district, kinds, near, radius, area if local_anchor else None, local_anchor) if heigit else ([], 'unavailable')
    if near:
        result = sorted(result, key=lambda c: (c.coordinate.latitude-near.latitude)**2+(c.coordinate.longitude-near.longitude)**2)
    return result, 'available'


POI_CATEGORY_IDS = {
    'cafe': [564], 'library': [133], 'park': [280, 272], 'museum': [134],
    'historic': [222, 223, 224, 226, 227, 230, 232, 236, 237, 239, 240, 243, 246],
    'gallery': [131, 132], 'coast': [332, 280], 'worship': [135], 'viewpoint': [627],
}


def _poi_tags(properties):
    """Map the provider's category evidence, not the requested category, to OSM tags."""
    tags = {
        k: str(v).strip()
        for k, v in properties.get('osm_tags', {}).items()
        if isinstance(k, str) and isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip()
    }
    mapping = {
        'cafe': ('amenity', 'cafe'), 'library': ('amenity', 'library'),
        'park': ('leisure', 'park'), 'garden': ('leisure', 'garden'),
        'museum': ('tourism', 'museum'), 'gallery': ('tourism', 'gallery'),
        'arts_centre': ('amenity', 'arts_centre'), 'place_of_worship': ('amenity', 'place_of_worship'),
        'beach': ('natural', 'beach'), 'viewpoint': ('tourism', 'viewpoint'),
    }
    historical = {
        'tomb', 'archaeological_site', 'castle', 'city_gate', 'citywalls',
        'memorial', 'monastery', 'monument', 'ruins', 'manor', 'fort',
        'aqueduct', 'palace', 'heritage',
    }
    for category in properties.get('category_ids', {}).values():
        name = category.get('category_name')
        if name in mapping:
            key, value = mapping[name]
            tags.setdefault(key, value)
        elif name in historical or (name == 'building' and category.get('category_group') == 'historic'):
            tags.setdefault('historic', name)
    return tags


async def _heigit_discover(osm, heigit, district, kinds, near, radius=2000, area=None, local_anchor=None):
    """Same HeiGIT account; bounded POI search plus independent reverse admin check."""
    from .geography import in_istanbul
    from .osm import categories_from_tags, is_visit_worthy, matches_category_preference
    if not hasattr(osm, '_heigit_poi_cache'):
        osm._heigit_poi_cache = {}
        osm._admin_cache = {}
    key = (district, tuple(sorted(kinds)), normalize(area) if local_anchor else None)
    if key in osm._heigit_poi_cache:
        return osm._heigit_poi_cache[key]
    disk_key = (district, tuple(sorted(kinds)), (near.longitude, near.latitude) if near else None, normalize(area), radius) if local_anchor else (district, tuple(sorted(kinds)), (near.longitude, near.latitude) if near else None)
    cached = await asyncio.to_thread(poi_cache.read, osm, disk_key)
    if cached is not None:
        osm._heigit_poi_cache[key] = cached
        return cached
    candidates = []
    complete = True
    if not district:
        return [], 'unavailable'
    try:
        async with asyncio.timeout(18):
            if near is None:
                anchors = await heigit.search(district, limit=5)
                anchors = [a for a in anchors if in_istanbul(a) and normalize(a.name) == normalize(district)
                           and a.district and normalize(a.district) == normalize(district)]
                administrative = [a for a in anchors if ':county:' in a.place_id]
                anchors = administrative or anchors
                if len(anchors) != 1:
                    return [], 'unavailable'
                near = anchors[0].coordinate
            ids = sorted({value for kind in kinds for value in POI_CATEGORY_IDS[kind]})
            filters = {'category_ids': ids}
            if 'historic' in kinds:
                # The deployed schema may reject individual historic IDs even when
                # request=list advertises them. Use its supported source group;
                # actual returned category evidence is still checked below.
                groups = {'historic': 220, 'museum': 130, 'gallery': 130, 'worship': 130, 'library': 130,
                          'park': 260, 'cafe': 560, 'coast': 330, 'viewpoint': 620}
                filters = {'category_group_ids': sorted({groups[k] for k in kinds})}
            request = {
                'request': 'pois', 'geometry': {'geojson': {'type': 'Point', 'coordinates': [near.longitude, near.latitude]}, 'buffer': radius},
                'filters': filters, 'limit': 10,
            }
            if local_anchor or 'historic' in kinds:
                request['sortby'] = 'distance'
            response = await heigit._request('POST', '/openpoiservice/v0/pois', json=request)
            payload = response.json()
            for feature in payload.get('features', [])[:10]:
                props = feature.get('properties', {})
                tags = _poi_tags(props)
                if not tags.get('name'):
                    continue
                if 'coast' in kinds and len(kinds) == 1 and tags.get('natural') != 'beach' and not any(w in normalize(tags['name']) for w in ('sahil', 'kiyi')):
                    continue
                coordinate = Coordinate(longitude=feature['geometry']['coordinates'][0], latitude=feature['geometry']['coordinates'][1])
                point_key = (coordinate.longitude, coordinate.latitude)
                if point_key not in osm._admin_cache:
                    reverse = await heigit._request('GET', '/pelias/v1/reverse', params={
                        'point.lon': coordinate.longitude, 'point.lat': coordinate.latitude, 'layers': 'county', 'size': 1,
                    })
                    features = reverse.json().get('features', [])
                    osm._admin_cache[point_key] = features[0].get('properties', {}) if len(features) == 1 else {}
                admin = osm._admin_cache[point_key]
                region = admin.get('region') or admin.get('region_a')
                county = admin.get('county') or admin.get('name')
                kind = {1: 'node', 2: 'way', 3: 'relation'}.get(props.get('osm_type'))
                identity = props.get('osm_id')
                if kind is None or type(identity) is not int:
                    continue
                place_id = f'openstreetmap:venue:{kind}/{identity}'
                candidate = PlaceCandidate(place_id=place_id, name=tags['name'], coordinate=coordinate,
                    address_label=f"{district}, İstanbul, Türkiye", categories=categories_from_tags(tags),
                    region=region, district=county,
                    source=Source(provider='heigit-poi', url=f'https://www.openstreetmap.org/{kind}/{identity}',
                                  dataset='openstreetmap', attribution='© openpoiservice by HeiGIT | © OpenStreetMap contributors', retrieved_at=datetime.now(UTC)))
                if 'coast' in kinds and tags.get('leisure') == 'park' and any(w in normalize(candidate.name) for w in ('sahil', 'kiyi')):
                    candidate.categories.append('coast')
                if (local_anchor and not within_scope(candidate, area, local_anchor)) or not in_istanbul(candidate) or normalize(county or '') != normalize(district) or not is_visit_worthy(candidate) or not matches_category_preference(kinds, candidate.categories):
                    continue
                if any(c.place_id == place_id or (normalize(c.name) == normalize(candidate.name) and abs(c.coordinate.latitude-coordinate.latitude)+abs(c.coordinate.longitude-coordinate.longitude)<0.0003) for c in candidates):
                    continue
                if hasattr(osm, 'seed_partial_tags'):
                    osm.seed_partial_tags(place_id, tags)
                else:
                    osm._cache[place_id] = tags
                candidates.append(candidate)
    except (ProviderError, httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, ValidationError):
        complete = False
        if not candidates:
            return [], 'unavailable'
    candidates.sort(key=lambda c: (c.coordinate.longitude-near.longitude)**2+(c.coordinate.latitude-near.latitude)**2)
    result = candidates, 'available'
    osm._heigit_poi_cache[key] = result
    if complete:
        await asyncio.to_thread(poi_cache.write, osm, disk_key, candidates)
    return result
