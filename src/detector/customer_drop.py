"""Task 2.4: a customer with no orders at all today whose normal day is at least $5,000."""
from decimal import Decimal

from src.detector.baseline import MIN_BASELINE, baseline


def find_zero_customers(cust_today, hist, info, d):
    """cust_today: customers with rows on d; hist: {customer: {date: net sales}}; info: {customer: (market, channel)}.

    The view has no row for a customer with no orders, so the list comes from the comparison days.
    A customer that is only down (some orders today) is not an alert.
    """
    events = []
    for customer, by_date in sorted(hist.items()):
        if customer in cust_today:
            continue
        base = baseline(by_date, d)
        if base < MIN_BASELINE:
            continue
        market, channel = info[customer]
        events.append({"customer": customer, "market": market, "channel": channel, "date": d,
                       "baseline_net_sales": base, "actual_net_sales": Decimal(0)})
    return events
