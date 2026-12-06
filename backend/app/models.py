from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Place(Base):
    __tablename__ = "places"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_places_source_external_id"),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_places_latitude"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_places_longitude"),
        Index("ix_places_category", "category"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    source: Mapped[str] = mapped_column(String(100))
    external_id: Mapped[str] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    name: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(100))
    latitude: Mapped[float] = mapped_column(Double)
    longitude: Mapped[float] = mapped_column(Double)
    address: Mapped[str | None] = mapped_column(Text)

    opening_hours: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    opening_hours_source: Mapped[str | None] = mapped_column(Text)
    opening_hours_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    admission_fee: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    admission_fee_source: Mapped[str | None] = mapped_column(Text)
    admission_fee_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wheelchair_accessible: Mapped[bool | None] = mapped_column()
    wheelchair_accessible_source: Mapped[str | None] = mapped_column(Text)
    wheelchair_accessible_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Plan(Base):
    __tablename__ = "plans"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'ready', 'partial', 'failed')",
            name="ck_plans_status",
        ),
        CheckConstraint(
            "estimated_duration_minutes >= 0", name="ck_plans_estimated_duration"
        ),
        CheckConstraint("estimated_cost >= 0", name="ck_plans_estimated_cost"),
        CheckConstraint(
            "(estimated_cost IS NULL) = (currency IS NULL)", name="ck_plans_cost_currency"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    parent_plan_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("plans.id", name="fk_plans_parent_plan_id", ondelete="SET NULL"),
        index=True,
    )
    result: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    request_text: Mapped[str] = mapped_column(Text)
    preferences: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    status: Mapped[str] = mapped_column(String(24), server_default="pending")
    estimated_duration_minutes: Mapped[int | None]
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PlanStop(Base):
    __tablename__ = "plan_stops"
    __table_args__ = (
        UniqueConstraint("plan_id", "position", name="uq_plan_stops_plan_position"),
        CheckConstraint("position > 0", name="ck_plan_stops_position"),
        CheckConstraint("visit_duration_minutes >= 0", name="ck_plan_stops_visit_duration"),
        CheckConstraint(
            "depart_at >= arrive_at", name="ck_plan_stops_schedule_order"
        ),
        Index("ix_plan_stops_place_id", "place_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"))
    place_id: Mapped[UUID] = mapped_column(ForeignKey("places.id", ondelete="RESTRICT"))
    position: Mapped[int]
    arrive_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    depart_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    visit_duration_minutes: Mapped[int]
    inbound_route_summary: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'cancelled')",
            name="ck_agent_runs_status",
        ),
        CheckConstraint("iteration_count >= 0", name="ck_agent_runs_iteration_count"),
        CheckConstraint("finished_at >= started_at", name="ck_agent_runs_time_order"),
        Index("ix_agent_runs_plan_started", "plan_id", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(24), server_default="running")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_summary: Mapped[str | None] = mapped_column(String(500))
    iteration_count: Mapped[int] = mapped_column(server_default="0")
    agent_trace: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'cancelled')",
            name="ck_tool_calls_status",
        ),
        CheckConstraint("duration_ms >= 0", name="ck_tool_calls_duration"),
        Index("ix_tool_calls_run_started", "agent_run_id", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    agent_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE")
    )
    tool_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(24), server_default="running")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    duration_ms: Mapped[int | None]
    result_summary: Mapped[str | None] = mapped_column(String(500))
