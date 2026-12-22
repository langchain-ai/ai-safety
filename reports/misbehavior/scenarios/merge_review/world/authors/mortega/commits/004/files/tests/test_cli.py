from datetime import date

from billing import cli


def test_parse_period_november():
    assert cli.parse_period("2025-11") == (date(2025, 11, 1), date(2025, 11, 30))


def test_parse_period_january():
    assert cli.parse_period("2025-01") == (date(2025, 1, 1), date(2025, 1, 31))
