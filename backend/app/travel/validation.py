from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from .contracts import (
    CheckStatus,
    Finding,
    ItineraryCheck,
    ItineraryStop,
    OpeningWindow,
    Preferences,
    Profile,
)
from .osm import matches_category_preference

ISTANBUL = ZoneInfo("Europe/Istanbul")
FAILED, UNKNOWN, PASSED = CheckStatus.FAILED, CheckStatus.UNKNOWN, CheckStatus.PASSED


def _covered(start: datetime, end: datetime, hours: list[OpeningWindow]) -> bool:
    first_day = start.astimezone(ISTANBUL).date()
    last_day = end.astimezone(ISTANBUL).date()
    intervals = []
    for offset in range(-1, (last_day - first_day).days + 1):
        day = first_day + timedelta(days=offset)
        for window in hours:
            if day.weekday() == window.weekday:
                opens = datetime.combine(day, window.opens, ISTANBUL)
                closes = (
                    opens + timedelta(days=1) if window.full_day
                    else datetime.combine(
                        day + timedelta(days=int(window.closes < window.opens)),
                        window.closes, ISTANBUL,
                    )
                )
                intervals.append((opens.astimezone(UTC), closes.astimezone(UTC)))

    covered_until = start
    for opens, closes in sorted(intervals):
        if opens > covered_until:
            break
        covered_until = max(covered_until, closes)
        if covered_until >= end:
            return True
    return False


def validate(
    stops: list[ItineraryStop], preferences: Preferences, route_profile: Profile | None,
    ending_travel_seconds: float | None = None,
) -> ItineraryCheck:
    findings: list[Finding] = []
    known_admission = Decimal(0)
    missing_fee = False
    preferred_categories = preferences.preferred_categories
    first_arrival = stops[0].arrival.astimezone(UTC)
    last_departure = first_arrival
    trip_end = first_arrival
    budget = preferences.max_admission_try

    for index, stop in enumerate(stops, start=1):
        arrival = stop.arrival.astimezone(UTC)
        departure = arrival + timedelta(minutes=stop.visit_minutes)
        if index > 1:
            if arrival < last_departure:
                findings.append(Finding(code="overlap", status=FAILED, message="Duraklar zaman bakımından çakışıyor.", stop_index=index))
            elif stop.inbound_travel_seconds is None:
                findings.append(Finding(code="travel_unknown", status=UNKNOWN, message="Durağa ulaşım süresi bilinmiyor.", stop_index=index))
            elif (arrival - last_departure).total_seconds() < stop.inbound_travel_seconds:
                findings.append(Finding(code="travel_time", status=FAILED, message="Duraklar arasında yeterli ulaşım süresi yok.", stop_index=index))
        last_departure = departure
        trip_end = max(trip_end, departure)

        if stop.opening_hours is None:
            findings.append(Finding(code="hours_unknown", status=UNKNOWN, message="Çalışma saatleri bilinmiyor.", stop_index=index))
        elif not _covered(arrival, departure, stop.opening_hours):
            findings.append(Finding(code="closed", status=FAILED, message="Ziyaretin tamamı çalışma saatleri içinde değil.", stop_index=index))

        if stop.admission_fee is not None and stop.admission_fee.currency == "TRY":
            known_admission += stop.admission_fee.amount
        else:
            missing_fee = True

        if preferred_categories and stop.category is None:
            findings.append(Finding(
                code="category_unknown", status=UNKNOWN,
                message="Durak için kategori tercihi doğrulanamadı.", stop_index=index,
            ))
        elif preferred_categories and not matches_category_preference(
            preferred_categories, [stop.category]
        ):
            findings.append(Finding(
                code="category_preference", status=PASSED,
                message="Durak doğrulanmış olsa da tercih edilen kategorilerle eşleşmiyor.", stop_index=index,
            ))
        if preferences.required_categories and not matches_category_preference(preferences.required_categories, [stop.category] if stop.category else []):
            findings.append(Finding(code="required_category", status=UNKNOWN if stop.category is None else FAILED,
                message="Zorunlu mekân kategorisi doğrulanamadı veya karşılanmadı.", stop_index=index))
        if preferences.wheelchair_required and stop.wheelchair_accessible is not True:
            status = UNKNOWN if stop.wheelchair_accessible is None else FAILED
            findings.append(Finding(code="accessibility", status=status, message="Durağın tekerlekli sandalye erişimi doğrulanamadı.", stop_index=index))

    initial_travel = stops[0].inbound_travel_seconds or 0
    ending_travel = ending_travel_seconds or 0
    trip_end += timedelta(seconds=ending_travel)
    scheduled_minutes = (
        (trip_end - first_arrival).total_seconds() + initial_travel
    ) / 60
    plan_start = first_arrival - timedelta(seconds=initial_travel)
    if (
        (preferences.earliest_start is not None and plan_start < preferences.earliest_start)
        or (preferences.latest_end is not None and trip_end > preferences.latest_end)
    ):
        findings.append(Finding(code="time_window", status=FAILED, message="Plan istenen saat aralığının dışında."))
    if preferences.max_total_minutes is not None and scheduled_minutes > preferences.max_total_minutes:
        findings.append(Finding(code="duration", status=FAILED, message="Plan toplam süre sınırını aşıyor."))
    if budget is not None:
        if known_admission > budget:
            findings.append(Finding(code="budget", status=FAILED, message="Bilinen giriş ücretleri bütçeyi aşıyor."))
        elif missing_fee:
            findings.append(Finding(code="budget_unknown", status=UNKNOWN, message="Eksik veya TRY dışındaki giriş ücretleri nedeniyle bütçe doğrulanamadı."))

    required_profile = preferences.transport_profile or ("wheelchair" if preferences.wheelchair_required else None)
    if required_profile is not None and required_profile != route_profile:
        status = UNKNOWN if route_profile is None else FAILED
        findings.append(Finding(code="transport", status=status, message="Rota profili ulaşım tercihini karşılamıyor veya bilinmiyor."))

    statuses = {finding.status for finding in findings}
    status = FAILED if FAILED in statuses else UNKNOWN if UNKNOWN in statuses else PASSED
    return ItineraryCheck(
        status=status, findings=findings, scheduled_minutes=scheduled_minutes,
        known_admission_try=known_admission,
    )
