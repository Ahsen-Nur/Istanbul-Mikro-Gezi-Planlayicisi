import asyncio
import json
import logging
import os
import re
import sqlite3
import time as time_module
import unicodedata
from datetime import UTC, datetime, time
from pathlib import Path
from time import monotonic
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from .contracts import OpeningWindow, PlaceCandidate

logger = logging.getLogger(__name__)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
NOMINATIM_LOOKUP_URL = "https://nominatim.openstreetmap.org/lookup"
NOMINATIM_USER_AGENT = (
    "IstanbulMikroGeziPlanlayicisi/0.1 "
    "(https://github.com/Ahsen-Nur/Istanbul-Mikro-Gezi-Planlayicisi)"
)
NOMINATIM_MIN_INTERVAL = 1.1
NOMINATIM_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60
OSM_OBJECT_ID = re.compile(r"openstreetmap:[^:]+:(node|way|relation)/(\d+)")
DAY_NUMBERS = {"Mo": 0, "Tu": 1, "We": 2, "Th": 3, "Fr": 4, "Sa": 5, "Su": 6}
DAY_TOKEN = r"(?:Mo|Tu|We|Th|Fr|Sa|Su)"
TIME_TOKEN = r"(?:[01]\d|2[0-3]):[0-5]\d"
TIME_RANGE = re.compile(rf"({TIME_TOKEN})-({TIME_TOKEN}|24:00)\Z")
VISIT_TAG_VALUES = {
    ("tourism", "attraction"), ("tourism", "museum"), ("tourism", "gallery"),
    ("tourism", "viewpoint"), ("tourism", "artwork"), ("tourism", "zoo"),
    ("tourism", "aquarium"), ("tourism", "theme_park"),
    ("leisure", "park"), ("leisure", "garden"), ("leisure", "nature_reserve"),
    ("amenity", "arts_centre"), ("amenity", "theatre"), ("amenity", "place_of_worship"),
    ("amenity", "library"), ("amenity", "cafe"),
    ("natural", "beach"), ("natural", "cave_entrance"), ("natural", "peak"),
    ("natural", "waterfall"),
}
VISIT_CATEGORY_TOKENS = {
    "attraction", "museum", "gallery", "viewpoint", "artwork", "zoo", "aquarium",
    "themepark", "park", "garden", "naturereserve", "artscentre", "artscen", "theatre",
    "placeofworship", "library", "beach", "caveentrance", "peak", "waterfall",
    "cafe", "coast", "historic", "monument", "memorial", "archaeologicalsite", "castle", "ruins",
    "fort", "monastery", "manor", "palace", "aqueduct", "heritage",
    "church", "mosque", "synagogue", "temple",
}
CATEGORY_KEYS = ("tourism", "historic", "leisure", "amenity", "natural", "building", "highway")
CATEGORY_SYNONYMS = {
    "historic": {
        "monument", "memorial", "castle", "ruins", "archaeologicalsite",
        "citygate", "citywalls", "tomb", "monastery", "manor", "palace",
        "fort", "aqueduct", "heritage",
    },
    "tarihiyapi": {"historic", "monument", "memorial", "castle", "ruins", "tomb", "manor", "palace"},
    "coast": {"beach", "promenade"},
    "worship": {"placeofworship", "mosque", "church", "temple"},
    "kafe": {"cafe"}, "kafeler": {"cafe"}, "kahve": {"cafe"},
    "kutuphane": {"library"}, "kutuphaneler": {"library"}, "kitaplik": {"library"},
    "sahil": {"coast", "beach", "promenade"},
    "kultur": {"museum", "historic", "gallery", "monument", "artscentre", "placeofworship"},
    "kulturmerkezi": {"gallery", "artscentre"},
    "muze": {"museum"},
    "muzeler": {"museum"},
    "tarih": {"historic", "monument", "memorial", "castle", "ruins", "tomb", "manor", "palace"},
    "tarihi": {"historic", "monument", "memorial", "castle", "ruins", "tomb", "manor", "palace"},
    "tarihiyapilar": {"historic", "monument", "memorial", "castle", "ruins", "tomb", "manor", "palace"},
    "saray": {"historic", "castle", "manor", "palace", "museum"},
    "kasir": {"historic", "manor", "palace"},
    "kosk": {"historic", "manor", "palace"},
    "turbe": {"historic", "tomb"},
    "sanat": {"gallery", "artwork", "artscentre"},
    "sanatgalerisi": {"gallery", "artscentre"},
    "galeri": {"gallery", "artscentre"},
    "gallery": {"artscentre"},
    "artscentre": {"gallery"},
    "bahce": {"garden", "park"},
    "cami": {"mosque", "placeofworship"},
    "ibadethane": {"mosque", "placeofworship", "church", "synagogue", "temple"},
    "anit": {"monument", "memorial"},
}


