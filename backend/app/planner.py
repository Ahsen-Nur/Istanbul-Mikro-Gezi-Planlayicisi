import asyncio
import logging
import re
import unicodedata
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from math import asin, ceil, cos, radians, sin, sqrt
from time import monotonic
from typing import TypeVar

from mcp import ClientSession
from pydantic import BaseModel, ValidationError

from .mcp_client import mcp_session
from .planning_contracts import (
    AgentAlternativeArguments,
    AgentDecisionTrace,
    AgentRunTrace,
    AgentSearchArguments,
    AgentToolDecision,
    BudgetRejectionTrace,
    CandidateSelectionTrace,
    Intent,
    PlanRequest,
    PlanResult,
    ScheduledStop,
    SearchTrace,
    ToolCallSummary,
    TripPreferences,
)
from .planning_llm import Interpreter, LLMError
from .travel.catalog import estimated_visit_minutes
from .travel.contracts import (
    AlternativeMatches,
    CheckStatus,
    Coordinate,
    ItineraryCheck,
    ItineraryStop,
    Observation,
    PlaceCandidate,
    PlaceDetails,
    PlaceMatches,
    Profile,
    Route,
)
from .travel.discovery import categories_for
from .travel.geography import (
    area_radius,
    area_scale,
    district_in,
    districts_in,
    in_istanbul,
    normalize,
    same_region,
    within_scope,
)
from .travel.osm import is_visit_worthy, matches_category_preference
from .travel.validation import ISTANBUL

MAX_ATTEMPTS = 3
MAX_TOOL_CALLS = 50
MAX_AGENT_STEPS = 16
MAX_AGENT_LLM_DECISIONS = 3
MAX_BUDGET_ROUTE_ESTIMATES = 12
DEFAULT_VISIT_MINUTES = 30
SEARCH_AREA_RADIUS_METERS = 8_000
ISTANBUL_SEARCH_RADIUS_METERS = 45_000
FALLBACK_SEARCH_QUERIES = ("bahçe", "sanat galerisi", "cami", "manzara noktası", "anıt")
CANONICAL_QUERY_TERMS = {
    "museum": "müze",
    "historic": "tarihi yapı",
    "gallery": "sanat galerisi",
    "worship": "cami",
    "park": "park",
    "cafe": "kafe",
    "library": "kütüphane",
    "coast": "sahil",
    "viewpoint": "manzara noktası",
}
STRICT_CATEGORY_PATTERN = re.compile(
    r"\b(?:yalnızca|yalnizca|sadece|sırf|sirf|tamamı|tamami|hepsi|tek\s+tür)\b"
    r"|(?:dan|den|tan|ten)\s+(?:oluşan|olusan|ibaret)",
    re.IGNORECASE,
)
GREETING = {"selam", "merhaba", "hey", "hello", "hi", "selamlar", "iyi günler", "günaydın"}
Value = TypeVar("Value", bound=BaseModel)
logger = logging.getLogger(__name__)


@dataclass
class PlanningState:
    iterations: int = 0
    agent_steps: int = 0
    agent_decisions: list[AgentToolDecision] = field(default_factory=list)
    trace: AgentRunTrace = field(default_factory=AgentRunTrace)
    observations: list[dict[str, object]] = field(default_factory=list)
    calls: list[ToolCallSummary] = field(default_factory=list)
    candidates: dict[str, list[PlaceCandidate]] = field(default_factory=dict)
    details: dict[str, PlaceDetails] = field(default_factory=dict)
    routes: dict[tuple, Route | None] = field(default_factory=dict)
    budget_estimates: dict[tuple, float | None] = field(default_factory=dict)
    budget_route_estimates: int = 0
    last_error: str | None = None


class ToolUnavailable(Exception):
    pass


def _agent_result(result: BaseModel) -> dict[str, object]:
    if isinstance(result, PlaceMatches):
        snapshot: dict[str, object] = {
            "candidate_count": len(result.candidates),
            "candidates": [
                {
                    "place_id": candidate.place_id,
                    "name": candidate.name,
                    "categories": candidate.categories[:5],
                    "coordinate": candidate.coordinate.model_dump(mode="json"),
                }
                for candidate in result.candidates[:10]
            ],
            "osm_metadata_status": result.osm_metadata_status,
        }
        if isinstance(result, AlternativeMatches):
            snapshot["status"] = result.status
        return snapshot
    return result.model_dump(mode="json", exclude={"geometry"})


def _tool_result_summary(name: str, result: BaseModel) -> str:
    if isinstance(result, PlaceMatches):
        prefix = "Alternatifler" if isinstance(result, AlternativeMatches) else "Adaylar"
        return (
            f"{prefix}: count={len(result.candidates)}, "
            f"osm_metadata={result.osm_metadata_status}, discovery={result.discovery_source}."
        )
    if isinstance(result, PlaceDetails):
        statuses = (
            f"category={result.category.status},visit_minutes={result.visit_minutes.status},"
            f"opening_hours={result.opening_hours.status},admission_fee={result.admission_fee.status},"
            f"accessibility={result.wheelchair_accessible.status}"
        )
        return f"Mekân ayrıntı durumları: {statuses}."
    if isinstance(result, Route):
        return (
            f"Rota: duration_seconds={result.duration_seconds:g}, "
            f"distance_m={result.distance_m:g}."
        )
    if isinstance(result, ItineraryCheck):
        codes = sorted({finding.code for finding in result.findings})
        return (
            f"Doğrulama: status={result.status}, "
            f"scheduled_minutes={result.scheduled_minutes:g}, findings={','.join(codes)}."
        )
    return {
        "validate_itinerary": "Plan doğrulaması tamamlandı.",
    }.get(name, "Araç çağrısı tamamlandı.")


