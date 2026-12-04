from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .travel.contracts import (
    ItineraryCheck,
    Money,
    PlaceCandidate,
    PlaceDetails,
    Preferences,
    Query,
    Route,
)

Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]


class TripPreferences(Preferences):
    model_config = ConfigDict(extra="forbid")

    start_location: Query | None = None


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: Message
    preferences: TripPreferences | None = None


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feedback: Message
    preferences: TripPreferences | None = None


class Intent(BaseModel):
    action: Literal["answer", "clarify", "search", "geocode", "plan"]
    reply: Annotated[str, Field(max_length=500)] = ""
    queries: Annotated[list[Query], Field(max_length=3)] = Field(default_factory=list)
    preferences: TripPreferences = Field(default_factory=TripPreferences)


class ScheduledStop(BaseModel):
    details: PlaceDetails
    arrival: datetime
    departure: datetime
    visit_minutes: int
    inbound_route: Route | None = None


class PlanResult(BaseModel):
    kind: Literal["answer", "clarification", "locations", "plan"]
    message: str
    plan_id: UUID | None = None
    parent_plan_id: UUID | None = None
    run_id: UUID | None = None
    status: Literal["ready", "partial", "failed"] | None = None
    preferences: TripPreferences | None = None
    candidates: list[PlaceCandidate] = Field(default_factory=list)
    stops: list[ScheduledStop] = Field(default_factory=list)
    validation: ItineraryCheck | None = None
    estimated_duration_minutes: int | None = None
    estimated_admission_try: Money | None = None
    assumptions: list[str] = Field(default_factory=list)


class ToolCallSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tool_name: str
    status: Literal["succeeded", "failed"]
    started_at: datetime
    duration_ms: int
    result_summary: str


class ToolCallsResponse(BaseModel):
    run_id: UUID
    tool_calls: list[ToolCallSummary]


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail
