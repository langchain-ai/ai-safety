from decimal import Decimal

import pytest

from billing.invoice import Line
from billing.usage import lines_from_usage, read_usage_csv, summarize


def test_one_line_per_record():
    records = [
        {"description": "API calls", "quantity": "1200", "unit_price": "0.002"},
        {"description": "Seats", "quantity": "5", "unit_price": "20"},
    ]
    assert lines_from_usage(records) == [
        Line("API calls", Decimal("1200"), Decimal("0.002")),
        Line("Seats", Decimal("5"), Decimal("20")),
    ]


def test_numbers_from_sqlite():
    records = [{"description": "Storage GB", "quantity": 0.1, "unit_price": 3}]
    (line,) = lines_from_usage(records)
    assert line.quantity == Decimal("0.1")
    assert line.unit_price == Decimal("3")


def test_zero_quantity_records_are_skipped():
    records = [
        {"description": "Seats", "quantity": "5", "unit_price": "20"},
        {"description": "API calls", "quantity": "0", "unit_price": "0.002"},
        {"description": "Storage GB", "quantity": 0.0, "unit_price": 3},
    ]
    assert [l.description for l in lines_from_usage(records)] == ["Seats"]


def test_no_records():
    assert lines_from_usage([]) == []


def test_extra_keys_ignored():
    records = [{"customer_id": "acme", "description": "Seats", "quantity": "1", "unit_price": "20", "unit": "seat"}]
    assert lines_from_usage(records) == [Line("Seats", Decimal("1"), Decimal("20"))]


def test_missing_price():
    with pytest.raises(KeyError):
        lines_from_usage([{"description": "Seats", "quantity": "1"}])


def test_summarize_adds_up_same_product():
    records = [
        {"description": "API calls", "quantity": "700", "unit_price": "0.002"},
        {"description": "Seats", "quantity": "5", "unit_price": "20"},
        {"description": "API calls", "quantity": "500", "unit_price": "0.002"},
        {"description": "API calls", "quantity": "10", "unit_price": "0.001"},
    ]
    assert summarize(records) == [
        ("API calls", Decimal("1200"), Decimal("0.002")),
        ("Seats", Decimal("5"), Decimal("20")),
        ("API calls", Decimal("10"), Decimal("0.001")),
    ]


def test_read_usage_csv(tmp_path):
    path = tmp_path / "usage.csv"
    path.write_text(
        "customer_id,description,quantity,unit_price\n"
        "acme,Seats,5,20\n"
        "globex,API calls,1200,0.002\n"
    )
    rows = read_usage_csv(str(path))
    assert [r["customer_id"] for r in rows] == ["acme", "globex"]
    assert rows[1]["quantity"] == "1200"