def _safe_trace_text(value: str, *, max_length: int = 160) -> str:
    text = " ".join(value.split())
    text = re.sub(
        r"(?i)\b(?:api[_ -]?key|authorization|token|secret|password)\s*[:=]?\s*[A-Za-z0-9._~+/-]+=*",
        "[redacted]",
        text,
    )
    text = re.sub(
        r"(?i)\b(?:bearer\s+|sk-|AIza)[A-Za-z0-9._~+/-]{16,}=*",
        "[redacted]",
        text,
    )
    text = re.sub(
        r"\b(?=[A-Za-z0-9._-]{24,}\b)(?=[A-Za-z0-9._-]*[A-Za-z])"
        r"(?=[A-Za-z0-9._-]*\d)[A-Za-z0-9._-]+\b",
        "[redacted]",
        text,
    )
    text = re.sub(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[redacted]", text)
    text = re.sub(r"(?<!\w)\+?[\d][\d ().-]{7,}[\d](?!\w)", "[redacted]", text)
    text = re.sub(
        r"(?i)\b\d{1,5}\s*(?:no|numara|sok(?:ak)?|sk\.|cad(?:de)?|cd\.|mah(?:allesi)?|apt\.?)\b",
        "[location redacted]",
        text,
    )
    text = re.sub(
        r"(?i)\b(?:no|numara|apt\.?|daire)\s*[:#-]?\s*\d{1,5}\b",
        "[location redacted]",
        text,
    )
    text = re.sub(r"(?<!\w)-?\d{1,3}\.\d{3,}\s*[,;/]\s*-?\d{1,3}\.\d{3,}(?!\w)", "[location redacted]", text)
    return text[:max_length]


class Tools:
    def __init__(
        self,
        session: ClientSession,
        available: set[str],
        discovered: list[dict[str, object]],
        state: PlanningState,
    ):
        self.session = session
        self.available = available
        self.discovered = discovered
        self.state = state

    async def call(self, name: str, payload: dict, schema: type[Value]) -> Value:
        if name not in self.available or len(self.state.calls) >= MAX_TOOL_CALLS:
            raise ToolUnavailable("Gerekli araç keşfedilemedi veya araç çağrısı sınırına ulaşıldı.")
        started_at = datetime.now(UTC)
        started = monotonic()
        summary = "Araç yanıtı alınamadı."
        status = "failed"
        try:
            reply = await self.session.call_tool(name, payload)
            if reply.isError:
                text = " ".join(getattr(block, "text", "") for block in reply.content)
                messages = {
                    "provider_not_configured": "Konum ve rota servisi için ORS_API_KEY ayarlanmalı.",
                    "provider_auth": "Konum ve rota servisi erişimi reddetti.",
                    "provider_quota": "Konum ve rota servisi kotası doldu.",
                    "provider_timeout": "Konum ve rota servisi zamanında yanıt vermedi.",
                    "provider_request_rejected": "Seçilen konumlar arasında rota bulunamadı.",
                    "provider_unavailable": "Konum ve rota servisi şu anda kullanılamıyor.",
                    "place_not_found": "Seçilen mekânın ayrıntıları bulunamadı.",
                    "place_id_mismatch": "Mekân ayrıntı isteğinin kimliği adayla eşleşmedi.",
                }
                summary = next((message for code, message in messages.items() if code in text), summary)
                raise ToolUnavailable(summary)
            result = schema.model_validate(reply.structuredContent)
            status = "succeeded"
            self.state.observations.append({
                "tool_name": name,
                "arguments": payload,
                "result": _agent_result(result),
            })
            summary = _tool_result_summary(name, result)
            if (
                getattr(result, "osm_metadata_status", None) == "unavailable"
                and name in {"search_places", "find_alternatives"}
            ):
                summary = f"Keşif servisi kısıtlı; yedek aday sayısı={len(result.candidates)}."
            return result
        except ToolUnavailable:
            raise
        except Exception:  # noqa: BLE001 - Adapt SDK transport and protocol failures.
            # SDK transport/protocol errors may contain server payloads.
            raise ToolUnavailable(summary) from None
        finally:
            self.state.calls.append(ToolCallSummary(
                tool_name=name, status=status, started_at=started_at,
                duration_ms=round((monotonic() - started) * 1000), result_summary=summary,
            ))


async def _tools(stack: AsyncExitStack, state: PlanningState) -> Tools:
    try:
        session = await stack.enter_async_context(mcp_session())
        definitions = (await session.list_tools()).tools
        available = {tool.name for tool in definitions}
        discovered = [
            {
                "name": tool.name,
                "description": tool.description or "",
                "inputSchema": tool.inputSchema,
            }
            for tool in definitions
        ]
    except Exception:  # noqa: BLE001 - SDK startup can raise a transport exception group.
        raise ToolUnavailable("MCP araç sunucusu açılamadı.") from None
    return Tools(session, available, discovered, state)


@asynccontextmanager
async def planning_tools(state: PlanningState):
    stack = AsyncExitStack()
    try:
        yield await _tools(stack, state)
    finally:
        await stack.aclose()


async def search_places(query: str, limit: int) -> PlaceMatches:
    async with planning_tools(PlanningState()) as tools:
        return await tools.call("search_places", {"query": query, "limit": limit}, PlaceMatches)


def _preferences(intent: Intent, request: PlanRequest, previous: PlanResult | None) -> TripPreferences:
    previous_values = (
        previous.preferences.model_dump(exclude_unset=True)
        if previous and previous.preferences else {}
    )
    explicit = request.preferences.model_dump(exclude_unset=True) if request.preferences else {}
    inferred = intent.preferences.model_dump(exclude_unset=True, exclude_none=True)
    return TripPreferences.model_validate(previous_values | inferred | explicit)


def _normalized_name(value: str) -> str:
    return normalize(value)


def _distance_m(first: Coordinate, second: Coordinate) -> float:
    latitude_delta = radians(second.latitude - first.latitude)
    longitude_delta = radians(second.longitude - first.longitude)
    latitude_first = radians(first.latitude)
    latitude_second = radians(second.latitude)
    value = (
        sin(latitude_delta / 2) ** 2
        + cos(latitude_first) * cos(latitude_second) * sin(longitude_delta / 2) ** 2
    )
    return 6_371_000 * 2 * asin(sqrt(min(1.0, value)))


def _search_area_radius(search_area: str) -> int:
    return area_radius(search_area)


def _matches_search_area(candidate: PlaceCandidate, search_area: str, center: Coordinate,
                         anchor: PlaceCandidate | None = None) -> bool:
    if anchor is not None:
        return within_scope(candidate, search_area, anchor)
    return same_region(candidate, search_area) and _distance_m(candidate.coordinate, center) <= area_radius(search_area)


def _same_place(first: PlaceCandidate, second: PlaceCandidate) -> bool:
    return first.place_id == second.place_id or _distance_m(first.coordinate, second.coordinate) < 8 or (
        _normalized_name(first.name) == _normalized_name(second.name)
        and _distance_m(first.coordinate, second.coordinate) <= 25
    )


def _allowed_candidate(candidate: PlaceCandidate, preferences: TripPreferences) -> bool:
    if not is_visit_worthy(candidate) or not matches_category_preference(preferences.required_categories, candidate.categories):
        return False
    if any('kultur' in normalize(category) for category in preferences.preferred_categories):
        return matches_category_preference(preferences.preferred_categories, candidate.categories)
    return True


def _preferred_candidate(candidate: PlaceCandidate, preferences: TripPreferences) -> bool:
    return matches_category_preference(
        preferences.preferred_categories, candidate.categories
    )


def _unique_candidate(
    candidate: PlaceCandidate,
    selected: list[tuple[str, PlaceCandidate]],
    endpoints: list[PlaceCandidate],
) -> bool:
    return not any(_same_place(candidate, place) for place in endpoints) and not any(
        _same_place(candidate, place) for _, place in selected
    )


def _order_stops(
    selected: list[tuple[str, PlaceCandidate]],
    origin: Coordinate | None,
    destination: Coordinate | None,
) -> list[tuple[str, PlaceCandidate]]:
    if len(selected) < 2:
        return selected
    remaining = list(selected)
    ordered: list[tuple[str, PlaceCandidate]] = []
    current = origin
    if current is None:
        ordered.append(remaining.pop(0))
        current = ordered[0][1].coordinate
    while remaining:
        next_index = min(
            range(len(remaining)),
            key=lambda index: (
                _distance_m(current, remaining[index][1].coordinate)
                + (_distance_m(remaining[index][1].coordinate, destination) if destination else 0),
                index,
            ),
        )
        item = remaining.pop(next_index)
        ordered.append(item)
        current = item[1].coordinate
    return ordered


def _next_search_action(
    query_order: list[str],
    searched_queries: set[str],
    attempted_alternatives: set[str],
    candidate_pools: dict[str, list[PlaceCandidate]],
    selected: list[tuple[str, PlaceCandidate]],
    endpoints: list[PlaceCandidate],
    preferences: TripPreferences,
    available_tools: set[str],
    last_search_query: str | None,
) -> tuple[str, str] | None:
    if len(selected) >= preferences.target_stop_count:
        return None

    if (
        last_search_query
        and last_search_query not in attempted_alternatives
        and "find_alternatives" in available_tools
        and preferences.preferred_categories
    ):
        current = next(
            (place for query, place in selected if query == last_search_query),
            None,
        )
        if current is not None and not _preferred_candidate(current, preferences):
            return "find_alternatives", last_search_query

    pending = [query for query in query_order if query not in searched_queries]
    if pending and "search_places" in available_tools:
        return "search_places", pending[0]

    if "find_alternatives" not in available_tools:
        return None
    for query in query_order:
        if query in attempted_alternatives:
            continue
        if any(
            _allowed_candidate(candidate, preferences)
            and _unique_candidate(candidate, selected, endpoints)
            for candidate in candidate_pools.get(query, [])
        ):
            return "find_alternatives", query
    return next(
        (
            ("find_alternatives", query)
            for query in query_order
            if query not in attempted_alternatives
        ),
        None,
    )


def _alternative_excluded_id(
    query: str,
    candidate_pools: dict[str, list[PlaceCandidate]],
    selected: list[tuple[str, PlaceCandidate]],
) -> str:
    current = next((place for name, place in selected if name == query), None)
    pool = candidate_pools.get(query, [])
    return (
        current.place_id if current
        else pool[0].place_id if pool
        else f"no-existing-candidate:{query}"[:255]
    )


def _candidate_visit_minutes(candidate: PlaceCandidate, state: PlanningState) -> int:
    details = state.details.get(candidate.place_id)
    if details is not None and details.visit_minutes.value is not None:
        return details.visit_minutes.value
    for category in candidate.categories:
        estimate = estimated_visit_minutes(category)
        if estimate is not None:
            return estimate
    return DEFAULT_VISIT_MINUTES


async def _route_between(
    tools: Tools, profile: Profile, start: Coordinate, end: Coordinate,
) -> Route | None:
    key = (profile, start.longitude, start.latitude, end.longitude, end.latitude)
    if key not in tools.state.routes:
        try:
            tools.state.routes[key] = await tools.call("get_route", {
                "profile": profile,
                "coordinates": [start.model_dump(mode="json"), end.model_dump(mode="json")],
            }, Route)
        except ToolUnavailable as error:
            tools.state.last_error = str(error)
            tools.state.routes[key] = None
    return tools.state.routes[key]


async def _projected_total_minutes(
    tools: Tools,
    selected: list[tuple[str, PlaceCandidate]],
    origin: Coordinate | None,
    destination: PlaceCandidate | None,
    profile: Profile,
) -> float | None:
    ordered = _order_stops(
        selected, origin, destination.coordinate if destination is not None else None,
    )
    coordinates = [origin] if origin is not None else []
    coordinates.extend(candidate.coordinate for _, candidate in ordered)
    if (
        destination is not None and ordered
        and not _same_place(ordered[-1][1], destination)
    ):
        coordinates.append(destination.coordinate)

    route_seconds = 0.0
    if len(coordinates) > 1:
        key = (profile, *((
            coordinate.longitude, coordinate.latitude,
        ) for coordinate in coordinates))
        if key not in tools.state.budget_estimates:
            if tools.state.budget_route_estimates >= MAX_BUDGET_ROUTE_ESTIMATES:
                tools.state.budget_estimates[key] = None
            else:
                tools.state.budget_route_estimates += 1
                try:
                    route = await tools.call("get_route", {
                        "profile": profile,
                        "coordinates": [coordinate.model_dump(mode="json") for coordinate in coordinates],
                    }, Route)
                except ToolUnavailable as error:
                    tools.state.last_error = str(error)
                    tools.state.budget_estimates[key] = None
                else:
                    tools.state.budget_estimates[key] = route.duration_seconds / 60
        estimate = tools.state.budget_estimates[key]
        if estimate is None:
            return None
        route_seconds = estimate * 60

    visit_seconds = sum(
        _candidate_visit_minutes(candidate, tools.state) * 60
        for _, candidate in ordered
    )
    return (route_seconds + visit_seconds) / 60


MAX_LIST_RESULTS = 20
COUNT_WORDS = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6,
               "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10, "yirmi": 20,
               "otuz": 30, "kirk": 40, "elli": 50, "yuz": 100, "bin": 1000}


