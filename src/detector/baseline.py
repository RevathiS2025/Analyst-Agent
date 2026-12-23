"""Task 2.2: "a normal day" = median of the same weekday over the previous 4 weeks."""
from datetime import timedelta
from decimal import Decimal

MIN_BASELINE = Decimal("5000")  # smaller baselines are too noisy to alert on
WEEKS = 4


def money(value):
    """Decimal from a Decimal, int or float. Decimal keeps the exact-30% rule exact."""
    return Decimal(str(value))


def comparison_dates(d):
    """D-7, D-14, D-21, D-28."""
    return [d - timedelta(days=7 * n) for n in range(1, WEEKS + 1)]


def has_history(d, first_date):
    """All 4 comparison dates must fall inside the dataset (not before its first order date)."""
    return comparison_dates(d)[-1] >= first_date


def median4(values):
    s = sorted(money(v) for v in values)
    return (s[1] + s[2]) / 2


def baseline(sales_by_date, d):
    """sales_by_date: {date: net sales}. A comparison day with no entry counts as $0."""
    return median4([sales_by_date.get(c, 0) for c in comparison_dates(d)])
