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
    AgentSearchArguments,
    AgentToolDecision,
    Intent,
    PlanRequest,
    PlanResult,
    ScheduledStop,
    ToolCallSummary,
    TripPreferences,
)
from .planning_llm import Interpreter, LLMError
from .travel.catalog import place_details
from .travel.contracts import (
    AlternativeMatches,
    CheckStatus,
    Coordinate,
    ItineraryCheck,
    ItineraryStop,
    PlaceCandidate,
    PlaceDetails,
    PlaceMatches,
    Profile,
    Route,
)
from .travel.validation import ISTANBUL
from .travel.osm import is_visit_worthy, matches_category_preference

MAX_ATTEMPTS = 3
MAX_TOOL_CALLS = 50
MAX_AGENT_STEPS = 16
MAX_AGENT_LLM_DECISIONS = 3
DEFAULT_VISIT_MINUTES = 30
SEARCH_AREA_RADIUS_METERS = 8_000
ISTANBUL_SEARCH_RADIUS_METERS = 45_000
FALLBACK_SEARCH_QUERIES = ("bahçe", "sanat galerisi", "cami", "manzara noktası", "anıt")
GREETING = {"selam", "merhaba", "hey", "hello", "hi", "selamlar", "iyi günler", "günaydın"}
Value = TypeVar("Value", bound=BaseModel)
logger = logging.getLogger(__name__)


@dataclass
class PlanningState:
    iterations: int = 0
    agent_steps: int = 0
    agent_decisions: list[AgentToolDecision] = field(default_factory=list)
    observations: list[dict[str, object]] = field(default_factory=list)
    calls: list[ToolCallSummary] = field(default_factory=list)
    candidates: dict[str, list[PlaceCandidate]] = field(default_factory=dict)
    details: dict[str, PlaceDetails] = field(default_factory=dict)
    routes: dict[tuple, Route | None] = field(default_factory=dict)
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
            summary = {
                "search_places": "Mekân araması tamamlandı.",
                "geocode_location": "Konum araması tamamlandı.",
                "get_place_details": "Mekân ayrıntıları ve bilgi durumları alındı.",
                "get_route": "Tahmini rota alındı.",
                "validate_itinerary": "Plan kısıtları kontrol edildi.",
                "find_alternatives": "Alternatif aday araması tamamlandı.",
            }[name]
            if (
                getattr(result, "osm_metadata_status", None) == "unavailable"
                and name in {"search_places", "find_alternatives"}
            ):
                summary = "Adaylar bulundu; OpenStreetMap ayrıntıları alınamadı."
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
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return re.sub(r"[\W_]+", "", "".join(char for char in decomposed if not unicodedata.combining(char)))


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
    return (
        ISTANBUL_SEARCH_RADIUS_METERS
        if _normalized_name(search_area) in {"istanbul", "istanbulili", "istanbulprovince"}
        else SEARCH_AREA_RADIUS_METERS
    )


def _matches_search_area(
    candidate: PlaceCandidate, search_area: str, center: Coordinate,
) -> bool:
    radius = _search_area_radius(search_area)
    return _distance_m(candidate.coordinate, center) <= radius


def _same_place(first: PlaceCandidate, second: PlaceCandidate) -> bool:
    return first.place_id == second.place_id or (
        _normalized_name(first.name) == _normalized_name(second.name)
        and _distance_m(first.coordinate, second.coordinate) <= 25
    )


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
            is_visit_worthy(candidate)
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


