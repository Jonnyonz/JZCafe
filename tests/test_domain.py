from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.domain import Lot, allocate_fefo, line_total_cents, suggested_discount

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def lot(id_, qty, expires, received_day=1):
    return Lot(id=id_, quantity=Decimal(qty), expires_on=expires, received_at=T0.replace(day=received_day))


def test_fefo_consumes_the_earliest_expiring_lot_first():
    lots = [
        lot(1, "500", date(2026, 3, 1)),
        lot(2, "1000", date(2026, 1, 15)),
        lot(3, "200", None),
    ]
    allocations, shortfall = allocate_fefo(lots, Decimal("300"))
    assert allocations == [(2, Decimal("300"))]
    assert shortfall == 0


def test_fefo_spans_lots_when_one_is_not_enough():
    lots = [lot(1, "40", date(2026, 1, 5)), lot(2, "100", date(2026, 2, 5))]
    allocations, shortfall = allocate_fefo(lots, Decimal("60"))
    assert allocations == [(1, Decimal("40")), (2, Decimal("20"))]
    assert shortfall == 0


def test_fefo_lots_without_expiry_go_last():
    lots = [lot(1, "10", None), lot(2, "10", date(2030, 1, 1))]
    allocations, _ = allocate_fefo(lots, Decimal("5"))
    assert allocations == [(2, Decimal("5"))]


def test_fefo_breaks_ties_by_arrival_order():
    lots = [lot(1, "10", date(2026, 2, 1), received_day=5), lot(2, "10", date(2026, 2, 1), received_day=2)]
    allocations, _ = allocate_fefo(lots, Decimal("3"))
    assert allocations == [(2, Decimal("3"))]


def test_fefo_reports_shortfall_without_failing():
    lots = [lot(1, "10", None)]
    allocations, shortfall = allocate_fefo(lots, Decimal("25"))
    assert allocations == [(1, Decimal("10"))]
    assert shortfall == Decimal("15")


def test_fefo_skips_empty_lots_and_rejects_non_positive_need():
    lots = [lot(1, "0", date(2026, 1, 1)), lot(2, "5", None)]
    allocations, _ = allocate_fefo(lots, Decimal("2"))
    assert allocations == [(2, Decimal("2"))]
    with pytest.raises(ValueError):
        allocate_fefo(lots, Decimal("0"))


def test_line_total_uses_integer_cents_and_limits_quantity():
    assert line_total_cents(150000, 3) == 450000
    with pytest.raises(ValueError):
        line_total_cents(-1, 1)
    with pytest.raises(ValueError):
        line_total_cents(100, 0)
    with pytest.raises(ValueError):
        line_total_cents(100, 100)


def test_suggested_discount_grows_as_expiry_gets_closer():
    today = date(2026, 6, 10)
    tiers = [(7, 10), (0, 50), (3, 25), (1, 40)]
    assert suggested_discount(None, today, tiers) == 0
    assert suggested_discount(date(2026, 6, 10), today, []) == 0
    assert suggested_discount(date(2026, 6, 20), today, tiers) == 0
    assert suggested_discount(date(2026, 6, 16), today, tiers) == 10
    assert suggested_discount(date(2026, 6, 13), today, tiers) == 25
    assert suggested_discount(date(2026, 6, 11), today, tiers) == 40
    assert suggested_discount(date(2026, 6, 10), today, tiers) == 50
    assert suggested_discount(date(2026, 6, 1), today, tiers) == 50
