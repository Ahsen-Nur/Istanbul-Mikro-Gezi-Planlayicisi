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
DAY_NUMBERS = {"mo": 0, "tu": 1, "we": 2, "th": 3, "fr": 4, "sa": 5, "su": 6}
DAY_TOKEN = r"(?:Mo|Tu|We|Th|Fr|Sa|Su)"
TIME_TOKEN = r"(?:[01]?\d|2[0-3]):[0-5]\d"
TIME_RANGE = re.compile(rf"\s*({TIME_TOKEN})\s*[-–]\s*({TIME_TOKEN}|24:00)\s*\Z")
UNSUPPORTED_HOURS_TOKENS = re.compile(
    r"\b(?:ph|sh|sunrise|sunset|dawn|dusk|easter|week|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|appointment)\b|[+?]",
    re.IGNORECASE,
)
DAY_RULE_SPLIT = re.compile(
    rf"(?:(?<=\d)|(?<=off)|(?<=closed)|(?<=24/7))\s*,\s*(?={DAY_TOKEN}\b)",
    re.IGNORECASE,
)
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


def _parse_hhmm(raw: str) -> time:
    hour_str, minute_str = raw.strip().split(":", 1)
    return time(int(hour_str), int(minute_str))


def _weekdays(value: str) -> tuple[list[int], bool] | None:
    """Return (sorted_weekdays, holiday_only) or None if invalid."""
    selected: set[int] = set()
    saw_holiday = False
    for raw_item in value.split(","):
        item = raw_item.strip()
        if not item:
            return None
        if item.upper() in {"PH", "SH"}:
            saw_holiday = True
            continue
        parts = [p.strip().casefold() for p in item.split("-")]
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
    if not selected and saw_holiday:
        return [], True
    return (sorted(selected), False) if selected else None


def parse_opening_hours(value: str | None) -> list[OpeningWindow] | None:
    if not value:
        return None
    # Strip harmless double-quoted comments (e.g. "son giriş 17:00") before parsing.
    expression = re.sub(r'"[^"]*"', "", value).strip().strip(";").strip()
    if not expression:
        return None
    if expression.casefold() in {"24/7", "00:00-24:00", "daily 00:00-24:00", "mo-su 00:00-24:00"}:
        return [
            OpeningWindow(weekday=day, opens=time(0), closes=time(0), full_day=True)
            for day in range(7)
        ]
    if UNSUPPORTED_HOURS_TOKENS.search(expression):
        return None

    by_day: dict[int, list[tuple[time, time, bool]]] = {}
    raw_clauses: list[str] = []
    for semi_part in expression.split(";"):
        semi_part = semi_part.strip()
        if not semi_part:
            continue
        raw_clauses.extend(part.strip() for part in DAY_RULE_SPLIT.split(semi_part) if part.strip())

    if not raw_clauses:
        return None

    day_selector_re = re.compile(rf"{DAY_TOKEN}(?:\s*[-,]\s*{DAY_TOKEN})*\Z", re.IGNORECASE)
    for clause in raw_clauses:
        if clause.casefold() == "24/7":
            for day in range(7):
                by_day[day] = [(time(0), time(0), True)]
            continue
        # Normalize spaces inside day selector like "Mo - Fr, PH 09:00-18:00" -> "Mo-Fr,PH 09:00-18:00"
        normalized_clause = re.sub(r"\s*([-])\s*(?=[A-Za-z]{2}\b)", r"\1", clause)
        normalized_clause = re.sub(r"(?<=\b[A-Za-z]{2})\s*,\s*(?=[A-Za-z]{2}\b)", ",", normalized_clause)
        first, separator, remainder = normalized_clause.partition(" ")
        if separator and day_selector_re.fullmatch(first):
            parsed_days = _weekdays(first)
            if parsed_days is None:
                return None
            weekdays, holiday_only = parsed_days
            if holiday_only:
                continue
            time_expression = remainder.strip()
        elif separator and first.casefold() == "daily":
            weekdays = list(range(7))
            time_expression = remainder.strip()
        else:
            weekdays = list(range(7))
            time_expression = normalized_clause.strip()

        if not weekdays or not time_expression:
            return None

        lowered_time = time_expression.casefold()
        if lowered_time in {"off", "closed"}:
            for day in weekdays:
                by_day.pop(day, None)
            continue
        if lowered_time in {"24/7", "open"}:
            if lowered_time == "open":
                return None
            for day in weekdays:
                by_day[day] = [(time(0), time(0), True)]
            continue

        ranges = [r.strip() for r in time_expression.split(",") if r.strip()]
        if not ranges:
            return None
        parsed_ranges: list[tuple[time, time, bool]] = []
        for time_range in ranges:
            match = TIME_RANGE.fullmatch(time_range)
            if not match:
                return None
            start_raw, end_raw = match.group(1), match.group(2)
            opens = _parse_hhmm(start_raw)
            closes = time(0) if end_raw == "24:00" else _parse_hhmm(end_raw)
            full_day = opens == time(0) and (end_raw == "24:00" or closes == time(0))
            if opens == closes and not full_day:
                return None
            parsed_ranges.append((opens, closes, full_day))

        for day in weekdays:
            by_day[day] = parsed_ranges

    windows = [
        OpeningWindow(weekday=day, opens=opens, closes=closes, full_day=full_day)
        for day in sorted(by_day)
        for opens, closes, full_day in by_day[day]
    ]
    return windows or None