def listing_count(message: str, default: int) -> int:
    text = "".join(c for c in unicodedata.normalize("NFKD", message.casefold().replace("ı", "i")) if not unicodedata.combining(c))
    # Only a count adjacent to a venue/result noun; hours and route stops are separate.
    words = "|".join(COUNT_WORDS)
    match = re.search(r"\b(\d{1,9}|(?:" + words + r")(?:\s+(?:" + words + r"))*)(?:\s+(?:adet|tane))?\s+(?:kutuphane|kafe|kahve|muze|park|tarihi|galeri|mekan|oneri|sonuc|sahil|cami)", text)
    if not match:
        return default
    value = match.group(1)
    if value.isdigit():
        return max(1, int(value))
    total = current = 0
    for word in value.split():
        number = COUNT_WORDS[word]
        if number == 100:
            current = max(1, current) * 100
        elif number == 1000:
            total += max(1, current) * 1000
            current = 0
        else:
            current += number
    return max(1, total + current)


class Planner:
    def __init__(self, interpreter: Interpreter):
        self.interpreter = interpreter

    async def run(
        self, request: PlanRequest, previous: PlanResult | None = None, feedback: str | None = None,
    ) -> tuple[PlanResult, PlanningState]:
        state = PlanningState()
        if previous is None and request.message.lower().strip(" .!?👋") in GREETING:
            return PlanResult(kind="answer", message="Merhaba! İstanbul’da nasıl bir gezi yapmak istersin?"), state

        requested_text = feedback or request.message
        unsupported = any(term in normalize(requested_text) for term in ("sosyaltesis", "hastane", "eczane", "benzinistasyon", "benzinlik"))
        if unsupported and not categories_for(requested_text):
            return PlanResult(kind="answer", message="Bu sistem İstanbul mikro gezileri içindir. Sosyal tesis, hastane, eczane ve benzin istasyonu kategorilerini güvenilir biçimde desteklemiyor. Kütüphane, kafe, müze, tarihî yapı, sanat galerisi/kültür merkezi, park, sahil, ibadet yeri veya manzara noktası arayabilirsin. Sağlık hizmetleri için resmî sağlık kaynaklarını kullan."), state
        intent = await self.interpreter.interpret(request, previous, feedback)
        context = intent.search_context
        if intent.action == "search" and context.geographic_region and not intent.preferences.search_area:
            if district_in(context.geographic_region):
                intent.preferences.search_area = context.geographic_region
            elif not context.station and not context.transit_line:
                return PlanResult(kind="clarification", clarification_field="search_area",
                    message="Aramayı hangi ilçe veya semtte yapalım? Bu geniş bölgenin sınırlarını ve istenen mekân özelliklerini henüz doğrulayamadım."), state
        if context.transit_line and not (context.station or district_in(intent.preferences.search_area or "")):
            return PlanResult(kind="clarification", clarification_field="search_area",
                message=f"{context.transit_line} üzerinde hangi istasyon veya ilçeyi tercih edersin? Hat yakınlığı, priz ve uzun süreli çalışma uygunluğu henüz doğrulanmadı."), state
        if intent.action == "answer" and previous is None:
            return PlanResult(kind="answer", message=intent.reply or "İstanbul gezileri hakkında yardımcı olabilirim."), state
        if intent.action == "clarify":
            return PlanResult(kind="clarification", message=intent.reply or "Gezi için hangi bölgede başlamak istersin?"), state

        try:
            preferences = _preferences(intent, request, previous)
        except ValidationError:
            return PlanResult(kind="clarification", message="Gezi için başlangıç ve bitiş saatini netleştirir misin?"), state

        explicit_required = bool(
            (request.preferences and request.preferences.required_categories)
            or (previous and previous.preferences and previous.preferences.required_categories)
        )
        strict_text = (
            feedback
            if (feedback and STRICT_CATEGORY_PATTERN.search(feedback))
            else request.message
            if STRICT_CATEGORY_PATTERN.search(request.message)
            else None
        )
        if strict_text is not None:
            explicit = categories_for(strict_text)
            if explicit:
                preferences.required_categories = explicit
        elif not explicit_required and preferences.required_categories:
            preferences.preferred_categories = list(
                dict.fromkeys([*preferences.preferred_categories, *preferences.required_categories])
            )
            preferences.required_categories = []
        if strict_text is None and 'kultur' in normalize(request.message) and 'kulturmerkez' not in normalize(request.message):
            preferences.preferred_categories = list(dict.fromkeys([*preferences.preferred_categories, 'kültür']))
        explicit_kinds = categories_for(requested_text)
        broad_culture = 'kultur' in normalize(requested_text) and 'kulturmerkez' not in normalize(requested_text)
        if explicit_kinds and not broad_culture and not explicit_required and strict_text is None:
            preferences.required_categories = explicit_kinds
        if preferences.required_categories:
            preferences.required_categories = categories_for(" ".join(preferences.required_categories)) or preferences.required_categories

        for location_field in ('search_area', 'start_location', 'end_location'):
            if len(districts_in(getattr(preferences, location_field) or '')) > 1:
                return PlanResult(kind="clarification", clarification_field=location_field, message="Birden fazla ilçe belirtildi. Bu konum için hangi ilçeyi kullanmalıyım?"), state

        try:
            async with asyncio.timeout(90), planning_tools(state) as tools:
                if previous is None and intent.action in {"search", "geocode"}:
                    name = "search_places" if intent.action == "search" else "geocode_location"
                    query = (intent.queries or [request.message[:200]])[0]
                    if name == "search_places" and (context.category or explicit_kinds):
                        category_query = CANONICAL_QUERY_TERMS[explicit_kinds[0]] if len(explicit_kinds) == 1 else context.category or " ".join(CANONICAL_QUERY_TERMS[k] for k in explicit_kinds)
                        query = " ".join(p for p in [preferences.search_area, category_query] if p)
                    payload = {"query": query}
                    if name == "search_places" and preferences.search_area:
                        payload["search_area"] = preferences.search_area
                    if name == "search_places":
                        return await self._list_places(tools, request, intent, preferences, query), state
                    found = await tools.call(name, payload, PlaceMatches)
                    notes = list(found.notices)
                    if context.requested_features:
                        notes.append("İstenen özellikler henüz doğrulanmadı: " + ", ".join(context.requested_features) + ".")
                    if context.transit_line:
                        notes.append("İstenen ulaşım hattına veya istasyona yakınlık doğrulanmadı; toplu taşıma güzergâhı hesaplanmadı.")
                    if context.usage_duration_minutes or context.activity:
                        notes.append("İstenen kullanım/çalışma süresi ve mekânda uzun süre kalabilme uygunluğu doğrulanmadı; bu süre gezi bütçesi değildir.")
                    has_unverified_feature_request = bool(
                        context.requested_features
                        or context.transit_line
                        or context.usage_duration_minutes
                        or context.activity
                    )
                    message = (
                        f"{len(found.candidates)} mekân adayı bulundu. İstenen özelliklerin doğrulama notlarını kontrol et."
                        if found.candidates and has_unverified_feature_request
                        else f"{len(found.candidates)} mekân adayı bulundu."
                        if found.candidates
                        else "Bu bölgede uygun aday bulunamadı. Daha belirli bir bölgeyle arayabilirsin."
                    )
                    return PlanResult(kind="locations", message=message, candidates=found.candidates, assumptions=notes), state
                return await self._plan(tools, preferences, intent.queries, request, intent), state
        except (ToolUnavailable, TimeoutError) as error:
            message = str(error) if isinstance(error, ToolUnavailable) else "Planlama zaman sınırına ulaştı."
            state.last_error = message
            return PlanResult(
                kind="plan", status="failed", message=message, preferences=preferences,
                requested_stop_count=preferences.target_stop_count,
                missing_stop_count=preferences.target_stop_count,
                shortfall_reasons=[message],
            ), state

    async def _list_places(self, tools: Tools, request: PlanRequest, intent: Intent,
                           preferences: TripPreferences, query: str) -> PlanResult:
        requested = listing_count(request.message, intent.requested_result_count)
        target = min(requested, MAX_LIST_RESULTS)
        candidates: list[PlaceCandidate] = []
        notices: list[str] = []
        selector = callable(getattr(type(self.interpreter), "select_tool", None))
        calls = 0
        while tools.state.agent_steps < MAX_AGENT_STEPS and len(candidates) < target:
            name = "search_places" if calls == 0 else "find_alternatives"
            if name not in tools.available or calls >= 4:
                break
            arguments = {"query": query, "limit": min(10 if name == "search_places" else 9, target - len(candidates))}
            if preferences.search_area:
                arguments["search_area"] = preferences.search_area
            if calls:
                arguments["excluded_place_id"] = candidates[0].place_id if candidates else "no-selected-candidate"
                arguments["excluded_place_ids"] = [p.place_id for p in candidates]
                if selector:
                    try:
                        decision = await self.interpreter.select_tool(request, intent, {
                            "query_options": [], "alternative_options": [{"query_id": "a0", "query": query}],
                            "requested_result_count": requested, "effective_result_limit": target,
                            "found_result_count": len(candidates), "remaining_result_count": target-len(candidates),
                            "previous_tool_results": tools.state.observations[-2:],
                        }, tools.discovered, ["find_alternatives"])
                        if not isinstance(decision, AgentToolDecision):
                            raise ValueError("invalid_decision_type")
                        if decision.done and calls == 1:
                            raise ValueError("premature_done")
                        if not decision.done:
                            parsed = AgentAlternativeArguments.model_validate(decision.arguments)
                            if decision.tool_name != "find_alternatives" or parsed.query_id != "a0" or parsed.query or parsed.near or parsed.excluded_place_id:
                                raise ValueError("alternative_not_allowed")
                        tools.state.trace.decisions.append(AgentDecisionTrace(tool_name=decision.tool_name, reason=_safe_trace_text(decision.reason, max_length=240), done=decision.done))
                        tools.state.trace.selector_status = "done" if decision.done else "active"
                        if decision.done:
                            break
                    except (LLMError, ValueError, ValidationError) as error:
                        if not isinstance(error, LLMError):
                            tools.state.trace.decisions.append(AgentDecisionTrace(status="rejected", rejection_code="invalid_listing_decision", tool_name="find_alternatives", reason="Listeleme kararı güvenli alternatif sözleşmesine uymadı.", done=False))
                        tools.state.trace.selector_status = "fallback"
                        tools.state.trace.selector_fallback_reason = error.code if isinstance(error, LLMError) else "invalid_decision"
                else:
                    tools.state.trace.selector_status = "fallback"
                    tools.state.trace.selector_fallback_reason = "selector_unavailable"
            tools.state.agent_steps += 1
            calls += 1
            try:
                found = await tools.call(name, arguments, AlternativeMatches if calls > 1 else PlaceMatches)
            except ToolUnavailable:
                if candidates:
                    notices.append("Alternatif arama servisine ulaşılamadı; eldeki uygun adaylar korundu.")
                    break
                raise
            eligible = [p for p in found.candidates if _allowed_candidate(p, preferences)
                        and (not preferences.search_area or same_region(p, preferences.search_area))]
            tools.state.trace.searches.append(SearchTrace(tool_name=name, query=_safe_trace_text(query), candidate_count=len(found.candidates), eligible_candidate_count=len(eligible), status="succeeded"))
            before = len(candidates)
            for candidate in eligible:
                if len(candidates) >= target:
                    break
                if not any(_same_place(candidate, other) for other in candidates):
                    candidates.append(candidate)
            notices.extend(found.notices if isinstance(found, PlaceMatches) else [])
            if calls > 1 and len(candidates) == before:
                break
        context = intent.search_context
        if context.requested_features:
            notices.append("İstenen özellikler henüz doğrulanmadı: " + ", ".join(context.requested_features) + ".")
        if context.transit_line:
            notices.append("İstenen ulaşım hattına veya istasyona yakınlık doğrulanmadı; toplu taşıma güzergâhı hesaplanmadı.")
        if context.usage_duration_minutes or context.activity:
            notices.append("İstenen kullanım/çalışma süresi ve mekânda uzun süre kalabilme uygunluğu doğrulanmadı; bu süre gezi bütçesi değildir.")
        if requested > target:
            notices.append(f"Tek listede en fazla {MAX_LIST_RESULTS} öneri gösterilir; {requested} isteği bu sınırla değerlendirildi.")
        missing = max(0, requested-len(candidates))
        reasons = []
        if len(candidates) < target:
            reasons.append("Belirtilen bölge ve kategoride sağlayıcıların sunduğu benzersiz uygun adaylar hedefe yetmedi; coğrafi sınır genişletilmedi.")
        message = f"{len(candidates)}/{requested} mekân adayı bulundu."
        if context.requested_features or context.activity:
            message += " İstenen özelliklerin doğrulama notlarını kontrol et."
        return PlanResult(kind="locations", message=message, candidates=candidates,
                          preferences=preferences, requested_result_count=requested,
                          effective_result_limit=target, missing_result_count=missing,
                          shortfall_reasons=reasons, assumptions=list(dict.fromkeys([*notices, *reasons])))

    async def _plan(
        self,
        tools: Tools,
        preferences: TripPreferences,
        queries: list[str],
        request: PlanRequest,
        intent: Intent,
    ) -> PlanResult:
        assumptions = ["Rota ve ziyaret süreleri tahminidir. Giriş ücreti toplamına ulaşım ve yemek dâhil değildir."]
        target_count = preferences.target_stop_count
        start = preferences.earliest_start
        if start is None:
            if preferences.latest_end is not None and preferences.latest_end <= datetime.now(ISTANBUL):
                return PlanResult(kind="clarification", message="Bitiş zamanı geçmişte. Hangi gün gitmek istersin?")
            local_now = datetime.now(ISTANBUL)
            next_day = datetime.combine(local_now.date() + timedelta(days=1), time(10), ISTANBUL)
            start = max(local_now, preferences.latest_end - timedelta(hours=2)) if preferences.latest_end else next_day
            assumptions.append(f"Varsayılan başlangıç: {start.astimezone(ISTANBUL):%d.%m.%Y %H:%M} (İstanbul).")
        profile: Profile = preferences.transport_profile or ("wheelchair" if preferences.wheelchair_required else "foot-walking")
        if preferences.transport_profile is None:
            assumptions.append(f"Varsayılan rota profili: {profile}.")

        origin_place = None
        origin = None
        if preferences.start_location:
            results = await tools.call("geocode_location", {"query": preferences.start_location}, PlaceMatches)
            term = _normalized_name(preferences.start_location)
            exact = [
                candidate for candidate in results.candidates
                if term in _normalized_name(candidate.name)
                or term in _normalized_name(candidate.address_label or "")
            ]
            choices = [c for c in (exact or results.candidates) if in_istanbul(c)]
            if len(choices) != 1:
                return PlanResult(
                    kind="clarification", clarification_field="start_location",
                    message="Başlangıç noktasını daha açık yazar mısın?", candidates=results.candidates,
                )
            origin_place = choices[0]
            origin = origin_place.coordinate
        else:
            assumptions.append("Gezi ilk durakta başlar.")

        destination_place = None
        if preferences.end_location:
            results = await tools.call("geocode_location", {"query": preferences.end_location}, PlaceMatches)
            term = _normalized_name(preferences.end_location)
            exact = [
                candidate for candidate in results.candidates
                if term in _normalized_name(candidate.name)
                or term in _normalized_name(candidate.address_label or "")
            ]
            choices = [c for c in (exact or results.candidates) if in_istanbul(c)]
            if len(choices) != 1:
                return PlanResult(
                    kind="clarification", clarification_field="end_location",
                    message="Bitiş noktasını daha açık yazar mısın?", candidates=results.candidates,
                )
            destination_place = choices[0]
        elif preferences.return_to_start:
            destination_place = origin_place

        search_area_center = None
        search_area_anchor = None
        if preferences.search_area:
            area_lookup = (district_in(preferences.search_area) or preferences.search_area) if area_scale(preferences.search_area) != "local" else preferences.search_area
            results = await tools.call(
                "geocode_location", {"query": area_lookup, "limit": 5}, PlaceMatches,
            )
            area_term = _normalized_name(area_lookup)
            exact_names = [
                candidate for candidate in results.candidates
                if _normalized_name(candidate.name) == area_term
            ]
            matching_labels = [
                candidate for candidate in results.candidates
                if area_term in _normalized_name(candidate.name)
                or area_term in _normalized_name(candidate.address_label or "")
            ]
            choices = [c for c in (exact_names or matching_labels) if in_istanbul(c)]
            if len(choices) > 1:
                # Prefer the administrative district, never merely an identical name.
                administrative = [c for c in choices if c.district and normalize(c.district) == area_term]
                choices = administrative or choices
            if len(choices) != 1:
                return PlanResult(
                    kind="clarification",
                    clarification_field="search_area",
                    message="Belirttiğin gezi bölgesini netleştirebilir misin?",
                    candidates=results.candidates,
                )
            search_area_anchor = choices[0]
            search_area_center = search_area_anchor.coordinate
            if area_scale(preferences.search_area) == "local":
                boundary = "sağlayıcının sınır kutusu ve" if search_area_anchor.bounding_box else "kesin sınır bulunamadığı için"
                assumptions.append(f"{preferences.search_area}: {boundary} en fazla {area_radius(preferences.search_area, search_area_anchor)} m çevre kullanıldı. Bu bir semt sınırı garantisi değildir; arama alanı genişletilmedi.")
            else:
                assumptions.append(f"{preferences.search_area}: il/ilçe bağlamı ve ek mesafe filtresi uygulandı.")
            if origin is None:
                assumptions.append(
                    f"Arama bölgesi {preferences.search_area} olarak çözümlendi; başlangıç durağı ayrıca belirlenmedi."
                )

        unique_queries = list(dict.fromkeys(queries))
        if not unique_queries:
            unique_queries = (
                list(dict.fromkeys(preferences.preferred_categories))[:target_count]
                or ["İstanbul gezilecek yerler"]
            )
            assumptions.append("Ayrı mekân sorgusu üretilmediği için genel İstanbul mekân araması yapıldı.")
        if preferences.required_categories:
            unique_queries = [q for q in unique_queries if not categories_for(q) or matches_category_preference(preferences.required_categories, categories_for(q))]
            if not unique_queries:
                unique_queries = list(preferences.required_categories)
        elif preferences.preferred_categories:
            for preferred_kind in categories_for(" ".join(preferences.preferred_categories)):
                canonical_term = CANONICAL_QUERY_TERMS.get(preferred_kind)
                if not canonical_term:
                    continue
                if any(categories_for(query) == [preferred_kind] for query in unique_queries):
                    continue
                if any(_normalized_name(canonical_term) in _normalized_name(query) for query in unique_queries):
                    continue
                unique_queries.append(canonical_term)
        fallback_queries = []
        if preferences.search_area:
            for fallback_query in FALLBACK_SEARCH_QUERIES:
                if any('kultur' in normalize(c) for c in preferences.preferred_categories) and not matches_category_preference(preferences.preferred_categories, categories_for(fallback_query)):
                    continue
                if preferences.required_categories and not matches_category_preference(preferences.required_categories, categories_for(fallback_query)):
                    continue
                if any(
                    _normalized_name(fallback_query) in _normalized_name(query)
                    for query in unique_queries
                ):
                    continue
                unique_queries.append(fallback_query)
                fallback_queries.append(fallback_query)
        endpoints = [place for place in (origin_place, destination_place) if place is not None]
        selected: list[tuple[str, PlaceCandidate]] = []
        shortfall_reasons: list[str] = []
        search_focus = search_area_center or origin
        near = search_focus.model_dump(mode="json") if search_focus else None
        searched_queries: set[str] = set()
        attempted_alternatives: set[str] = set()
        last_search_query: str | None = None
        selector_enabled = callable(getattr(type(self.interpreter), "select_tool", None))
        llm_decisions = 0
        if not selector_enabled:
            tools.state.trace.selector_status = "fallback"
            tools.state.trace.selector_fallback_reason = "selector_unavailable"

        async def record_selection(
            query: str,
            candidate: PlaceCandidate,
            selection_reason: str,
            base_selection: list[tuple[str, PlaceCandidate]],
        ) -> bool:
            if not _allowed_candidate(candidate, preferences):
                return False
            if preferences.search_area and (search_area_anchor is None or not within_scope(candidate, preferences.search_area, search_area_anchor)):
                return False
            projected_minutes = None
            if preferences.max_total_minutes is not None:
                projected_minutes = await _projected_total_minutes(
                    tools, [*base_selection, (query, candidate)], origin,
                    destination_place, profile,
                )
                if projected_minutes is None:
                    tools.state.trace.budget_rejections.append(BudgetRejectionTrace(
                        place_id=candidate.place_id,
                        max_total_minutes=preferences.max_total_minutes,
                        reason=(
                            "estimate_limit"
                            if tools.state.budget_route_estimates >= MAX_BUDGET_ROUTE_ESTIMATES
                            else "route_unavailable"
                        ),
                    ))
                    return False
                if projected_minutes > preferences.max_total_minutes:
                    tools.state.trace.budget_rejections.append(BudgetRejectionTrace(
                        place_id=candidate.place_id,
                        max_total_minutes=preferences.max_total_minutes,
                        projected_total_minutes=projected_minutes,
                        reason="duration_exceeded",
                    ))
                    return False
            tools.state.trace.selections.append(CandidateSelectionTrace(
                place_id=candidate.place_id,
                preference_match=_preferred_candidate(candidate, preferences),
                selection_reason=selection_reason,
                projected_total_minutes=projected_minutes,
            ))
            return True

        async def add_candidate(
            query: str, candidate: PlaceCandidate, selection_reason: str,
        ) -> bool:
            if len(selected) >= target_count:
                return False
            if len(selected) == target_count - 1 and any(q not in searched_queries for q in unique_queries):
                wanted = categories_for(" ".join(preferences.preferred_categories))
                uncovered = [kind for kind in wanted if not any(matches_category_preference([kind], p.categories) for _, p in [*selected, (query, candidate)])]
                if len(wanted) > 1 and uncovered:
                    return False
            if not await record_selection(query, candidate, selection_reason, selected):
                return False
            selected.append((query, candidate))
            return True

        while tools.state.agent_steps < MAX_AGENT_STEPS:
            if preferences.max_total_minutes is not None and tools.state.budget_route_estimates >= MAX_BUDGET_ROUTE_ESTIMATES and len(selected) < target_count:
                shortfall_reasons.append("Rota tahmini sınırına ulaşıldı; doğrulanamayan ek duraklarla süre bütçesi aşılmadı.")
                break
            fallback_action = _next_search_action(
                unique_queries, searched_queries, attempted_alternatives,
                tools.state.candidates, selected, endpoints, preferences,
                tools.available, last_search_query,
            )
            if fallback_action is None:
                break

            pending_queries = [
                query for query in unique_queries if query not in searched_queries
            ]
            alternative_queries = []
            if "find_alternatives" in tools.available:
                for candidate_query in unique_queries:
                    if candidate_query in attempted_alternatives:
                        continue
                    pool = tools.state.candidates.get(candidate_query, [])
                    has_new_candidate = any(
                        _allowed_candidate(candidate, preferences)
                        and _unique_candidate(candidate, selected, endpoints)
                        for candidate in pool
                    )
                    current = next(
                        (place for name, place in selected if name == candidate_query),
                        None,
                    )
                    preference_mismatch = bool(
                        candidate_query == last_search_query
                        and current is not None
                        and preferences.preferred_categories
                        and not _preferred_candidate(current, preferences)
                    )
                    if not pending_queries or has_new_candidate or preference_mismatch:
                        alternative_queries.append(candidate_query)

            allowed_tool_names = []
            if pending_queries and "search_places" in tools.available:
                allowed_tool_names.append("search_places")
            if alternative_queries:
                allowed_tool_names.append("find_alternatives")

            # The observation, not a fixed tool order, determines whether another
            # search is useful. Reuse sufficient, still-unselected real candidates.
            wanted = categories_for(" ".join(preferences.preferred_categories))
            uncovered = [kind for kind in wanted if not any(matches_category_preference([kind], p.categories) for _, p in selected)]
            sufficient_pool = None
            for candidate_query in alternative_queries:
                fresh = [p for p in tools.state.candidates.get(candidate_query, []) if _allowed_candidate(p, preferences) and _unique_candidate(p, selected, endpoints)]
                if len(fresh) >= target_count - len(selected) and all(any(matches_category_preference([kind], p.categories) for p in fresh) for kind in uncovered):
                    sufficient_pool = candidate_query
                    break
            if sufficient_pool is not None:
                allowed_tool_names = [name for name in allowed_tool_names if name != "search_places"]
                fallback_action = ("find_alternatives", sufficient_pool)
            tool_name, query = fallback_action
            tool_arguments: dict | None = None
            if selector_enabled and llm_decisions < MAX_AGENT_LLM_DECISIONS and allowed_tool_names:
                llm_decisions += 1
                agent_state: dict[str, object] = {
                    "query_options": [{"query_id": f"q{i}", "query": q} for i, q in enumerate(pending_queries)],
                    "alternative_options": [{"query_id": f"a{i}", "query": q} for i, q in enumerate(alternative_queries)],
                    "target_stop_count": target_count,
                    "selected_stop_count": len(selected),
                    "remaining_stop_count": target_count - len(selected),
                    "budget_rejections": [item.model_dump(mode="json") for item in tools.state.trace.budget_rejections[-8:]],
                    "reuse_sufficient_pool": sufficient_pool,
                    "selected_stops": [
                        {
                            "query": selected_query,
                            "place_id": candidate.place_id,
                            "name": candidate.name,
                            "categories": candidate.categories,
                        }
                        for selected_query, candidate in selected
                    ],
                    "pending_search_queries": pending_queries,
                    "searched_queries": [
                        item for item in unique_queries if item in searched_queries
                    ],
                    "attempted_alternatives": [
                        item for item in unique_queries if item in attempted_alternatives
                    ],
                    "available_alternative_queries": alternative_queries,
                    "alternative_excluded_place_ids": {
                        item: _alternative_excluded_id(
                            item, tools.state.candidates, selected,
                        )
                        for item in alternative_queries
                    },
                    "candidate_pools": {
                        candidate_query: [
                            {
                                "place_id": candidate.place_id,
                                "name": candidate.name,
                                "categories": candidate.categories,
                            }
                            for candidate in pool[:10]
                        ]
                        for candidate_query, pool in tools.state.candidates.items()
                    },
                    "previous_tool_calls": [
                        call.model_dump(mode="json") for call in tools.state.calls[-8:]
                    ],
                    "previous_tool_results": tools.state.observations[-8:],
                }
                try:
                    decision = await self.interpreter.select_tool(
                        request, intent, agent_state, tools.discovered, allowed_tool_names,
                    )
                except LLMError as error:
                    logger.warning("LLM MCP selection failed; using planner fallback: code=%s", error.code)
                    tools.state.trace.selector_status = "fallback"
                    tools.state.trace.selector_fallback_reason = error.code
                    tools.state.last_error = (
                        f"Dil modeli araç seçimi kullanılamadı ({error.code}); "
                        "kalan aramalar güvenli Planner kurallarıyla yürütüldü."
                    )
                    selector_enabled = False
                else:
                    try:
                        if not isinstance(decision, AgentToolDecision):
                            raise ValueError("invalid_decision_type")
                        tools.state.agent_decisions.append(decision)
                        tools.state.trace.decisions.append(AgentDecisionTrace(
                            tool_name=decision.tool_name if decision.tool_name in tools.available else ("unrecognized_tool" if decision.tool_name else None),
                            reason=_safe_trace_text(decision.reason, max_length=240),
                            done=decision.done,
                        ))
                        tools.state.trace.selector_status = "active"
                        if decision.done:
                            tools.state.trace.selector_status = "done"
                            break
                        if (
                            decision.tool_name not in allowed_tool_names
                            or decision.tool_name not in tools.available
                        ):
                            raise ValueError("tool_not_allowed")

                        if decision.tool_name == "search_places":
                            arguments = AgentSearchArguments.model_validate(decision.arguments)
                            options = {f"q{i}": q for i, q in enumerate(pending_queries)}
                            resolved = options.get(arguments.query_id) if arguments.query_id else next((q for q in pending_queries if normalize(q) == normalize(arguments.query or "")), None)
                            arguments.query = resolved
                            if arguments.query not in pending_queries:
                                raise ValueError("search_query_not_allowed")
                            if arguments.near is not None and arguments.near != search_focus:
                                raise ValueError("search_center_not_allowed")
                            query = arguments.query
                            tool_name = decision.tool_name
                            search_query = query
                            if (
                                preferences.search_area
                                and _normalized_name(preferences.search_area)
                                not in _normalized_name(query)
                            ):
                                search_query = f"{preferences.search_area} {query}"
                            tool_arguments = {
                                "query": search_query,
                                "limit": arguments.limit,
                                **({"near": near} if near else {}),
                            }
                        elif decision.tool_name == "find_alternatives":
                            arguments = AgentAlternativeArguments.model_validate(decision.arguments)
                            options = {f"a{i}": q for i, q in enumerate(alternative_queries)}
                            arguments.query = options.get(arguments.query_id) if arguments.query_id else next((q for q in alternative_queries if normalize(q) == normalize(arguments.query or "")), None)
                            if arguments.query not in alternative_queries:
                                raise ValueError("alternative_query_not_allowed")
                            expected_excluded_id = _alternative_excluded_id(
                                arguments.query, tools.state.candidates, selected,
                            )
                            if arguments.excluded_place_id is not None and arguments.excluded_place_id != expected_excluded_id:
                                raise ValueError("excluded_place_not_allowed")
                            if arguments.near is not None and arguments.near != search_focus:
                                raise ValueError("alternative_center_not_allowed")
                            query = arguments.query
                            tool_name = decision.tool_name
                            alternative_query = query
                            if (
                                preferences.search_area
                                and _normalized_name(preferences.search_area)
                                not in _normalized_name(query)
                            ):
                                alternative_query = f"{preferences.search_area} {query}"
                            tool_arguments = {
                                "query": alternative_query,
                                "excluded_place_id": expected_excluded_id,
                                "limit": arguments.limit,
                                **({"near": near} if near else {}),
                            }
                        else:
                            raise ValueError("unknown_tool")
                    except (ValidationError, ValueError) as error:
                        logger.warning("LLM MCP selection rejected; using planner fallback")
                        tools.state.trace.selector_status = "fallback"
                        tools.state.trace.selector_fallback_reason = (
                            "invalid_tool_arguments"
                            if isinstance(error, ValidationError)
                            else str(error)
                            if str(error) in {
                                "invalid_decision_type", "tool_not_allowed",
                                "search_query_not_allowed", "search_center_not_allowed",
                                "alternative_query_not_allowed", "excluded_place_not_allowed",
                                "alternative_center_not_allowed", "unknown_tool",
                            }
                            else "decision_rejected"
                        )
                        tools.state.last_error = (
                            "Dil modeli geçersiz bir MCP araç kararı verdi; "
                            "güvenli Planner kurallarına dönüldü."
                        )
                        if isinstance(error, ValidationError):
                            tools.state.trace.decisions[-1].validation_errors = [
                                (str(e['loc'][0]) if e['loc'] and e['loc'][0] in {'query','query_id','limit','near','search_area','excluded_place_id','excluded_place_ids'} else 'field') + ':' + e['type']
                                for e in error.errors(include_input=False, include_context=False)[:5]
                            ]
                        tools.state.trace.decisions[-1].status = "rejected"
                        tools.state.trace.decisions[-1].rejection_code = tools.state.trace.selector_fallback_reason
                        selector_enabled = False
                        tool_name, query = fallback_action
                        tool_arguments = None
            elif selector_enabled and llm_decisions >= MAX_AGENT_LLM_DECISIONS:
                selector_enabled = False
                tools.state.trace.selector_status = "fallback"
                tools.state.trace.selector_fallback_reason = "decision_limit"
                assumptions.append(
                    "LLM araç kararı sınırına ulaşıldı; kalan keşif adımları Planner kurallarıyla yürütüldü."
                )

            if tool_name == "search_places" and tool_arguments is None:
                search_query = query
                if (
                    preferences.search_area
                    and _normalized_name(preferences.search_area) not in _normalized_name(query)
                ):
                    search_query = f"{preferences.search_area} {query}"
                tool_arguments = {
                    "query": search_query, "limit": 10, **({"near": near} if near else {}),
                }
            elif tool_name == "find_alternatives" and tool_arguments is None:
                alternative_query = query
                if (
                    preferences.search_area
                    and _normalized_name(preferences.search_area) not in _normalized_name(query)
                ):
                    alternative_query = f"{preferences.search_area} {query}"
                tool_arguments = {
                    "query": alternative_query,
                    "excluded_place_id": _alternative_excluded_id(
                        query, tools.state.candidates, selected,
                    ),
                    "limit": 9,
                    **({"near": near} if near else {}),
                }

            if tool_arguments is not None and preferences.search_area:
                tool_arguments["search_area"] = preferences.search_area
            if tool_arguments is not None and preferences.max_total_minutes is not None and selected:
                # Keep the verified district, but search near the existing itinerary rather
                # than spending the route budget on candidates near a distant district centre.
                tool_arguments["near"] = selected[-1][1].coordinate.model_dump(mode="json")
            if tool_arguments is not None and tool_name == "find_alternatives":
                tool_arguments["excluded_place_ids"] = [p.place_id for _, p in selected]
            tools.state.agent_steps += 1

            if tool_name == "search_places":
                searched_queries.add(query)
                if query in fallback_queries:
                    note = "İlk aramalarda yeterli doğrulanmış durak bulunamadığı için ek kategori aramaları yapıldı."
                    if note not in assumptions:
                        assumptions.append(note)
                search_query = query
                if (
                    preferences.search_area
                    and _normalized_name(preferences.search_area) not in _normalized_name(query)
                ):
                    search_query = f"{preferences.search_area} {query}"
                try:
                    found = await tools.call(
                        tool_name,
                        tool_arguments or {"query": search_query, "limit": 10},
                        PlaceMatches,
                    )
                except ToolUnavailable as error:
                    tools.state.trace.searches.append(SearchTrace(
                        tool_name="search_places",
                        query=_safe_trace_text(search_query),
                        candidate_count=0,
                        eligible_candidate_count=0,
                        status="failed",
                    ))
                    if not selected:
                        raise
                    tools.state.last_error = str(error)
                    shortfall_reasons.append(f"'{query}' araması tamamlanamadı; mevcut adaylar korunuyor.")
                    break
                if found.osm_metadata_status == "unavailable":
                    note = "OpenStreetMap ayrıntı servisine ulaşılamadı; mekân türü ve çalışma saatleri doğrulanamayabilir."
                    if note not in assumptions:
                        assumptions.append(note)
                candidates = [
                    candidate for candidate in found.candidates
                    if not any(_same_place(candidate, endpoint) for endpoint in endpoints)
                    and (
                        not preferences.search_area
                        or (
                            search_area_center is not None
                            and _matches_search_area(candidate, preferences.search_area, search_area_center, search_area_anchor)
                        )
                    )
                ]
                if preferences.search_area and len(candidates) < len(found.candidates):
                    shortfall_reasons.append(
                        f"'{query}' aramasındaki bazı adaylar {preferences.search_area} bölgesinin dışında kaldı."
                    )
                previous_ids = {p.place_id for pool in tools.state.candidates.values() for p in pool}
                if not candidates or {p.place_id for p in candidates} <= previous_ids:
                    attempted_alternatives.add(query)
                tools.state.candidates[query] = candidates
                eligible = [candidate for candidate in candidates if _allowed_candidate(candidate, preferences)]
                tools.state.trace.searches.append(SearchTrace(
                    tool_name="search_places",
                    query=_safe_trace_text(search_query),
                    candidate_count=len(found.candidates),
                    eligible_candidate_count=len(eligible),
                    status="succeeded",
                ))
                available = [
                    candidate for candidate in eligible
                    if _unique_candidate(candidate, selected, endpoints)
                ]
                if available:
                    available.sort(key=lambda item: not _preferred_candidate(item, preferences))
                    chosen = None
                    for candidate in available:
                        matched = _preferred_candidate(candidate, preferences)
                        reason = "preferred_search_result" if matched else "first_eligible"
                        if await add_candidate(query, candidate, reason):
                            chosen = candidate
                            break
                    if (
                        chosen is not None
                        and preferences.preferred_categories
                        and not _preferred_candidate(chosen, preferences)
                    ):
                        note = "Kategori tercihleri yumuşak tercih olarak ele alındı; bazı duraklar farklı kategorilerde olabilir."
                        if note not in assumptions:
                            assumptions.append(note)
                elif candidates and not eligible:
                    shortfall_reasons.append(
                        f"'{query}' aramasındaki mekânların ziyaret yeri türü doğrulanamadı veya gezi durağı niteliğinde değildi."
                    )
                else:
                    shortfall_reasons.append(
                        f"'{query}' aramasında başlangıç/bitiş noktası dışında yeni bir mekân bulunamadı."
                    )
                last_search_query = query
                continue

            attempted_alternatives.add(query)
            pool = tools.state.candidates.get(query, [])
            try:
                alternatives = await tools.call(
                    tool_name,
                    tool_arguments or {
                        "query": query,
                        "excluded_place_id": _alternative_excluded_id(
                            query, tools.state.candidates, selected,
                        ),
                        "limit": 9,
                    },
                    AlternativeMatches,
                )
            except ToolUnavailable as error:
                tools.state.trace.searches.append(SearchTrace(
                    tool_name="find_alternatives",
                    query=_safe_trace_text(alternative_query),
                    candidate_count=0,
                    eligible_candidate_count=0,
                    status="failed",
                ))
                tools.state.last_error = str(error)
                shortfall_reasons.append(f"'{query}' için alternatif mekân araması tamamlanamadı.")
                break
            if alternatives.osm_metadata_status == "unavailable":
                note = "OpenStreetMap ayrıntı servisine ulaşılamadı; alternatif mekân türleri doğrulanamayabilir."
                if note not in assumptions:
                    assumptions.append(note)
            for candidate in alternatives.candidates:
                if (
                    not any(_same_place(candidate, endpoint) for endpoint in endpoints)
                    and not any(_same_place(candidate, item) for item in pool)
                    and (
                        not preferences.search_area
                        or (
                            search_area_center is not None
                            and _matches_search_area(candidate, preferences.search_area, search_area_center, search_area_anchor)
                        )
                    )
                ):
                    pool.append(candidate)
            tools.state.candidates[query] = pool
            available = [
                candidate for candidate in alternatives.candidates
                if _unique_candidate(candidate, selected, endpoints)
                and _allowed_candidate(candidate, preferences)
                and (
                    not preferences.search_area
                    or (
                        search_area_center is not None
                        and _matches_search_area(candidate, preferences.search_area, search_area_center, search_area_anchor)
                    )
                )
            ]
            tools.state.trace.searches.append(SearchTrace(
                tool_name="find_alternatives",
                query=_safe_trace_text(alternative_query),
                candidate_count=len(alternatives.candidates),
                eligible_candidate_count=len(available),
                status="succeeded",
            ))
            available.sort(key=lambda item: not _preferred_candidate(item, preferences))
            for candidate in available:
                if len(selected) >= target_count:
                    break
                matched = _preferred_candidate(candidate, preferences)
                if not await add_candidate(query, candidate, "alternative"):
                    continue
                if preferences.preferred_categories and not matched:
                    note = "Kategori tercihleri yumuşak tercih olarak ele alındı; bazı duraklar farklı kategorilerde olabilir."
                    if note not in assumptions:
                        assumptions.append(note)
            if not available:
                if alternatives.candidates and not any(
                    _allowed_candidate(candidate, preferences) for candidate in alternatives.candidates
                ):
                    shortfall_reasons.append(
                        f"'{query}' için bulunan alternatiflerin ziyaret yeri türü doğrulanamadı."
                    )
                else:
                    shortfall_reasons.append(
                        f"'{query}' aramasında ek, benzersiz bir durak bulunamadı."
                    )

        if tools.state.agent_steps >= MAX_AGENT_STEPS and len(selected) < target_count:
            shortfall_reasons.append(
                f"Planlama {MAX_AGENT_STEPS} araç karar adımı sınırına ulaştı."
            )

        end_coordinate = destination_place.coordinate if destination_place else None
        selected = _order_stops(selected, origin, end_coordinate)
        if not selected:
            if tools.state.trace.budget_rejections:
                shortfall_reasons.append("Süre bütçesi nedeniyle uygun adaylar plana eklenmedi.")
            shortfall_reasons.append("Güvenilir kaynaklardan ziyaret edilebilecek bir mekân adayı bulunamadı.")
            missing = target_count
            return PlanResult(
                kind="plan", status="failed", message="Uygun mekân adayı bulunamadı.",
                preferences=preferences, requested_stop_count=target_count,
                missing_stop_count=missing, shortfall_reasons=list(dict.fromkeys(shortfall_reasons)),
                start_point=origin_place,
                end_point=destination_place or (origin_place if preferences.return_to_start else None),
                assumptions=assumptions,
            )

        validation = None
        stops = []
        ending_route = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            tools.state.iterations = attempt
            stops, validation, ending_route = await self._assemble(
                tools, selected, start, origin, destination_place, profile, preferences,
            )
            if validation is None or attempt == MAX_ATTEMPTS:
                break
            failures = [finding for finding in validation.findings if finding.status == CheckStatus.FAILED]
            missing_route = next((
                index for index, stop in enumerate(stops, start=1)
                if (index > 1 or origin is not None) and stop.inbound_route is None
            ), None)
            needs_ending_route = bool(
                destination_place and selected
                and not _same_place(selected[-1][1], destination_place)
            )
            if missing_route is None and needs_ending_route and ending_route is None:
                missing_route = len(stops)
            if not failures and missing_route is None:
                break
            # A missing leg makes later arrival times provisional. Repair that
            # leg first; otherwise an hours/accessibility finding on a later
            # stop can cause the wrong candidate to be replaced.
            flagged = missing_route or next(
                (finding.stop_index for finding in failures if finding.stop_index),
                len(selected),
            )
            index = min(flagged - 1, len(selected) - 1)
            query, current = selected[index]
            remaining_selection = [
                item for position, item in enumerate(selected) if position != index
            ]
            remaining = [place for _, place in remaining_selection]
            pool = tools.state.candidates.setdefault(query, [])
            replacement_options = [
                item for item in pool
                if _allowed_candidate(item, preferences)
                and not any(_same_place(item, place) for place in [current, *remaining, *endpoints])
            ]
            replacement = None
            replacement_options.sort(
                key=lambda item: not _preferred_candidate(item, preferences),
            )
            for candidate in replacement_options:
                if await record_selection(
                    query, candidate, "alternative", remaining_selection,
                ):
                    replacement = candidate
                    break
            if replacement is None:
                try:
                    replacement_query = query
                    if (
                        preferences.search_area
                        and _normalized_name(preferences.search_area) not in _normalized_name(query)
                    ):
                        replacement_query = f"{preferences.search_area} {query}"
                    alternatives = await tools.call("find_alternatives", {
                        "query": replacement_query, "excluded_place_id": current.place_id,
                        "near": current.coordinate.model_dump(mode="json"), "limit": 9,
                        **({"search_area": preferences.search_area} if preferences.search_area else {}),
                        "excluded_place_ids": [p.place_id for _, p in selected],
                    }, AlternativeMatches)
                except ToolUnavailable as error:
                    tools.state.last_error = str(error)
                    break
                for candidate in alternatives.candidates:
                    if (
                        not any(_same_place(candidate, place) for place in pool)
                        and (
                            not preferences.search_area
                            or (
                                search_area_center is not None
                                and _matches_search_area(candidate, preferences.search_area, search_area_center, search_area_anchor)
                            )
                        )
                    ):
                        pool.append(candidate)
                for candidate in alternatives.candidates:
                    if (
                        _allowed_candidate(candidate, preferences)
                        and not any(_same_place(candidate, place) for place in [current, *remaining, *endpoints])
                        and (
                            not preferences.search_area
                            or (
                                search_area_center is not None
                                and _matches_search_area(candidate, preferences.search_area, search_area_center, search_area_anchor)
                            )
                        )
                        and await record_selection(
                            query, candidate, "alternative", remaining_selection,
                        )
                    ):
                        replacement = candidate
                        break
            if replacement is None:
                break
            selected[index] = query, replacement
            selected = _order_stops(selected, origin, end_coordinate)

        inbound_routes_complete = all(
            (index == 0 and origin is None) or stop.inbound_route is not None
            for index, stop in enumerate(stops)
        )
        ending_route_required = bool(
            destination_place and selected
            and not _same_place(selected[-1][1], destination_place)
        )
        complete_route = inbound_routes_complete and (
            not ending_route_required or ending_route is not None
        )
        complete_fees = all(
            stop.details.admission_fee.status == "known"
            and stop.details.admission_fee.value is not None
            and stop.details.admission_fee.value.currency == "TRY"
            for stop in stops
        )
        visit_defaults = any(stop.details.visit_minutes.value is None for stop in stops)
        if visit_defaults:
            assumptions.append(f"Bilinmeyen ziyaret süreleri için {DEFAULT_VISIT_MINUTES} dakika varsayıldı.")
        if not complete_route:
            assumptions.append("Eksik rota etapları zaman çizelgesine eklenemedi. İlgili varış saatleri geçicidir.")
        missing_stop_count = max(target_count - len(stops), 0)
        if missing_stop_count:
            if (
                tools.state.trace.budget_rejections
                and "Süre bütçesi nedeniyle uygun adaylar plana eklenmedi." not in shortfall_reasons
            ):
                shortfall_reasons.append("Süre bütçesi nedeniyle uygun adaylar plana eklenmedi.")
            shortfall_reasons.append(
                f"{missing_stop_count} ek uygun ve benzersiz durak bulunamadı; yalnızca doğrulanabilir mekân adayları gösteriliyor."
            )
        else:
            shortfall_reasons.clear()
        shortfall_reasons = list(dict.fromkeys(shortfall_reasons))
        ready = (
            validation is not None and validation.status == CheckStatus.PASSED
            and complete_route and missing_stop_count == 0
        )
        failed = validation is not None and validation.status == CheckStatus.FAILED
        if tools.state.last_error:
            assumptions.append(tools.state.last_error)
        if failed:
            status = "failed"
            message = "Kısıtları karşılayan bir plan bulunamadı. Mevcut mekân adayları gösteriliyor."
        elif ready:
            status = "ready"
            message = "Gezi planı hazır."
        elif missing_stop_count:
            status = "partial"
            message = f"İstenen bölgede {len(stops)}/{target_count} uygun durak bulundu. Bölge ve zorunlu kategori koşulları korunarak kısmi plan oluşturuldu."
        else:
            status = "partial"
            message = f"{len(stops)}/{target_count} duraklı taslak hazır. Açılış saatleri veya bazı koşullar doğrulanamadı."
        return PlanResult(
            kind="plan", status=status, preferences=preferences, requested_stop_count=target_count,
            missing_stop_count=missing_stop_count, shortfall_reasons=shortfall_reasons,
            start_point=origin_place or (stops[0].details.place if stops else None),
            end_point=destination_place or (stops[-1].details.place if stops else None),
            ending_route=ending_route, message=message, stops=stops, validation=validation,
            assumptions=assumptions,
            estimated_duration_minutes=ceil(validation.scheduled_minutes) if validation and complete_route else None,
            estimated_admission_try=validation.known_admission_try if validation and complete_fees else None,
        )

    async def _assemble(
        self, tools: Tools, selected: list[tuple[str, PlaceCandidate]], start: datetime,
        origin: Coordinate | None, destination: PlaceCandidate | None,
        profile: Profile, preferences: TripPreferences,
    ) -> tuple[list[ScheduledStop], ItineraryCheck | None, Route | None]:
        cursor = start
        previous: Coordinate | None = origin
        stops = []
        inputs = []
        for query, place in selected:
            details = tools.state.details.get(place.place_id)
            if details is None:
                try:
                    details = await tools.call(
                        "get_place_details", {
                            "place_id": place.place_id,
                            "lookup_query": query,
                            "candidate": place.model_dump(mode="json"),
                        }, PlaceDetails,
                    )
                except ToolUnavailable as error:
                    tools.state.last_error = str(error)
                    details = PlaceDetails(
                        place=place, category=Observation(), visit_minutes=Observation(),
                        opening_hours=Observation(), admission_fee=Observation(),
                        wheelchair_accessible=Observation(),
                    )
                tools.state.details[place.place_id] = details

            route = None
            if previous is not None:
                route = await _route_between(tools, profile, previous, place.coordinate)

            cursor += timedelta(seconds=route.duration_seconds if route else 0)
            minutes = details.visit_minutes.value or DEFAULT_VISIT_MINUTES
            departure = cursor + timedelta(minutes=minutes)
            stops.append(ScheduledStop(details=details, arrival=cursor, departure=departure, visit_minutes=minutes, inbound_route=route))
            inputs.append(ItineraryStop(
                place_id=place.place_id, arrival=cursor, visit_minutes=minutes,
                inbound_travel_seconds=route.duration_seconds if route else None,
                opening_hours=details.opening_hours.value if details.opening_hours.status == "known" else None,
                admission_fee=details.admission_fee.value if details.admission_fee.status == "known" else None,
                category=details.category.value if details.category.status == "known" else None,
                wheelchair_accessible=(
                    details.wheelchair_accessible.value
                    if details.wheelchair_accessible.status == "known" else None
                ),
            ).model_dump(mode="json"))
            cursor = departure
            previous = place.coordinate

        ending_route = None
        ending_travel_seconds = None
        if destination is not None and selected and previous is not None and not _same_place(selected[-1][1], destination):
            ending_route = await _route_between(
                tools, profile, previous, destination.coordinate,
            )
            if ending_route is not None:
                ending_travel_seconds = ending_route.duration_seconds

        expected_routes_complete = all(
            (index == 0 and origin is None) or stop.inbound_route is not None
            for index, stop in enumerate(stops)
        )
        ending_route_required = bool(
            destination and selected and not _same_place(selected[-1][1], destination)
        )
        try:
            validation = await tools.call("validate_itinerary", {
                "stops": inputs,
                "preferences": preferences.model_dump(mode="json", exclude={
                    "start_location", "end_location", "return_to_start", "target_stop_count",
                }),
                "route_profile": profile if (
                    expected_routes_complete and (len(stops) > 1 or origin is not None or ending_route_required)
                    and (not ending_route_required or ending_route is not None)
                ) else None,
                "ending_travel_seconds": ending_travel_seconds,
            }, ItineraryCheck)
        except ToolUnavailable as error:
            tools.state.last_error = str(error)
            validation = None
        return stops, validation, ending_route
