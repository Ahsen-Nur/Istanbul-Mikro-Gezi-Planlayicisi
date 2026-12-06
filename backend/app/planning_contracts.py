from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .travel.contracts import (
    Coordinate,
    ItineraryCheck,
    Limit,
    Money,
    PlaceId,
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
    end_location: Query | None = None
    search_area: Query | None = None
    return_to_start: bool = False
    target_stop_count: Annotated[int, Field(ge=3, le=8)] = 5

    @model_validator(mode="after")
    def validate_route_endpoints(self) -> "TripPreferences":
        if self.return_to_start and not self.start_location:
            raise ValueError("Başlangıç noktasına dönmek için başlangıç konumu belirtilmelidir.")
        if self.return_to_start and self.end_location:
            raise ValueError("Bitiş konumu ile başlangıç noktasına dönüş aynı anda seçilemez.")
        return self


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
    queries: Annotated[list[Query], Field(max_length=8)] = Field(default_factory=list)
    preferences: TripPreferences = Field(default_factory=TripPreferences)


class AgentToolDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str | None = None
    arguments: dict[str, object] = Field(default_factory=dict)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
    done: bool

    @model_validator(mode="after")
    def validate_action(self) -> "AgentToolDecision":
        if self.done and (self.tool_name is not None or self.arguments):
            raise ValueError("Tamamlanan agent kararı araç ve argüman içeremez.")
        if not self.done and not self.tool_name:
            raise ValueError("Devam eden agent kararı bir araç seçmelidir.")
        return self


class AgentSearchArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Query
    limit: Limit = 10
    near: Coordinate | None = None


class AgentAlternativeArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Query
    excluded_place_id: PlaceId
    limit: Annotated[int, Field(ge=1, le=9)] = 9
    near: Coordinate | None = None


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
    requested_stop_count: Annotated[int, Field(ge=3, le=8)] | None = None
    missing_stop_count: Annotated[int, Field(ge=0)] = 0
    shortfall_reasons: list[str] = Field(default_factory=list)
    start_point: PlaceCandidate | None = None
    end_point: PlaceCandidate | None = None
    ending_route: Route | None = None
    clarification_field: Literal["start_location", "end_location", "search_area"] | None = None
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