CURRENCY_MAP = {"TL": "TRY", "TRY": "TRY", "EUR": "EUR", "€": "EUR", "USD": "USD", "$": "USD", "GBP": "GBP", "£": "GBP"}
CHARGE_SUFFIX_RE = re.compile(
    r"\s*(\d+(?:[.,]\d{1,2})?)\s*(TRY|TL|EUR|USD|GBP|€|\$|£)(?:\s*/\s*(?:person|adult|kişi|kisi))?\s*\Z",
    re.IGNORECASE,
)
CHARGE_PREFIX_RE = re.compile(
    r"\s*(TRY|TL|EUR|USD|GBP|€|\$|£)\s*(\d+(?:[.,]\d{1,2})?)(?:\s*/\s*(?:person|adult|kişi|kisi))?\s*\Z",
    re.IGNORECASE,
)


def _fee_from_tags(tags: dict[str, str]) -> tuple[str, str] | None:
    fee = tags.get("fee", "").strip().casefold()
    if fee in {"no", "none", "0", "false"}:
        return "0", "TRY"
    for key in ("charge", "fee:amount"):
        raw_charge = tags.get(key, "").strip()
        if not raw_charge:
            continue
        first_clause = raw_charge.split(";", 1)[0].strip()
        if first_clause.casefold() in {"no", "none", "free", "0"}:
            return "0", "TRY"
        match = CHARGE_SUFFIX_RE.fullmatch(first_clause)
        if match:
            currency = CURRENCY_MAP[match.group(2).upper()]
            return match.group(1).replace(",", "."), currency
        prefix_match = CHARGE_PREFIX_RE.fullmatch(first_clause)
        if prefix_match:
            currency = CURRENCY_MAP[prefix_match.group(1).upper()]
            return prefix_match.group(2).replace(",", "."), currency
    return None


def fee_note_from_tags(tags: dict[str, str] | None) -> str | None:
    if not tags:
        return None
    fee = tags.get("fee", "").strip().casefold()
    if fee in {"yes", "true", "customers"} or tags.get("toll", "").strip().casefold() == "yes":
        return "Kaynakta girişin ücretli olduğu belirtiliyor; güncel tutar kayıtlı değil."
    if tags.get("charge"):
        return "Kaynakta ücret kaydı var ancak tekil tutar ayrıştırılamadı."
    return None


def extract_feature_observations(
    tags: dict[str, str] | None,
) -> dict[str, tuple[bool | None, str | None]]:
    """Extract (bool_or_none, note) from OSM tags without guessing missing facts."""
    if not tags:
        return {}
    out: dict[str, tuple[bool | None, str | None]] = {}
    default_note = "OSM kaynağı bildirimi; yerinde doğrulama değildir."

    # 1. Wi-Fi
    ia = tags.get("internet_access", "").strip().casefold()
    ia_tokens = {part.strip() for part in ia.split(";") if part.strip()}
    ia_wlan = tags.get("internet_access:wlan", "").strip().casefold()
    wifi_tag = tags.get("wifi", "").strip().casefold()
    wlan_tag = tags.get("wlan", "").strip().casefold()
    ia_fee = tags.get("internet_access:fee", "").strip().casefold()
    if (
        ia_tokens & {"wlan", "yes", "wifi", "public", "customers", "free"}
        or ia_wlan in {"yes", "customers", "free", "public"}
        or wifi_tag in {"yes", "free", "customers", "wlan", "public"}
        or wlan_tag in {"yes", "free", "customers", "public"}
    ):
        wifi_note = (
            "OSM kaynağı bildirimi (ücretsiz Wi-Fi); yerinde doğrulama değildir."
            if ia_fee in {"no", "none", "free"} or wifi_tag == "free" or ia == "free"
            else "OSM kaynağı bildirimi (ücretli Wi-Fi); yerinde doğrulama değildir."
            if ia_fee == "yes"
            else default_note
        )
        out["wifi"] = (True, wifi_note)
    elif ia == "no" or wifi_tag == "no" or wlan_tag == "no" or (ia_wlan == "no" and not ia_tokens):
        out["wifi"] = (False, default_note)

    # 2. Power outlets (socket, socket:*, power_supply)
    socket_raw = tags.get("socket", "").strip().casefold()
    power_raw = tags.get("power_supply", "").strip().casefold()
    socket_sub = [
        v.strip().casefold()
        for k, v in tags.items()
        if k.casefold().startswith("socket:") and not k.casefold().endswith((":note", ":description")) and v.strip()
    ]
    has_positive_sub = any(
        val in {"yes", "customers", "public", "true"} or (val.isdigit() and int(val) > 0)
        for val in socket_sub
    )
    if (
        socket_raw in {"yes", "customers", "public", "schuko", "type_f", "type_c", "europlug", "usb"}
        or power_raw in {"yes", "schuko", "sockets", "customers", "public"}
        or has_positive_sub
        or (socket_raw.isdigit() and int(socket_raw) > 0)
    ):
        out["power_outlets"] = (True, default_note)
    elif socket_raw in {"no", "0", "none"} or power_raw in {"no", "none"} or (
        socket_sub and all(val in {"no", "0", "none", "false"} for val in socket_sub)
    ):
        out["power_outlets"] = (False, default_note)

    # 3. Laptop / workspace suitability
    lf = tags.get("laptop_friendly", "").strip().casefold()
    laptop = tags.get("laptop", "").strip().casefold()
    cowork = tags.get("coworking", "").strip().casefold()
    workspace = tags.get("workspace", "").strip().casefold()
    if (
        lf in {"yes", "customers", "free", "public"}
        or laptop in {"yes", "customers", "allowed"}
        or cowork == "yes"
        or workspace == "yes"
        or tags.get("amenity", "").strip().casefold() == "coworking_space"
        or tags.get("office", "").strip().casefold() == "coworking"
    ):
        out["laptop_friendly"] = (True, default_note)
    elif lf in {"no", "prohibited"} or laptop in {"no", "prohibited"}:
        out["laptop_friendly"] = (False, default_note)
    elif lf == "limited" or laptop == "limited":
        out["laptop_friendly"] = (None, "Kaynakta sınırlı çalışma imkânı bildirilmiş")

    # 4. Accessibility (wheelchair, toilets:wheelchair)
    wc = tags.get("wheelchair", "").strip().casefold()
    toilets_wc = tags.get("toilets:wheelchair", "").strip().casefold()
    if wc in {"yes", "designated", "true"}:
        out["wheelchair_accessible"] = (True, default_note)
    elif wc in {"no", "false"}:
        out["wheelchair_accessible"] = (False, default_note)
    elif wc == "limited":
        out["wheelchair_accessible"] = (None, "Kısmi erişim (OSM: sınırlı)")
    elif toilets_wc == "yes":
        out["wheelchair_accessible"] = (None, "Giriş doğrulanmadı (engelsiz tuvalet kaydı var)")

    return out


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
        self._full_tag_ids: set[str] = set()
        self._overpass_unavailable = False
        self._nominatim_unavailable = False
        self._metadata_available = False
        self._nominatim_lock = asyncio.Lock()

    def seed_partial_tags(self, place_id: str, tags: dict[str, str]) -> None:
        if not tags:
            return
        existing = self._cache.get(place_id, {})
        self._cache[place_id] = {**tags, **existing}

    def store_full_tags(self, place_id: str, tags: dict[str, str]) -> None:
        existing = self._cache.get(place_id, {})
        self._cache[place_id] = {**existing, **tags}
        self._full_tag_ids.add(place_id)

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
                self.store_full_tags(place_id, cached[reference])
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
                self.store_full_tags(place_id, tags)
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

        providers_by_id = {candidate.place_id: candidate.source.provider for candidate in candidates}
        missing = {
            key: value for key, value in references.items()
            if key not in self._cache or (key not in self._full_tag_ids and providers_by_id.get(key) == "heigit-poi")
        }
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
                    self.store_full_tags(place_id, object_tags.get(reference, {}))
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


def enriched_candidate(
    candidate: PlaceCandidate,
    tags: dict[str, str] | None,
    *,
    osm_metadata_status: str = "not_requested",
) -> PlaceCandidate:
    from .catalog import build_venue_facts
    updates: dict[str, object] = {}
    if tags:
        updates["categories"] = list(dict.fromkeys([*candidate.categories, *categories_from_tags(tags)]))
    updated = candidate.model_copy(update=updates) if updates else candidate
    if tags is not None or osm_metadata_status != "not_requested":
        effective_status = "available" if (tags and osm_metadata_status == "not_requested") else osm_metadata_status
        updated = updated.model_copy(update={
            "facts": build_venue_facts(updated, osm_tags=tags, osm_metadata_status=effective_status),
        })
    return updated


def osm_observations(
    tags: dict[str, str] | None,
) -> tuple[str | None, list[OpeningWindow] | None, tuple[str, str] | None]:
    tags = tags or {}
    return primary_category(tags), parse_opening_hours(tags.get("opening_hours")), _fee_from_tags(tags)


def fetched_at() -> datetime:
    return datetime.now(UTC)
