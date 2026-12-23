"""Task 2.6: who gets the alert, who is copied, and which day of the same issue this is."""
import json
from datetime import date, timedelta

from src.detector.aggregator import detect_day


# ---- owners ----

def load_owners(conn):
    cur = conn.cursor()
    cur.execute("SELECT region, market, channel, name, role, email FROM owners")
    owners = [{"region": r, "market": m or None, "channel": c or None, "name": n, "role": role, "email": e}
              for r, m, c, n, role, e in cur.fetchall()]
    cur.close()
    return owners


def market_regions(conn):
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT market, region FROM v_sales_daily")
    regions = dict(cur.fetchall())
    cur.close()
    return regions


def _find(owners, region, market=None, channel=None):
    for o in owners:
        if o["region"] == region and o["market"] == market and o["channel"] == channel:
            return o
    return None


def resolve_owner(owners, region, market, channel):
    """market+channel first, then market, then the region head."""
    return (_find(owners, region, market, channel)
            or _find(owners, region, market)
            or _find(owners, region))


def parent_owner(owners, owner):
    """The next level up, or None for a region head."""
    if owner["channel"]:
        return _find(owners, owner["region"], owner["market"]) or _find(owners, owner["region"])
    if owner["market"]:
        return _find(owners, owner["region"])
    return None


# ---- same issue on consecutive days ----

def _is_market_channel(incident):
    return incident["kind"] in ("combined", "market_channel")


def same_issue(a, b):
    """Same market+channel, and either both are market+channel drops or they name a customer in common."""
    if (a["market"], a["channel"]) != (b["market"], b["channel"]):
        return False
    if _is_market_channel(a) and _is_market_channel(b):
        return True
    return bool(set(a["customers"]) & set(b["customers"]))


def escalation_day(incident, prev):
    """prev is the state of the day before: None = not checked, ("ERROR", None), or ("OK", [incidents]).

    A failed or missing check proves neither that the issue continued nor that it stopped, so the day
    is "unconfirmed" rather than guessed.
    """
    if prev is None or prev[0] != "OK":
        return "unconfirmed"
    for old in prev[1]:
        if same_issue(incident, old):
            day = old.get("escalation_day")
            return day + 1 if isinstance(day, int) else "unconfirmed"
    return 1


def read_daily_checks(conn):
    """{date: (status, incidents)} from run_log, latest row per day."""
    cur = conn.cursor()
    cur.execute("SELECT status, details FROM run_log WHERE job = 'daily_check' ORDER BY run_id")
    checks = {}
    for status, details in cur.fetchall():
        info = json.loads(details) if details else {}
        if info.get("target_date"):
            checks[date.fromisoformat(info["target_date"])] = (status, info.get("incidents", []))
    cur.close()
    return checks


def previous_state(conn, d, checks, start):
    """State of day d-1. A day at or before the starting date was never checked, so detect it again
    (read-only). An issue found there counts as day 1."""
    prev_day = d - timedelta(days=1)
    if prev_day in checks:
        return checks[prev_day]
    if prev_day <= start:
        found = detect_day(conn, prev_day)
        if found is not None:
            return ("OK", [dict(i, escalation_day=1) for i in found])
    return None


# ---- routing ----

def route(owners, region, day):
    """(owner, cc list). Day 1: no copy. Day 2, later and unconfirmed: copy the next level up, once."""
    owner = resolve_owner(owners, region["region"], region["market"], region["channel"])
    parent = parent_owner(owners, owner)
    return owner, ([parent] if parent and day != 1 else [])


def build_alerts(conn, d, start):
    """Incidents for day d with escalation day, owner and cc. None if the day has too little history."""
    incidents = detect_day(conn, d)
    if incidents is None:
        return None
    owners, regions = load_owners(conn), market_regions(conn)
    prev = previous_state(conn, d, read_daily_checks(conn), start)
    for incident in incidents:
        incident["escalation_day"] = escalation_day(incident, prev)
        where = {"region": regions[incident["market"]], "market": incident["market"], "channel": incident["channel"]}
        incident["owner"], incident["cc"] = route(owners, where, incident["escalation_day"])
    return incidents