class OverpassElement(BaseModel):
    type: Literal["node", "way", "relation"]
    id: int
    tags: dict[str, str] = Field(default_factory=dict)


class OverpassResponse(BaseModel):
    elements: list[OverpassElement]


class NominatimElement(BaseModel):
    osm_type: Literal["node", "way", "relation"]
    osm_id: int
    category: str | None = None
    type: str | None = None
    extratags: dict[str, str] | None = None


NominatimResponse = TypeAdapter(list[NominatimElement])


def _nominatim_cache_path() -> Path:
    cache_root = (
        Path(os.environ["LOCALAPPDATA"]) if os.environ.get("LOCALAPPDATA")
        else Path(os.environ["XDG_CACHE_HOME"]) if os.environ.get("XDG_CACHE_HOME")
        else Path.home() / ".cache"
    )
    return cache_root / "istanbul-mikro-gezi" / "osm-nominatim.sqlite3"


def _open_nominatim_cache(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    connection = sqlite3.connect(path, timeout=10)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS osm_nominatim_cache ("
        "osm_type TEXT NOT NULL, osm_id TEXT NOT NULL, tags TEXT NOT NULL, fetched_at REAL NOT NULL, "
        "PRIMARY KEY (osm_type, osm_id))"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS osm_nominatim_rate ("
        "id INTEGER PRIMARY KEY CHECK (id = 1), next_allowed REAL NOT NULL, "
        "lock_token TEXT, lease_until REAL)"
    )
    connection.execute(
        "INSERT OR IGNORE INTO osm_nominatim_rate (id, next_allowed) VALUES (1, 0)"
    )
    connection.commit()
    if os.name != "nt":
        path.chmod(0o600)
    return connection


def _read_nominatim_cache(
    path: Path, references: dict[str, tuple[str, str]],
) -> dict[tuple[str, str], dict[str, str]]:
    now = datetime.now(UTC).timestamp()
    cached: dict[tuple[str, str], dict[str, str]] = {}
    connection = _open_nominatim_cache(path)
    try:
        connection.execute(
            "DELETE FROM osm_nominatim_cache WHERE fetched_at < ?",
            (now - NOMINATIM_CACHE_TTL_SECONDS,),
        )
        for reference in set(references.values()):
            row = connection.execute(
                "SELECT tags, fetched_at FROM osm_nominatim_cache "
                "WHERE osm_type = ? AND osm_id = ?",
                reference,
            ).fetchone()
            if row and now - row[1] <= NOMINATIM_CACHE_TTL_SECONDS:
                try:
                    tags = json.loads(row[0])
                except (TypeError, json.JSONDecodeError):
                    continue
                if isinstance(tags, dict) and all(
                    isinstance(key, str) and isinstance(value, str)
                    for key, value in tags.items()
                ):
                    cached[reference] = tags
        connection.commit()
    finally:
        connection.close()
    return cached


def _write_nominatim_cache(
    path: Path, tags_by_reference: dict[tuple[str, str], dict[str, str]],
) -> None:
    now = datetime.now(UTC).timestamp()
    connection = _open_nominatim_cache(path)
    try:
        connection.executemany(
            "INSERT OR REPLACE INTO osm_nominatim_cache (osm_type, osm_id, tags, fetched_at) "
            "VALUES (?, ?, ?, ?)",
            [
                (kind, object_id, json.dumps(tags), now)
                for (kind, object_id), tags in tags_by_reference.items()
            ],
        )
        connection.commit()
    finally:
        connection.close()


def _reserve_nominatim_slot(path: Path) -> tuple[str, float]:
    token = uuid4().hex
    deadline = monotonic() + 15
    while True:
        now = datetime.now(UTC).timestamp()
        connection = _open_nominatim_cache(path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            next_allowed, lock_token, lease_until = connection.execute(
                "SELECT next_allowed, lock_token, lease_until FROM osm_nominatim_rate WHERE id = 1"
            ).fetchone()
            if lock_token is None or lease_until is None or lease_until <= now:
                request_at = max(now, next_allowed)
                connection.execute(
                    "UPDATE osm_nominatim_rate SET next_allowed = ?, lock_token = ?, lease_until = ? "
                    "WHERE id = 1",
                    (request_at, token, request_at + 12),
                )
                connection.commit()
                return token, max(0, request_at - now)
            connection.rollback()
        finally:
            connection.close()
        if monotonic() >= deadline:
            raise TimeoutError("Nominatim rate limiter did not acquire a slot.")
        time_module.sleep(0.1)


def _release_nominatim_slot(path: Path, token: str) -> None:
    now = datetime.now(UTC).timestamp()
    connection = _open_nominatim_cache(path)
    try:
        connection.execute(
            "UPDATE osm_nominatim_rate SET next_allowed = ?, lock_token = NULL, lease_until = NULL "
            "WHERE id = 1 AND lock_token = ?",
            (now + NOMINATIM_MIN_INTERVAL, token),
        )
        connection.commit()
    finally:
        connection.close()


def object_reference(place_id: str) -> tuple[str, str] | None:
    match = OSM_OBJECT_ID.fullmatch(place_id)
    return (match.group(1), match.group(2)) if match else None


def object_url(place_id: str) -> str | None:
    reference = object_reference(place_id)
    return f"https://www.openstreetmap.org/{reference[0]}/{reference[1]}" if reference else None


def categories_from_tags(tags: dict[str, str]) -> list[str]:
    categories = []
    for key in CATEGORY_KEYS:
        value = tags.get(key)
        if not value or value.casefold() in {"no", "none", "yes"}:
            continue
        categories.append(f"{key}={value}")
        if (key, value.casefold()) in VISIT_TAG_VALUES:
            categories.append(value)
        if key == "historic":
            categories.append("historic")
            categories.append(value)
    if tags.get("access") in {"private", "no"}:
        categories.append("access=" + tags["access"])
    return list(dict.fromkeys(categories))


def is_visit_worthy(candidate: PlaceCandidate) -> bool:
    from .geography import normalize
    name = normalize(candidate.name)
    if any(word in name for word in ('dugunsalonu', 'benzin', 'akaryakit', 'otobusduragi', 'kaymakamlig')):
        return False
    if any(c in candidate.categories for c in ('amenity=fuel', 'highway=bus_stop', 'amenity=university', 'access=private', 'access=no')):
        return False
    for category in candidate.categories:
        normalized = re.sub(r"[\W_]+", "", category.casefold())
        if normalized in VISIT_CATEGORY_TOKENS:
            return True
        if "=" in category:
            key, value = category.casefold().split("=", 1)
            if (key, value) in VISIT_TAG_VALUES or key == "historic":
                return True
    return False


def _category_terms(value: str) -> set[str]:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    normalized = re.sub(r"[\W_]+", "", "".join(
        character for character in decomposed if not unicodedata.combining(character)
    ))
    terms = {normalized, *CATEGORY_SYNONYMS.get(normalized, set())}
    if "=" in value:
        key, category = value.split("=", 1)
        terms.update(_category_terms(key))
        terms.update(_category_terms(category))
    return terms


def matches_category_preference(preferred: list[str], categories: list[str]) -> bool:
    if not preferred:
        return True
    preferred_terms = set().union(*(_category_terms(item) for item in preferred))
    candidate_terms = set().union(*(_category_terms(item) for item in categories))
    return bool(preferred_terms & candidate_terms)


def primary_category(tags: dict[str, str]) -> str | None:
    for key in ("tourism", "historic", "leisure", "amenity", "natural", "building"):
        value = tags.get(key)
        if not value or value.casefold() in {"no", "none", "yes"}:
            continue
        if key == "tourism" and ("tourism", value.casefold()) in VISIT_TAG_VALUES:
            return value.replace("_", " ")
        if key == "historic":
            return "historic"
        if (key, value.casefold()) in VISIT_TAG_VALUES:
            return value.replace("_", " ")
    return None


def _weekdays(value: str) -> list[int] | None:
    selected: set[int] = set()
    for item in value.split(","):
        parts = item.split("-")
        if len(parts) == 1 and parts[0] in DAY_NUMBERS:
            selected.add(DAY_NUMBERS[parts[0]])
            continue
        if len(parts) != 2 or any(part not in DAY_NUMBERS for part in parts):
            return None
        current = DAY_NUMBERS[parts[0]]
        end = DAY_NUMBERS[parts[1]]
        for _ in range(7):
            selected.add(current)
            if current == end:
                break
            current = (current + 1) % 7
        else:
            return None
    return sorted(selected)


def parse_opening_hours(value: str | None) -> list[OpeningWindow] | None:
    if not value:
        return None
    expression = value.strip()
    if expression == "24/7":
        return [
            OpeningWindow(weekday=day, opens=time(0), closes=time(0), full_day=True)
            for day in range(7)
        ]

    windows: list[OpeningWindow] = []
    for clause in expression.split(";"):
        clause = clause.strip()
        if not clause or any(token in clause for token in ("PH", "SH", "sunrise", "sunset", "off", "closed")):
            return None
        first, separator, remainder = clause.partition(" ")
        if separator and re.fullmatch(rf"{DAY_TOKEN}(?:[-,]{DAY_TOKEN})*", first):
            weekdays = _weekdays(first)
            time_expression = remainder.strip()
        else:
            weekdays = list(range(7))
            time_expression = clause
        if not weekdays or not time_expression:
            return None

        ranges = time_expression.split(",")
        parsed_ranges: list[tuple[time, time, bool]] = []
        for time_range in ranges:
            match = TIME_RANGE.fullmatch(time_range.strip())
            if not match:
                return None
            opens = time.fromisoformat(match.group(1))
            closes = time(0) if match.group(2) == "24:00" else time.fromisoformat(match.group(2))
            full_day = match.group(1) == "00:00" and match.group(2) == "24:00"
            if opens == closes and not full_day:
                return None
            parsed_ranges.append((opens, closes, full_day))

        windows.extend(
            OpeningWindow(weekday=day, opens=opens, closes=closes, full_day=full_day)
            for day in weekdays
            for opens, closes, full_day in parsed_ranges
        )
    return windows or None


def _fee_from_tags(tags: dict[str, str]) -> tuple[str, str] | None:
    fee = tags.get("fee", "").casefold()
    if fee == "no":
        return "0", "TRY"
    charge = tags.get("charge", "")
    match = re.fullmatch(r"\s*(\d+(?:[.,]\d{1,2})?)\s*(TRY|TL|EUR|USD|GBP|€|\$|£)\s*", charge, re.IGNORECASE)
    if match:
        currency = {"TL": "TRY", "€": "EUR", "$": "USD", "£": "GBP"}.get(
            match.group(2).upper(), match.group(2).upper()
        )
        return match.group(1).replace(",", "."), currency
    return None


class OpenStreetMap:
    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str = OVERPASS_URL,
        nominatim_url: str = NOMINATIM_LOOKUP_URL,
        nominatim_cache_path: Path | None = None,
        persistent_poi_cache: bool = False,
    ) -> None:
        self.persistent_poi_cache = persistent_poi_cache
        self.client = client
        self.url = url
        self.nominatim_url = nominatim_url
        self.nominatim_cache_path = nominatim_cache_path or _nominatim_cache_path()
        self._cache: dict[str, dict[str, str]] = {}
        self._overpass_unavailable = False
        self._nominatim_unavailable = False
        self._metadata_available = False
        self._nominatim_lock = asyncio.Lock()

    async def _lookup_missing_tags(
        self, missing: dict[str, tuple[str, str]],
    ) -> None:
        if not missing or self._nominatim_unavailable:
            return
        try:
            cached = await asyncio.to_thread(
                _read_nominatim_cache, self.nominatim_cache_path, missing,
            )
        except (OSError, sqlite3.Error):
            self._nominatim_unavailable = True
            logger.warning("OpenStreetMap lookup cache is unavailable")
            return
        for place_id, reference in missing.items():
            if reference in cached:
                self._cache[place_id] = cached[reference]
        unresolved = {
            place_id: reference for place_id, reference in missing.items()
            if reference not in cached
        }
        if not unresolved:
            self._metadata_available = True
            return

        prefixes = {"node": "N", "way": "W", "relation": "R"}
        object_ids = [
            f"{prefixes[kind]}{object_id}" for kind, object_id in unresolved.values()
        ][:50]
        slot_token = None
        try:
            async with self._nominatim_lock:
                slot_token, delay = await asyncio.to_thread(
                    _reserve_nominatim_slot, self.nominatim_cache_path,
                )
                try:
                    if delay:
                        await asyncio.sleep(delay)
                    async with asyncio.timeout(10):
                        response = await self.client.get(
                            self.nominatim_url,
                            params={
                                "osm_ids": ",".join(object_ids),
                                "format": "jsonv2",
                                "extratags": 1,
                            },
                            headers={
                                "Accept": "application/json",
                                "User-Agent": NOMINATIM_USER_AGENT,
                            },
                            timeout=httpx.Timeout(8, connect=3),
                        )
                    response.raise_for_status()
                    if len(response.content) > 2_000_000:
                        raise ValueError("Nominatim response exceeded the size limit.")
                    elements = NominatimResponse.validate_json(response.content)
                finally:
                    await asyncio.to_thread(
                        _release_nominatim_slot, self.nominatim_cache_path, slot_token,
                    )
        except httpx.HTTPStatusError as error:
            self._nominatim_unavailable = True
            logger.warning(
                "OpenStreetMap lookup metadata unavailable: HTTP status=%d",
                error.response.status_code,
            )
        except httpx.TimeoutException:
            self._nominatim_unavailable = True
            logger.warning("OpenStreetMap lookup metadata request timed out")
        except (TimeoutError, httpx.TransportError) as error:
            self._nominatim_unavailable = True
            logger.warning(
                "OpenStreetMap lookup metadata transport failed: kind=%s",
                type(error).__name__,
            )
        except (ValidationError, ValueError, UnicodeDecodeError) as error:
            self._nominatim_unavailable = True
            logger.warning(
                "OpenStreetMap lookup metadata response invalid: kind=%s",
                type(error).__name__,
            )
        except (OSError, sqlite3.Error) as error:
            self._nominatim_unavailable = True
            logger.warning(
                "OpenStreetMap lookup could not reserve a safe request slot: kind=%s",
                type(error).__name__,
            )
        except TimeoutError:
            self._nominatim_unavailable = True
            message = (
                "OpenStreetMap lookup rate limiter timed out"
                if slot_token is None
                else "OpenStreetMap lookup metadata request timed out"
            )
            logger.warning(message)
        else:
            tags_by_reference: dict[tuple[str, str], dict[str, str]] = {}
            for element in elements:
                tags = dict(element.extratags or {})
                if element.category and element.type:
                    tags[element.category] = element.type
                tags_by_reference[(element.osm_type, str(element.osm_id))] = tags
            for place_id, reference in unresolved.items():
                tags = tags_by_reference.setdefault(reference, {})
                self._cache[place_id] = tags
            self._metadata_available = True
            try:
                await asyncio.to_thread(
                    _write_nominatim_cache, self.nominatim_cache_path, tags_by_reference,
                )
            except (OSError, sqlite3.Error):
                self._nominatim_unavailable = True
                logger.warning("OpenStreetMap lookup metadata could not be cached")

    async def tags_for(
        self, candidates: list[PlaceCandidate],
    ) -> tuple[dict[str, dict[str, str]], Literal["available", "unavailable", "not_requested"]]:
        references = {
            candidate.place_id: object_reference(candidate.place_id)
            for candidate in candidates
        }
        references = {key: value for key, value in references.items() if value is not None}
        if not references:
            return {}, "not_requested"

        missing = {key: value for key, value in references.items() if key not in self._cache}
        if missing and not self._overpass_unavailable:
            by_type: dict[str, list[str]] = {"node": [], "way": [], "relation": []}
            for kind, object_id in missing.values():
                by_type[kind].append(object_id)
            selectors = [
                f"{kind}(id:{','.join(dict.fromkeys(ids))});"
                for kind, ids in by_type.items() if ids
            ]
            query = f"[out:json][timeout:8];({''.join(selectors)});out tags;"
            try:
                async with asyncio.timeout(10):
                    response = await self.client.post(
                        self.url, data={"data": query},
                        headers={
                            "Accept": "application/json",
                            "User-Agent": "IstanbulMikroGeziPlanlayicisi/0.1",
                        },
                        timeout=httpx.Timeout(8, connect=3),
                    )
                response.raise_for_status()
                if len(response.content) > 2_000_000:
                    raise ValueError("Overpass response exceeded the size limit.")
                payload = OverpassResponse.model_validate_json(response.content)
            except httpx.HTTPStatusError as error:
                self._overpass_unavailable = True
                logger.warning("OpenStreetMap metadata unavailable: HTTP status=%d", error.response.status_code)
            except httpx.TimeoutException:
                self._overpass_unavailable = True
                logger.warning("OpenStreetMap metadata request timed out")
            except (TimeoutError, httpx.TransportError) as error:
                self._overpass_unavailable = True
                logger.warning("OpenStreetMap metadata transport failed: kind=%s", type(error).__name__)
            except (ValidationError, ValueError, UnicodeDecodeError) as error:
                self._overpass_unavailable = True
                logger.warning("OpenStreetMap metadata response invalid: kind=%s", type(error).__name__)
            else:
                object_tags = {
                    (element.type, str(element.id)): element.tags for element in payload.elements
                }
                for place_id, reference in missing.items():
                    self._cache[place_id] = object_tags.get(reference, {})
                self._metadata_available = True
            if self._overpass_unavailable:
                await self._lookup_missing_tags(missing)
        elif missing:
            await self._lookup_missing_tags(missing)

        result = {key: self._cache[key] for key in references if key in self._cache}
        status: Literal["available", "unavailable", "not_requested"] = (
            "available" if self._metadata_available
            else "unavailable" if self._overpass_unavailable and self._nominatim_unavailable
            else "available"
        )
        return result, status


def enriched_candidate(candidate: PlaceCandidate, tags: dict[str, str] | None) -> PlaceCandidate:
    if not tags:
        return candidate
    return candidate.model_copy(update={
        "categories": list(dict.fromkeys([*candidate.categories, *categories_from_tags(tags)]))
    })


def osm_observations(
    tags: dict[str, str] | None,
) -> tuple[str | None, list[OpeningWindow] | None, tuple[str, str] | None]:
    tags = tags or {}
    return primary_category(tags), parse_opening_hours(tags.get("opening_hours")), _fee_from_tags(tags)


def fetched_at() -> datetime:
    return datetime.now(UTC)
