import pytest

from rowkite import from_cells
from rowkite.totals import parse_number


def table(rows):
    return from_cells(
        [
            ((50 * c, 20 * r, 50 * c + 50, 20 * r + 20), value)
            for r, row in enumerate(rows)
            for c, value in enumerate(row)
        ]
    )


@pytest.mark.parametrize(
    "text, value",
    [
        ("1,234", 1234),
        ("1,234.50", 1234.5),
        ("1.234,50", 1234.5),
        ("12,5", 12.5),
        ("12,34,567", 1234567),
        ("(40)", -40),
        ("−3", -3),
        ("₹ 500", 500),
        ("0.375", 0.375),
    ],
)
def test_numbers(text, value):
    assert parse_number(text)[0] == value


@pytest.mark.parametrize("text", ["", "12%", "Q1", "1-2", "n/a"])
def test_not_numbers(text):
    assert parse_number(text) is None


def test_matching_total_is_quiet():
    found = table([["Item", "Qty"], ["a", "10"], ["b", "-"], ["c", "5"], ["Total", "15"]])
    assert "total_mismatches" not in found.audit()


def test_wrong_total_is_reported_without_failing_strict():
    audit = table([["Item", "Qty"], ["a", "10"], ["b", "5"], ["Total", "16"]]).audit()
    assert audit["total_mismatches"] == [dict(row=3, col=1, found=16, expected=15)]
    assert audit["warnings"] == []


def test_rounding_and_subtotals_are_not_reported():
    rounded = [["Item", "Share"], ["a", "33.3"], ["b", "33.3"], ["c", "33.3"], ["Total", "100.0"]]
    assert "total_mismatches" not in table(rounded).audit()
    nested = [["Item", "Qty"], ["a", "1"], ["b", "2"], ["Subtotal", "3"], ["c", "4"], ["Total", "7"]]
    assert "total_mismatches" not in table(nested).audit()
