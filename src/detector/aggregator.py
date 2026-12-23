"""Task 2.5: merge the two checks into incidents, one per issue, with a stable key."""
from decimal import Decimal

from src.detector.baseline import has_history
from src.detector.customer_drop import find_zero_customers
from src.detector.data import first_date, load_day
from src.detector.market_channel import find_drops


def combine(drops, zero_customers):
    """A market+channel drop and zero-order customers in the same market+channel become ONE incident
    naming the customers. Customers alone become one standalone incident each."""
    by_key = {}
    for z in zero_customers:
        by_key.setdefault((z["market"], z["channel"]), []).append(z)

    incidents, merged = [], set()
    for drop in drops:
        key = (drop["market"], drop["channel"])
        customers = by_key.get(key, [])
        merged.add(key)
        incidents.append({
            "kind": "combined" if customers else "market_channel",
            "incident_key": f"{drop['market']}:{drop['channel']}",
            "market": drop["market"], "channel": drop["channel"], "date": drop["date"],
            "customers": [c["customer"] for c in customers],
            "customer_baselines": {c["customer"]: c["baseline_net_sales"] for c in customers},
            "baseline_net_sales": drop["baseline_net_sales"], "actual_net_sales": drop["actual_net_sales"],
            "drop_pct": drop["drop_pct"], "drop_dollars": drop["drop_dollars"],
        })
    for (market, channel), customers in by_key.items():
        if (market, channel) in merged:
            continue
        for c in customers:
            incidents.append({
                "kind": "customer", "incident_key": f"{market}:{channel}:{c['customer']}",
                "market": market, "channel": channel, "date": c["date"],
                "customers": [c["customer"]], "customer_baselines": {c["customer"]: c["baseline_net_sales"]},
                "baseline_net_sales": c["baseline_net_sales"], "actual_net_sales": Decimal(0),
                "drop_pct": 100.0, "drop_dollars": c["baseline_net_sales"],
            })
    return incidents


def detect_day(conn, d):
    """All incidents for day d, or None when the dataset has fewer than 4 comparison weeks before d."""
    if not has_history(d, first_date(conn)):
        return None
    data = load_day(conn, d)
    drops = find_drops(data["mc_actual"], data["mc_hist"], d)
    zeros = find_zero_customers(data["cust_today"], data["cust_hist"], data["cust_info"], d)
    return combine(drops, zeros)
