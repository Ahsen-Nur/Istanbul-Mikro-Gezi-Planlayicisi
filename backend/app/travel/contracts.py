from datetime import datetime, time
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
PlaceId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Limit = Annotated[int, Field(ge=1, le=10)]
Minutes = Annotated[int, Field(ge=1, le=1440)]
Seconds = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Profile = Literal["foot-walking", "cycling-regular", "driving-car", "wheelchair"]


class Coordinate(BaseModel):
    longitude: Longitude
    latitude: Latitude


class Source(BaseModel):
    provider: str
    url: str
    attribution: str
    dataset: str | None = None
    retrieved_at: datetime


class PlaceCandidate(BaseModel):
    place_id: PlaceId
    name: str
    address_label: str | None = None
    coordinate: Coordinate
    categories: list[str] = Field(default_factory=list)
    region: str | None = None
    district: str | None = None
    geographic_level: str | None = None
    bounding_box: tuple[Longitude, Latitude, Longitude, Latitude] | None = None
    source: Source
    facts: "VenueFacts | None" = None


class PlaceMatches(BaseModel):
    candidates: list[PlaceCandidate]
    notices: list[str] = Field(default_factory=list)
    discovery_source: Literal["pelias", "overpass", "heigit-poi"] | None = None
    osm_metadata_status: Literal["not_requested", "available", "unavailable"] = "not_requested"


class AlternativeMatches(PlaceMatches):
    status: Literal["requires_validation"] = "requires_validation"


class OpeningWindow(BaseModel):
    weekday: Annotated[int, Field(ge=0, le=6, description="Pazartesi 0, Pazar 6.")]
    opens: time
    closes: time
    full_day: bool = False

    @model_validator(mode="after")
    def local_times(self) -> "OpeningWindow":
        if self.opens.tzinfo is not None or self.closes.tzinfo is not None:
            raise ValueError("Çalışma saatleri İstanbul yerel saati olmalıdır.")
        if self.full_day and (self.opens != time.min or self.closes != time.min):
            raise ValueError("Tam gün aralığı gece yarısından başlamalı ve bitmelidir.")
        if self.opens == self.closes and not self.full_day:
            raise ValueError("Açılış ve kapanış saati aynı olamaz.")
        return self


class AdmissionFee(BaseModel):
    amount: Money
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


Value = TypeVar("Value")


class Observation(BaseModel, Generic[Value]):
    status: Literal["known", "estimated", "unknown", "stale"] = "unknown"
    value: Value | None = None
    source: str | None = None
    verified_at: AwareDatetime | None = None
    note: str | None = "Bilinmiyor."


class VenueFacts(BaseModel):
    opening_hours: Observation[list[OpeningWindow]] = Field(default_factory=Observation)
    admission_fee: Observation[AdmissionFee] = Field(default_factory=Observation)
    wheelchair_accessible: Observation[bool] = Field(default_factory=Observation)
    wifi: Observation[bool] = Field(default_factory=Observation)
    power_outlets: Observation[bool] = Field(default_factory=Observation)
    laptop_friendly: Observation[bool] = Field(default_factory=Observation)


PlaceCandidate.model_rebuild()


class PlaceDetails(BaseModel):
    place: PlaceCandidate
    category: Observation[str]
    visit_minutes: Observation[Minutes]
    opening_hours: Observation[list[OpeningWindow]]
    admission_fee: Observation[AdmissionFee]
    wheelchair_accessible: Observation[bool]
    wifi: Observation[bool] = Field(default_factory=Observation)
    power_outlets: Observation[bool] = Field(default_factory=Observation)
    laptop_friendly: Observation[bool] = Field(default_factory=Observation)


class LineString(BaseModel):
    type: Literal["LineString"] = "LineString"
    coordinates: Annotated[list[tuple[Longitude, Latitude]], Field(min_length=2)]


class Route(BaseModel):
    profile: Profile
    distance_m: Seconds
    duration_seconds: Seconds
    geometry: LineString
    source: Source


class ItineraryStop(BaseModel):
    place_id: PlaceId
    arrival: AwareDatetime
    visit_minutes: Minutes
    inbound_travel_seconds: Seconds | None = None
    opening_hours: list[OpeningWindow] | None = None
    admission_fee: AdmissionFee | None = None
    category: str | None = None
    wheelchair_accessible: bool | None = None


class Preferences(BaseModel):
    max_total_minutes: Minutes | None = None
    max_admission_try: Money | None = None
    preferred_categories: Annotated[list[Query], Field(max_length=20)] = Field(default_factory=list)
    required_categories: Annotated[list[Query], Field(max_length=20)] = Field(default_factory=list)
    wheelchair_required: bool = False
    transport_profile: Profile | None = None
    earliest_start: AwareDatetime | None = None
    latest_end: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_time_window(self) -> "Preferences":
        if (
            self.earliest_start is not None
            and self.latest_end is not None
            and self.earliest_start >= self.latest_end
        ):
            raise ValueError("Gezi için en geç bitiş, en erken başlangıçtan sonra olmalıdır.")
        return self


class CheckStatus(StrEnum):
    FAILED = "failed"
    UNKNOWN = "unknown"
    PASSED = "passed"


class Finding(BaseModel):
    code: str
    status: CheckStatus
    message: str
    stop_index: int | None = None


class ItineraryCheck(BaseModel):
    status: CheckStatus
    findings: list[Finding]
    scheduled_minutes: float
    known_admission_try: Decimal
