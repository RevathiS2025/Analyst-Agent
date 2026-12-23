"""Task 2.3: a market+channel whose net sales are more than 30% below a normal day."""
from decimal import Decimal

from src.detector.baseline import MIN_BASELINE, baseline


def find_drops(actual, hist, d):
    """actual: {(market, channel): net sales on d}; hist: {(market, channel): {date: net sales}}.

    The pairs to check come from the comparison days, so a pair with no sales at all on d
    (no row in the view) is still found, with actual $0.
    """
    events = []
    for (market, channel), by_date in sorted(hist.items()):
        base = baseline(by_date, d)
        if base < MIN_BASELINE:
            continue
        today = actual.get((market, channel), Decimal(0))
        # Strictly more than 30%: (base - today) / base > 0.30, written without division.
        if (base - today) * 10 > base * 3:
            events.append({"market": market, "channel": channel, "date": d,
                           "baseline_net_sales": base, "actual_net_sales": today,
                           "drop_pct": float((base - today) / base * 100),
                           "drop_dollars": base - today})
    return events
