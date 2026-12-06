from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app.travel.catalog import place_details
from app.travel.contracts import ItineraryStop, PlaceCandidate, Preferences
from app.travel.validation import validate


def stop(arrival: str, **changes) -> ItineraryStop:
    data = {
        "place_id": "test-place",
        "arrival": arrival,
        "visit_minutes": 30,
        "opening_hours": [{"weekday": 4, "opens": "22:00", "closes": "02:00"}],
        "admission_fee": {"amount": "50.00", "currency": "TRY"},
        "category": "museum",
        "wheelchair_accessible": True,
    }
    return ItineraryStop.model_validate(data | changes)


class ItineraryTest(TestCase):
    def test_overnight_hours_and_known_preferences(self):
        result = validate(
            [stop("2026-12-05T00:00:00+03:00", inbound_travel_seconds=600)],
            Preferences(max_total_minutes=40, max_admission_try=Decimal("50.00"),
                        preferred_categories=["Museum"], wheelchair_required=True),
            "wheelchair",
        )
        self.assertEqual(result.status, "passed")
        self.assertEqual(result.scheduled_minutes, 40)
        self.assertEqual(result.known_admission_try, Decimal("50.00"))

    def test_duration_schedule_budget_and_accessibility_constraints(self):
        result = validate(
            [
                stop("2026-12-05T00:00:00+03:00"),
                stop("2026-12-05T00:35:00+03:00", inbound_travel_seconds=900,
                     opening_hours=[], wheelchair_accessible=False),
            ],
            Preferences(max_total_minutes=60, max_admission_try=Decimal("75.00"),
                        wheelchair_required=True, latest_end=datetime(2026, 12, 4, 22, tzinfo=UTC)),
            "foot-walking",
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(
            {issue.code for issue in result.findings},
            {"travel_time", "closed", "accessibility", "duration", "budget", "transport", "time_window"},
        )

    def test_missing_values_and_foreign_fee_stay_unknown(self):
        result = validate(
            [stop("2026-12-05T00:00:00+03:00", opening_hours=None, category=None,
                  admission_fee={"amount": 1, "currency": "EUR"})],
            Preferences(max_admission_try=Decimal("10.00"), preferred_categories=["park"]),
            None,
        )
        self.assertEqual(result.status, "unknown")
        self.assertEqual(
            {issue.code for issue in result.findings},
            {"hours_unknown", "category_unknown", "budget_unknown"},
        )

    def test_full_day_hours_and_soft_category_preference(self):
        result = validate(
            [stop(
                "2026-12-05T10:00:00+03:00",
                opening_hours=[{
                    "weekday": 5, "opens": "00:00", "closes": "00:00", "full_day": True,
                }],
            )],
            Preferences(preferred_categories=["park"]),
            None,
        )
        self.assertEqual(result.status, "passed")
        self.assertEqual(
            {finding.code for finding in result.findings}, {"category_preference"}
        )

    def test_turkish_category_preference_matches_verified_category(self):
        result = validate(
            [stop(
                "2026-12-04T10:00:00+03:00",
                opening_hours=[{"weekday": 4, "opens": "09:00", "closes": "18:00"}],
            )],
            Preferences(preferred_categories=["Müze"]),
            None,
        )
        self.assertEqual(result.status, "passed")
        self.assertNotIn(
            "category_preference", {finding.code for finding in result.findings}
        )

    def test_visit_cannot_continue_after_closing(self):
        result = validate([stop("2026-12-05T01:45:00+03:00")], Preferences(), None)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.findings[0].code, "closed")

    def test_terminal_route_is_included_in_duration_and_end_time(self):
        result = validate(
            [stop("2026-12-05T00:00:00+03:00")],
            Preferences(
                max_total_minutes=44,
                latest_end=datetime.fromisoformat("2026-12-05T00:40:00+03:00"),
            ),
            None,
            ending_travel_seconds=900,
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.scheduled_minutes, 45)
        self.assertEqual({finding.code for finding in result.findings}, {"duration", "time_window"})


class CatalogTest(TestCase):
    def test_catalog_values_require_independent_source_and_verification(self):
        stamp = datetime(2026, 12, 4, tzinfo=UTC)
        candidate = PlaceCandidate.model_validate({
            "place_id": "test-place", "name": "Test", "coordinate": {"longitude": 29, "latitude": 41},
            "source": {"provider": "heigit-pelias", "url": "https://example.test", "attribution": "test",
                       "retrieved_at": stamp},
        })
        record = SimpleNamespace(
            opening_hours=[{"weekday": 4, "opens": "09:00", "closes": "18:00"}],
            opening_hours_source="https://example.test/hours", opening_hours_verified_at=stamp,
            admission_fee={"amount": "0.00", "currency": "TRY"},
            admission_fee_source="https://example.test/fee", admission_fee_verified_at=None,
            source_url=None, verified_at=None,
        )
        with patch("app.travel.catalog.Session") as session:
            session.return_value.__enter__.return_value.scalar.return_value = record
            result = place_details(candidate, engine=session)
        self.assertEqual(result.opening_hours.status, "known")
        self.assertEqual(result.opening_hours.verified_at, stamp)
        self.assertEqual(result.opening_hours.value[0].opens.hour, 9)
        self.assertEqual(result.admission_fee.status, "unknown")
        self.assertEqual(result.visit_minutes.status, "unknown")

    def test_old_verified_value_is_stale_and_accessibility_without_proof_is_unknown(self):
        old = datetime(2025, 1, 1, tzinfo=UTC)
        candidate = PlaceCandidate.model_validate({
            "place_id": "old-place", "name": "Old", "coordinate": {"longitude": 29, "latitude": 41},
            "source": {"provider": "heigit-pelias", "url": "https://example.test", "attribution": "test",
                       "retrieved_at": old},
        })
        record = SimpleNamespace(
            opening_hours=[{"weekday": 4, "opens": "09:00", "closes": "18:00"}],
            opening_hours_source="https://example.test/hours", opening_hours_verified_at=old,
            admission_fee=None, admission_fee_source=None, admission_fee_verified_at=None,
            source_url=None, verified_at=None, wheelchair_accessible=True,
            wheelchair_accessible_source=None, wheelchair_accessible_verified_at=None,
        )
        with patch("app.travel.catalog.Session") as session:
            session.return_value.__enter__.return_value.scalar.return_value = record
            result = place_details(candidate, engine=session)
        self.assertEqual(result.opening_hours.status, "stale")
        self.assertEqual(result.wheelchair_accessible.status, "unknown")
        self.assertIsNone(result.wheelchair_accessible.value)
