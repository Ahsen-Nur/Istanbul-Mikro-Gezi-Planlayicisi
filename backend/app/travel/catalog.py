from datetime import datetime, timedelta
from decimal import Decimal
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
from .osm import fetched_at, object_url, osm_observations

Hours = TypeAdapter(list[OpeningWindow])
Fee = TypeAdapter(AdmissionFee)
Accessibility = TypeAdapter(bool)
CATALOG_MAX_AGE = timedelta(days=180)
VISIT_ESTIMATES = {"park": 30, "museum": 60}
Value = TypeVar("Value")


def estimated_visit_minutes(category: str | None) -> int | None:
    if category is None:
        return None
    normalized = category.casefold().rsplit("=", 1)[-1].replace("_", " ")
    return VISIT_ESTIMATES.get(normalized)


def _verified(
    adapter: TypeAdapter[Value], raw: object, source: str | None, verified_at: datetime | None
) -> Observation[Value]:
    if raw is not None and source and verified_at is not None and verified_at.utcoffset() is not None:
        try:
            value = adapter.validate_python(raw)
            stale = datetime.now(verified_at.tzinfo) - verified_at > CATALOG_MAX_AGE
            return Observation[Value](
                status="stale" if stale else "known", value=value,
                source=source, verified_at=verified_at,
                note="Kaydın doğrulama zamanı eski; yeniden doğrulanmalı." if stale else None,
            )
        except ValidationError:
            return Observation[Value](note="Kayıt biçimi doğrulanamadı.")
    return Observation[Value]()


def place_details(
    candidate: PlaceCandidate,
    engine: Engine | None,
    *,
    osm_tags: dict[str, str] | None = None,
    osm_metadata_status: str = "not_requested",
) -> PlaceDetails:
    category = Observation[str]()
    if candidate.categories:
        category = Observation[str](
            value=candidate.categories[0],
            source=candidate.source.url, note="Pelias tarafından bildirilen kategori.",
        )

    osm_category, osm_hours, osm_fee = osm_observations(osm_tags)
    osm_source = object_url(candidate.place_id)
    retrieved_at = fetched_at()
    if osm_source and osm_category:
        category = Observation[str](
            status="known", value=osm_category, source=osm_source,
            verified_at=retrieved_at, note=None,
        )

    details = PlaceDetails(
        place=candidate, category=category, visit_minutes=Observation(),
        opening_hours=Observation(), admission_fee=Observation(), wheelchair_accessible=Observation(),
    )
    if osm_source and osm_hours:
        details.opening_hours = Observation[list[OpeningWindow]](
            status="known", value=osm_hours, source=osm_source,
            verified_at=retrieved_at, note=None,
        )
    elif osm_tags and osm_tags.get("opening_hours"):
        details.opening_hours.note = (
            "OpenStreetMap çalışma saati verisi desteklenen biçimde çözümlenemedi."
        )
    elif osm_metadata_status == "unavailable":
        details.opening_hours.note = "OpenStreetMap çalışma saati verisine şu anda ulaşılamadı."
    elif osm_metadata_status == "available":
        details.opening_hours.note = "OpenStreetMap kaydında çalışma saati bulunmuyor."

    if osm_source and osm_fee:
        details.admission_fee = Observation[AdmissionFee](
            status="known",
            value=AdmissionFee(amount=Decimal(osm_fee[0]), currency=osm_fee[1]),
            source=osm_source, verified_at=retrieved_at, note=None,
        )
    elif osm_metadata_status == "unavailable":
        details.admission_fee.note = "OpenStreetMap giriş ücreti verisine şu anda ulaşılamadı."
    elif osm_metadata_status == "available":
        details.admission_fee.note = "OpenStreetMap kaydında doğrulanabilir giriş ücreti bulunmuyor."

    if osm_source and osm_tags:
        for attribute, tag in [("wifi", "internet_access"), ("power_outlets", "socket"), ("laptop_friendly", "laptop_friendly"), ("wheelchair_accessible", "wheelchair")]:
            raw = osm_tags.get(tag)
            value = True if raw in {"yes", "wlan"} else False if raw == "no" else None
            if value is not None:
                setattr(details, attribute, Observation[bool](status="known", value=value, source=osm_source, verified_at=retrieved_at, note="OSM kaynağı bildirimi; yerinde doğrulama değildir."))
    if engine is not None:
        with Session(engine) as session:
            record = session.scalar(select(Place).where(
                Place.source == candidate.source.provider, Place.external_id == candidate.place_id
            ))
        if record is not None:
            catalog_hours = _verified(
                Hours, record.opening_hours, record.opening_hours_source, record.opening_hours_verified_at
            )
            catalog_fee = _verified(
                Fee, record.admission_fee, record.admission_fee_source, record.admission_fee_verified_at
            )
            catalog_accessibility = _verified(
                Accessibility, getattr(record, "wheelchair_accessible", None),
                getattr(record, "wheelchair_accessible_source", None),
                getattr(record, "wheelchair_accessible_verified_at", None),
            )
            if catalog_hours.status in {"known", "stale"}:
                details.opening_hours = catalog_hours
            if catalog_fee.status in {"known", "stale"}:
                details.admission_fee = catalog_fee
            if catalog_accessibility.status in {"known", "stale"}:
                details.wheelchair_accessible = catalog_accessibility
            if record.source_url and record.verified_at is not None and record.verified_at.utcoffset() is not None:
                details.category = Observation[str](
                    status="known", value=record.category, source=record.source_url,
                    verified_at=record.verified_at, note=None,
                )
    if details.category.value:
        estimate = estimated_visit_minutes(details.category.value)
        if estimate is not None:
            details.visit_minutes = Observation[Minutes](
                status="estimated", value=estimate, source="planner_category_default",
                note="Kategoriye göre planlama varsayımı.",
            )
    return details
