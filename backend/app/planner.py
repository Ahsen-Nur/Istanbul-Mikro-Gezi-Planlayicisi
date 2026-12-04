import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from math import ceil
from time import monotonic
from typing import TypeVar

from mcp import ClientSession
from pydantic import BaseModel, ValidationError

from .mcp_client import mcp_session
from .planning_contracts import (
    Intent,
    PlanRequest,
    PlanResult,
    ScheduledStop,
    ToolCallSummary,
    TripPreferences,
)
from .planning_llm import Interpreter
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

MAX_ATTEMPTS = 3
MAX_TOOL_CALLS = 25
DEFAULT_VISIT_MINUTES = 30
GREETING = {"selam", "merhaba", "hey", "hello", "hi", "selamlar", "iyi günler", "günaydın"}
Value = TypeVar("Value", bound=BaseModel)


@dataclass
class PlanningState:
    iterations: int = 0
    calls: list[ToolCallSummary] = field(default_factory=list)
    candidates: dict[str, list[PlaceCandidate]] = field(default_factory=dict)
    details: dict[str, PlaceDetails] = field(default_factory=dict)
    routes: dict[tuple, Route | None] = field(default_factory=dict)
    last_error: str | None = None


class ToolUnavailable(Exception):
    pass


class Tools:
    def __init__(self, session: ClientSession, available: set[str], state: PlanningState):
        self.session = session
        self.available = available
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
            summary = {
                "search_places": "Mekân araması tamamlandı.",
                "geocode_location": "Konum araması tamamlandı.",
                "get_place_details": "Mekân ayrıntıları ve bilgi durumları alındı.",
                "get_route": "Tahmini rota alındı.",
                "validate_itinerary": "Plan kısıtları kontrol edildi.",
                "find_alternatives": "Alternatif aday araması tamamlandı.",
            }[name]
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
        available = {tool.name for tool in (await session.list_tools()).tools}
    except Exception:  # noqa: BLE001 - SDK startup can raise a transport exception group.
        raise ToolUnavailable("MCP araç sunucusu açılamadı.") from None
    return Tools(session, available, state)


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
                return await self._plan(tools, preferences, intent.queries), state
        except (ToolUnavailable, TimeoutError) as error:
            message = str(error) if isinstance(error, ToolUnavailable) else "Planlama zaman sınırına ulaştı."
            state.last_error = message
            return PlanResult(kind="plan", status="failed", message=message, preferences=preferences), state

    async def _plan(self, tools: Tools, preferences: TripPreferences, queries: list[str]) -> PlanResult:
        assumptions = ["Rota ve ziyaret süreleri tahminidir. Giriş ücreti toplamına ulaşım ve yemek dâhil değildir."]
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

        origin = None
        if preferences.start_location:
            results = await tools.call("geocode_location", {"query": preferences.start_location}, PlaceMatches)
            term = preferences.start_location.casefold()
            exact = [
                candidate for candidate in results.candidates
                if term in (candidate.name.casefold(), (candidate.address_label or "").casefold())
            ]
            choices = exact or results.candidates
            if len(choices) != 1:
                return PlanResult(kind="clarification", message="Başlangıç noktasını daha açık yazar mısın?", candidates=results.candidates)
            origin = choices[0].coordinate
        else:
            assumptions.append("Gezi ilk durakta başlar.")
        if not queries:
            queries = ["Sultanahmet Meydanı", "Gülhane Parkı"]
            assumptions.append("Mekân tercihi verilmediği için Tarihî Yarımada adayları arandı.")

        selected: list[tuple[str, PlaceCandidate]] = []
        used: set[str] = set()
        for query in dict.fromkeys(queries):
            found = await tools.call("search_places", {"query": query, "limit": 5}, PlaceMatches)
            tools.state.candidates[query] = found.candidates
            candidate = next((item for item in found.candidates if item.place_id not in used), None)
            if candidate is None:
                assumptions.append(f"Eşleşen ayrı bir durak bulunamadı: {query}.")
                continue
            selected.append((query, candidate))
            used.add(candidate.place_id)
        if not selected:
            return PlanResult(kind="plan", status="failed", message="Uygun mekân adayı bulunamadı.", preferences=preferences)

        validation = None
        stops = []
        for attempt in range(1, MAX_ATTEMPTS + 1):
            tools.state.iterations = attempt
            stops, validation = await self._assemble(tools, selected, start, origin, profile, preferences)
            if validation is None or attempt == MAX_ATTEMPTS:
                break
            failures = [finding for finding in validation.findings if finding.status == CheckStatus.FAILED]
            missing_route = next((
                index for index, stop in enumerate(stops, start=1)
                if (index > 1 or origin is not None) and stop.inbound_route is None
            ), None)
            if not failures and missing_route is None:
                break
            flagged = next(
                (finding.stop_index for finding in failures if finding.stop_index),
                missing_route or len(selected),
            )
            index = min(flagged - 1, len(selected) - 1)
            query, current = selected[index]
            try:
                alternatives = await tools.call("find_alternatives", {
                    "query": query, "excluded_place_id": current.place_id,
                    "near": current.coordinate.model_dump(mode="json"),
                }, AlternativeMatches)
            except ToolUnavailable as error:
                tools.state.last_error = str(error)
                break
            tools.state.candidates[query].extend(alternatives.candidates)
            replacement = next((item for item in alternatives.candidates if item.place_id not in used), None)
            if replacement is None:
                break
            used.add(replacement.place_id)
            selected[index] = query, replacement

        if validation is not None and validation.status == CheckStatus.FAILED:
            return PlanResult(
                kind="plan", status="failed", validation=validation, preferences=preferences,
                message="Kısıtları karşılayan bir plan bulunamadı. " + (tools.state.last_error or ""),
                assumptions=assumptions,
            )

        complete_route = all(
            (index == 0 and origin is None) or stop.inbound_route is not None
            for index, stop in enumerate(stops)
        )
        complete_fees = all(
            stop.details.admission_fee.value is not None and stop.details.admission_fee.value.currency == "TRY"
            for stop in stops
        )
        visit_defaults = any(stop.details.visit_minutes.value is None for stop in stops)
        if visit_defaults:
            assumptions.append(f"Bilinmeyen ziyaret süreleri için {DEFAULT_VISIT_MINUTES} dakika varsayıldı.")
        if not complete_route:
            assumptions.append("Eksik rota etapları zaman çizelgesine eklenemedi. İlgili varış saatleri geçicidir.")
        ready = (
            validation is not None and validation.status == CheckStatus.PASSED
            and complete_route and len(selected) == len(set(queries))
        )
        if tools.state.last_error:
            assumptions.append(tools.state.last_error)
        return PlanResult(
            kind="plan", status="ready" if ready else "partial", preferences=preferences,
            message="Gezi planı hazır." if ready else "Bir taslak hazır. Eksik veya doğrulanamayan koşulları kontrol et.",
            stops=stops, validation=validation, assumptions=assumptions,
            estimated_duration_minutes=ceil(validation.scheduled_minutes) if validation and complete_route else None,
            estimated_admission_try=validation.known_admission_try if validation and complete_fees else None,
        )

    async def _assemble(
        self, tools: Tools, selected: list[tuple[str, PlaceCandidate]], start: datetime,
        origin: Coordinate | None, profile: Profile, preferences: TripPreferences,
    ) -> tuple[list[ScheduledStop], ItineraryCheck | None]:
        cursor = start
        previous: Coordinate | None = origin
        stops = []
        inputs = []
        missing_leg = False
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
                missing_leg |= route is None

            cursor += timedelta(seconds=route.duration_seconds if route else 0)
            minutes = details.visit_minutes.value or DEFAULT_VISIT_MINUTES
            departure = cursor + timedelta(minutes=minutes)
            stops.append(ScheduledStop(details=details, arrival=cursor, departure=departure, visit_minutes=minutes, inbound_route=route))
            inputs.append(ItineraryStop(
                place_id=place.place_id, arrival=cursor, visit_minutes=minutes,
                inbound_travel_seconds=route.duration_seconds if route else None,
                opening_hours=None if missing_leg else details.opening_hours.value,
                admission_fee=details.admission_fee.value, category=details.category.value,
            ).model_dump(mode="json"))
            cursor = departure
            previous = place.coordinate

        try:
            validation = await tools.call("validate_itinerary", {
                "stops": inputs,
                "preferences": preferences.model_dump(mode="json", exclude={"start_location"}),
                "route_profile": profile if not missing_leg and (len(stops) > 1 or origin is not None) else None,
            }, ItineraryCheck)
        except ToolUnavailable as error:
            tools.state.last_error = str(error)
            validation = None
        return stops, validation
