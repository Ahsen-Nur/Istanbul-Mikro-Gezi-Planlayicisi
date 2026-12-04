from datetime import datetime
from typing import TypeVar

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.models import Place

from .contracts import (
    AdmissionFee,
    Minutes,
    Observation,
    OpeningWindow,
    PlaceCandidate,
    PlaceDetails,
)

Hours = TypeAdapter(list[OpeningWindow])
Fee = TypeAdapter(AdmissionFee)
VISIT_ESTIMATES = {"park": 30, "museum": 60}
Value = TypeVar("Value")


def _verified(
    adapter: TypeAdapter[Value], raw: object, source: str | None, verified_at: datetime | None
) -> Observation[Value]:
    if raw is not None and source and verified_at is not None and verified_at.utcoffset() is not None:
        try:
            return Observation[Value](
                status="known", value=adapter.validate_python(raw),
                source=source, verified_at=verified_at, note=None,
            )
        except ValidationError:
            return Observation[Value](note="Kayıt biçimi doğrulanamadı.")
    return Observation[Value]()


def place_details(candidate: PlaceCandidate, engine: Engine | None) -> PlaceDetails:
    category = Observation[str]()
    if candidate.categories:
        category = Observation[str](
            status="known", value=candidate.categories[0],
            source=candidate.source.url, note="Pelias tarafından bildirilen kategori.",
        )

    details = PlaceDetails(
        place=candidate, category=category, visit_minutes=Observation(),
        opening_hours=Observation(), admission_fee=Observation(),
    )
    if engine is not None:
        with Session(engine) as session:
            record = session.scalar(select(Place).where(
                Place.source == candidate.source.provider, Place.external_id == candidate.place_id
            ))
        if record is not None:
            details.opening_hours = _verified(
                Hours, record.opening_hours, record.opening_hours_source, record.opening_hours_verified_at
            )
            details.admission_fee = _verified(
                Fee, record.admission_fee, record.admission_fee_source, record.admission_fee_verified_at
            )
            if record.source_url and record.verified_at is not None and record.verified_at.utcoffset() is not None:
                details.category = Observation[str](
                    status="known", value=record.category, source=record.source_url,
                    verified_at=record.verified_at, note=None,
                )
    if details.category.value:
        estimate = VISIT_ESTIMATES.get(details.category.value.casefold())
        if estimate is not None:
            details.visit_minutes = Observation[Minutes](
                status="estimated", value=estimate, source="planner_category_default",
                note="Kategoriye göre planlama varsayımı.",
            )
    return details
