from datetime import UTC, datetime
from functools import lru_cache
from uuid import UUID

from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .config import Settings
from .models import AgentRun, Place, Plan, PlanStop, ToolCall
from .planner import PlanningState
from .planning_contracts import (
    AgentRunTrace,
    AgentRunTraceResponse,
    PlanResult,
    ToolCallsResponse,
    ToolCallSummary,
    TripPreferences,
)
from .travel.contracts import PlaceCandidate


@lru_cache(maxsize=1)
def get_repository():
    engine = create_engine(
        Settings().database_url, pool_pre_ping=True, hide_parameters=True,
        connect_args={"connect_timeout": 3, "options": "-c statement_timeout=5000"},
    )
    return PlanRepository(engine)


def dispose_repository() -> None:
    if get_repository.cache_info().currsize:
        get_repository().engine.dispose()
        get_repository.cache_clear()


class PlanRepository:
    def __init__(self, engine):
        self.engine = engine

    def load(self, plan_id: UUID) -> tuple[str, PlanResult] | None:
        with Session(self.engine) as session:
            row = session.get(Plan, plan_id)
            if row is None:
                return None
            if row.result is not None:
                result = PlanResult.model_validate(row.result)
                result.parent_plan_id = row.parent_plan_id
            else:
                # Rows created before snapshots still expose their stored request and totals.
                try:
                    preferences = TripPreferences.model_validate(row.preferences or {})
                except ValueError:
                    preferences = None
                result = PlanResult(
                    kind="plan", plan_id=row.id, parent_plan_id=row.parent_plan_id,
                    status="partial" if row.status == "pending" else row.status,
                    message="Bu planın ayrıntılı sonuç kaydı bulunmuyor.",
                    estimated_duration_minutes=row.estimated_duration_minutes,
                    estimated_admission_try=row.estimated_cost if row.currency == "TRY" else None,
                    preferences=preferences,
                )
            return row.request_text, result

    @staticmethod
    def _place_id(session: Session, place: PlaceCandidate) -> UUID:
        statement = insert(Place).values(
            source=place.source.provider,
            external_id=place.place_id,
            name=place.name[:255],
            category=(place.categories or ["unknown"])[0][:100],
            latitude=place.coordinate.latitude,
            longitude=place.coordinate.longitude,
            address=place.address_label,
            source_url=place.source.url,
        )
        # Preserve independently verified catalog fields, including the category source.
        place_id = session.scalar(statement.on_conflict_do_nothing(
            constraint="uq_places_source_external_id",
        ).returning(Place.id))
        if place_id is not None:
            return place_id
        return session.execute(select(Place.id).where(
            Place.source == place.source.provider, Place.external_id == place.place_id,
        )).scalar_one()

    def save(
        self, request_text: str, result: PlanResult, state: PlanningState,
        started_at: datetime, parent_id: UUID | None = None,
    ) -> PlanResult:
        state.trace.plan_status = result.status
        state.trace.goal_met = result.status == "ready" if result.kind == "plan" else None
        with Session(self.engine) as session, session.begin():
            row = Plan(
                request_text=request_text, parent_plan_id=parent_id,
                preferences=result.preferences.model_dump(mode="json") if result.preferences else None,
                status=result.status or "ready",
                estimated_duration_minutes=result.estimated_duration_minutes,
                estimated_cost=result.estimated_admission_try,
                currency="TRY" if result.estimated_admission_try is not None else None,
            )
            session.add(row)
            session.flush()
            run = AgentRun(
                plan_id=row.id, status="failed" if result.status == "failed" else "succeeded",
                started_at=started_at, finished_at=datetime.now(UTC),
                iteration_count=state.iterations + state.agent_steps,
                error_code="planning_failed" if result.status == "failed" else None,
                error_summary=state.last_error,
                agent_trace=state.trace.model_dump(mode="json"),
            )
            session.add(run)
            session.flush()
            saved = result.model_copy(update={"plan_id": row.id, "run_id": run.id, "parent_plan_id": parent_id})
            row.result = saved.model_dump(mode="json", exclude_unset=False)
            for position, stop in enumerate(saved.stops, start=1):
                session.add(PlanStop(
                    plan_id=row.id, position=position,
                    place_id=self._place_id(session, stop.details.place),
                    arrive_at=stop.arrival, depart_at=stop.departure, visit_duration_minutes=stop.visit_minutes,
                    inbound_route_summary=stop.inbound_route.model_dump(mode="json", exclude={"geometry"}) if stop.inbound_route else None,
                ))
            for call in state.calls:
                session.add(ToolCall(agent_run_id=run.id, **call.model_dump()))
        return saved

    def calls(self, run_id: UUID) -> ToolCallsResponse | None:
        with Session(self.engine) as session:
            if session.get(AgentRun, run_id) is None:
                return None
            rows = session.scalars(select(ToolCall).where(
                ToolCall.agent_run_id == run_id,
                ToolCall.status.in_(("succeeded", "failed")),
                ToolCall.duration_ms.is_not(None),
                ToolCall.result_summary.is_not(None),
            ).order_by(ToolCall.started_at, ToolCall.id))
            return ToolCallsResponse(
                run_id=run_id, tool_calls=[ToolCallSummary.model_validate(row) for row in rows],
            )

    def run_trace(self, run_id: UUID) -> AgentRunTraceResponse | None:
        with Session(self.engine) as session:
            run = session.get(AgentRun, run_id)
            if run is None:
                return None
            rows = session.scalars(select(ToolCall).where(
                ToolCall.agent_run_id == run_id,
                ToolCall.status.in_(("succeeded", "failed")),
                ToolCall.duration_ms.is_not(None),
                ToolCall.result_summary.is_not(None),
            ).order_by(ToolCall.started_at, ToolCall.id))
            return AgentRunTraceResponse(
                run_id=run.id,
                status=run.status,
                trace=AgentRunTrace.model_validate(run.agent_trace or {}),
                tool_calls=[ToolCallSummary.model_validate(row) for row in rows],
            )