class Planner:
    def __init__(self, interpreter: Interpreter):
        self.interpreter = interpreter

    async def run(
        self, request: PlanRequest, previous: PlanResult | None = None, feedback: str | None = None,
    ) -> tuple[PlanResult, PlanningState]:
        state = PlanningState()
        if previous is None and request.message.lower().strip(" .!?👋") in GREETING:
            return PlanResult(kind="answer", message="Merhaba! İstanbul’da nasıl bir gezi yapmak istersin?"), state

        intent = await self.interpreter.interpret(request, previous, feedback)
        if intent.action == "answer" and previous is None:
            return PlanResult(kind="answer", message=intent.reply or "İstanbul gezileri hakkında yardımcı olabilirim."), state
        if intent.action == "clarify":
            return PlanResult(kind="clarification", message=intent.reply or "Gezi için hangi bölgede başlamak istersin?"), state

        try:
            preferences = _preferences(intent, request, previous)
        except ValidationError:
            return PlanResult(kind="clarification", message="Gezi için başlangıç ve bitiş saatini netleştirir misin?"), state

        try:
            async with asyncio.timeout(90), planning_tools(state) as tools:
                if previous is None and intent.action in {"search", "geocode"}:
                    name = "search_places" if intent.action == "search" else "geocode_location"
                    found = await tools.call(name, {"query": (intent.queries or [request.message[:200]])[0]}, PlaceMatches)
                    message = "Konum adayları bulundu." if found.candidates else "Eşleşen konum bulunamadı."
                    return PlanResult(kind="locations", message=message, candidates=found.candidates), state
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
            choices = exact or results.candidates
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
            choices = exact or results.candidates
            if len(choices) != 1:
                return PlanResult(
                    kind="clarification", clarification_field="end_location",
                    message="Bitiş noktasını daha açık yazar mısın?", candidates=results.candidates,
                )
            destination_place = choices[0]
        elif preferences.return_to_start:
            destination_place = origin_place

        search_area_center = None
        if preferences.search_area:
            results = await tools.call(
                "geocode_location", {"query": preferences.search_area, "limit": 5}, PlaceMatches,
            )
            area_term = _normalized_name(preferences.search_area)
            exact_names = [
                candidate for candidate in results.candidates
                if _normalized_name(candidate.name) == area_term
            ]
            matching_labels = [
                candidate for candidate in results.candidates
                if area_term in _normalized_name(candidate.name)
                or area_term in _normalized_name(candidate.address_label or "")
            ]
            choices = exact_names or matching_labels
            if len(choices) != 1:
                return PlanResult(
                    kind="clarification",
                    clarification_field="search_area",
                    message="Belirttiğin gezi bölgesini netleştirebilir misin?",
                    candidates=results.candidates,
                )
            search_area_center = choices[0].coordinate
            assumptions.append(
                f"'{preferences.search_area}' çevresindeki adaylar yaklaşık "
                f"{_search_area_radius(preferences.search_area) // 1000} km yarıçapla sınırlandı; "
                "bu idari sınır doğrulaması değildir."
            )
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
        fallback_queries = []
        if preferences.search_area:
            for fallback_query in FALLBACK_SEARCH_QUERIES:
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
        while tools.state.agent_steps < MAX_AGENT_STEPS:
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
                        is_visit_worthy(candidate)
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

            tool_name, query = fallback_action
            tool_arguments: dict | None = None
            if selector_enabled and llm_decisions < MAX_AGENT_LLM_DECISIONS and allowed_tool_names:
                llm_decisions += 1
                agent_state: dict[str, object] = {
                    "target_stop_count": target_count,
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
                        if decision.done:
                            break
                        if (
                            decision.tool_name not in allowed_tool_names
                            or decision.tool_name not in tools.available
                        ):
                            raise ValueError("tool_not_allowed")

                        if decision.tool_name == "search_places":
                            arguments = AgentSearchArguments.model_validate(decision.arguments)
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
                            if arguments.query not in alternative_queries:
                                raise ValueError("alternative_query_not_allowed")
                            expected_excluded_id = _alternative_excluded_id(
                                arguments.query, tools.state.candidates, selected,
                            )
                            if arguments.excluded_place_id != expected_excluded_id:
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
                    except (ValidationError, ValueError):
                        logger.warning("LLM MCP selection rejected; using planner fallback")
                        tools.state.last_error = (
                            "Dil modeli geçersiz bir MCP araç kararı verdi; "
                            "güvenli Planner kurallarına dönüldü."
                        )
                        selector_enabled = False
                        tool_name, query = fallback_action
                        tool_arguments = None
            elif selector_enabled and llm_decisions >= MAX_AGENT_LLM_DECISIONS:
                selector_enabled = False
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
                            and _matches_search_area(candidate, preferences.search_area, search_area_center)
                        )
                    )
                ]
                if preferences.search_area and len(candidates) < len(found.candidates):
                    shortfall_reasons.append(
                        f"'{query}' aramasındaki bazı adaylar {preferences.search_area} bölgesinin dışında kaldı."
                    )
                tools.state.candidates[query] = candidates
                eligible = [candidate for candidate in candidates if is_visit_worthy(candidate)]
                available = [
                    candidate for candidate in eligible
                    if _unique_candidate(candidate, selected, endpoints)
                ]
                if available:
                    candidate = next(
                        (item for item in available if _preferred_candidate(item, preferences)),
                        None,
                    )
                    chosen = candidate or available[0]
                    selected.append((query, chosen))
                    if preferences.preferred_categories and not _preferred_candidate(chosen, preferences):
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
                            and _matches_search_area(candidate, preferences.search_area, search_area_center)
                        )
                    )
                ):
                    pool.append(candidate)
            tools.state.candidates[query] = pool
            available = [
                candidate for candidate in alternatives.candidates
                if _unique_candidate(candidate, selected, endpoints)
                and is_visit_worthy(candidate)
                and (
                    not preferences.search_area
                    or (
                        search_area_center is not None
                        and _matches_search_area(candidate, preferences.search_area, search_area_center)
                    )
                )
            ]
            available.sort(key=lambda item: not _preferred_candidate(item, preferences))
            for candidate in available:
                if len(selected) >= target_count:
                    break
                selected.append((query, candidate))
                if preferences.preferred_categories and not _preferred_candidate(candidate, preferences):
                    note = "Kategori tercihleri yumuşak tercih olarak ele alındı; bazı duraklar farklı kategorilerde olabilir."
                    if note not in assumptions:
                        assumptions.append(note)
            if not available:
                if alternatives.candidates and not any(
                    is_visit_worthy(candidate) for candidate in alternatives.candidates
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
            remaining = [place for position, (_, place) in enumerate(selected) if position != index]
            pool = tools.state.candidates.setdefault(query, [])
            replacement_options = [
                item for item in pool
                if is_visit_worthy(item)
                and not any(_same_place(item, place) for place in [current, *remaining, *endpoints])
            ]
            replacement = next(
                (item for item in replacement_options if _preferred_candidate(item, preferences)),
                replacement_options[0] if replacement_options else None,
            )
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
                                and _matches_search_area(candidate, preferences.search_area, search_area_center)
                            )
                        )
                    ):
                        pool.append(candidate)
                replacement = next((
                    item for item in alternatives.candidates
                    if is_visit_worthy(item)
                    and not any(_same_place(item, place) for place in [current, *remaining, *endpoints])
                    and (
                        not preferences.search_area
                        or (
                            search_area_center is not None
                            and _matches_search_area(item, preferences.search_area, search_area_center)
                        )
                    )
                ), None)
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
            message = f"{len(stops)} / {target_count} hedef durak bulundu. Eksik duraklar uydurulmadı."
        else:
            status = "partial"
            message = "Bir taslak hazır. Eksik veya doğrulanamayan koşulları kontrol et."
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
                        "get_place_details", {"place_id": place.place_id, "lookup_query": query}, PlaceDetails,
                    )
                except ToolUnavailable as error:
                    tools.state.last_error = str(error)
                    details = place_details(place, None)
                tools.state.details[place.place_id] = details

            route = None
            if previous is not None:
                key = (profile, previous.longitude, previous.latitude, place.coordinate.longitude, place.coordinate.latitude)
                if key not in tools.state.routes:
                    try:
                        tools.state.routes[key] = await tools.call("get_route", {
                            "profile": profile,
                            "coordinates": [previous.model_dump(mode="json"), place.coordinate.model_dump(mode="json")],
                        }, Route)
                    except ToolUnavailable as error:
                        tools.state.last_error = str(error)
                        tools.state.routes[key] = None
                route = tools.state.routes[key]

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
            key = (
                profile, previous.longitude, previous.latitude,
                destination.coordinate.longitude, destination.coordinate.latitude,
            )
            if key not in tools.state.routes:
                try:
                    tools.state.routes[key] = await tools.call("get_route", {
                        "profile": profile,
                        "coordinates": [
                            previous.model_dump(mode="json"),
                            destination.coordinate.model_dump(mode="json"),
                        ],
                    }, Route)
                except ToolUnavailable as error:
                    tools.state.last_error = str(error)
                    tools.state.routes[key] = None
            ending_route = tools.state.routes[key]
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
