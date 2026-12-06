"""Short-lived cache of public, administratively verified POIs (never credentials)."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from .contracts import PlaceCandidate
from .geography import in_istanbul, normalize

TTL_SECONDS = 900


def cache_path(osm, key) -> Path:
    digest = hashlib.sha256(json.dumps(key, ensure_ascii=True).encode()).hexdigest()
    return osm.nominatim_cache_path.parent / 'poi-cache' / (digest + '.json')


def read(osm, key):
    if not osm.persistent_poi_cache:
        return None
    path = cache_path(osm, key)
    try:
        if time.time() - path.stat().st_mtime > TTL_SECONDS or path.stat().st_size > 2_000_000:
            return None
        payload = json.loads(path.read_text())
        candidates = [PlaceCandidate.model_validate(c) for c in payload['candidates']]
        if not all(in_istanbul(c) and normalize(c.district or '') == normalize(key[0]) for c in candidates):
            return None
        tags = payload['tags']
        if not isinstance(tags, dict):
            return None
        osm._cache.update(tags)
        return candidates, 'available'
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write(osm, key, candidates):
    if not osm.persistent_poi_cache or not candidates:
        return
    path = cache_path(osm, key)
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        payload = {'candidates': [c.model_dump(mode='json') for c in candidates],
                   'tags': {c.place_id: osm._cache.get(c.place_id, {}) for c in candidates}}
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False, encoding='utf-8') as handle:
            temporary = handle.name
            json.dump(payload, handle, ensure_ascii=False)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError:
        pass  # An unwritable cache must never prevent live discovery.
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def _cooldown_path(osm):
    endpoint = hashlib.sha256(osm.url.encode()).hexdigest()[:16]
    return osm.nominatim_cache_path.parent / 'poi-cache' / f'overpass-{endpoint}.cooldown'


def cooling_down(osm):
    if not osm.persistent_poi_cache:
        return False
    try:
        return time.time() - _cooldown_path(osm).stat().st_mtime < 60
    except OSError:
        return False


def mark_unavailable(osm):
    if not osm.persistent_poi_cache:
        return
    try:
        path = _cooldown_path(osm)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_text('unavailable')
        path.chmod(0o600)
    except OSError:
        pass
