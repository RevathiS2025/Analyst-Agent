"""Phase 2 "Done when" test. Run from the project folder: python -m tests.test_phase2

Rules are tested with fake numbers; only the last check touches the real database (read-only).
"""
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal

from src.config import ROOT, load_config
from src.db.connection import get_ro_connection
from src.detector.aggregator import combine
from src.detector.baseline import baseline, comparison_dates, has_history, median4
from src.detector.customer_drop import find_zero_customers
from src.detector.escalation import escalation_day, parent_owner, resolve_owner, route
from src.detector.market_channel import find_drops
from src.ingest.freshness import pending_days, starting_date, target_date

failures = []
D = date(2026, 9, 30)  # a Wednesday
COMPS = comparison_dates(D)


def check(message, test):
    try:
        test()
        print("[PASS] " + message)
    except Exception as e:  # AssertionError or anything unexpected: report it, keep going
        print(f"[FAIL] {message}  -> {type(e).__name__}: {e}")
        failures.append(message)


def flat(value):
    return {c: Decimal(value) for c in COMPS}


def ingest_rules():
    f = date.fromisoformat
    assert target_date(f("2026-10-04"), f("2026-12-21"), f("2026-09-30")) == f("2026-10-04")
    assert target_date(f("2026-10-04"), f("2026-10-02"), f("2026-09-30")) == f("2026-10-02")
    assert target_date(f("2026-10-04"), f("2026-09-29"), f("2026-09-30")) == f("2026-09-30")
    assert starting_date([], f("2026-09-30")) == f("2026-09-30")
    assert pending_days(f("2026-09-30"), f("2026-10-04"), set()) == [f(f"2026-10-0{n}") for n in (1, 2, 3, 4)]


def pending_from_log():
    f = date.fromisoformat
    ok = {f("2026-10-01"), f("2026-10-03")}  # 2 Oct failed, so it stays pending
    assert pending_days(f("2026-09-30"), f("2026-10-04"), ok) == [f("2026-10-02"), f("2026-10-04")]
    assert pending_days(f("2026-09-30"), f("2026-09-30"), set()) == []  # history is never pending


def median_rule():
    assert median4([4, 1, 3, 2]) == Decimal("2.5")
    assert median4([0, 6000, 7000, 8000]) == Decimal("6500")
    assert [c.isoformat() for c in COMPS] == ["2026-09-23", "2026-09-16", "2026-09-09", "2026-09-02"]
    assert baseline({COMPS[0]: 9000, COMPS[1]: 9000}, D) == Decimal("4500")  # missing weeks count as $0
    assert has_history(date(2026, 4, 29), date(2026, 4, 1)) and not has_history(date(2026, 4, 28), date(2026, 4, 1))


def thresholds():
    key = ("USA", "Retailer")
    assert find_drops({key: Decimal(7000)}, {key: flat(10000)}, D) == []           # exactly 30% does not trigger
    assert len(find_drops({key: Decimal("6999.99")}, {key: flat(10000)}, D)) == 1   # a hair over does
    assert find_drops({}, {key: flat("4999.99")}, D) == []                          # baseline under $5,000
    assert len(find_drops({}, {key: flat(5000)}, D)) == 1                           # exactly $5,000 qualifies


def drop_found():
    key = ("USA", "Retailer")
    (event,) = find_drops({key: Decimal(6000)}, {key: flat(10000)}, D)
    assert round(event["drop_pct"]) == 40 and event["drop_dollars"] == 4000


def no_sales_is_100_percent():
    key = ("India", "E-Commerce")  # no row at all on the day
    (event,) = find_drops({}, {key: flat(8000)}, D)
    assert event["actual_net_sales"] == 0 and event["drop_pct"] == 100.0


def zero_customers():
    hist = {"Big": flat(8000), "Small": flat(3000), "Down": flat(8000), "Gone2": {COMPS[0]: Decimal(40000)}}
    info = {n: ("USA", "Retailer") for n in hist}
    events = find_zero_customers({"Down"}, hist, info, D)  # "Down" ordered, just less, so it is not an alert
    assert [e["customer"] for e in events] == ["Big"]      # Small is under $5,000; Gone2's median is $0
    assert events[0]["actual_net_sales"] == 0


def merged_alerts():
    drop = {"market": "USA", "channel": "Retailer", "date": D, "baseline_net_sales": Decimal(10000),
            "actual_net_sales": Decimal(5000), "drop_pct": 50.0, "drop_dollars": Decimal(5000)}
    zero = lambda name, market, channel: {"customer": name, "market": market, "channel": channel, "date": D,
                                          "baseline_net_sales": Decimal(8000), "actual_net_sales": Decimal(0)}
    incidents = combine([drop], [zero("Acme", "USA", "Retailer"), zero("Beta", "India", "E-Commerce")])
    by_key = {i["incident_key"]: i for i in incidents}
    assert len(incidents) == 2
    assert by_key["USA:Retailer"]["kind"] == "combined" and by_key["USA:Retailer"]["customers"] == ["Acme"]
    assert by_key["India:E-Commerce:Beta"]["kind"] == "customer"


OWNERS = [
    {"region": "APAC", "market": None, "channel": None, "name": "Sam", "role": "RM", "email": "s"},
    {"region": "EU", "market": None, "channel": None, "name": "Hope", "role": "RM", "email": "h"},
    {"region": "North America", "market": None, "channel": None, "name": "Emily", "role": "Head", "email": "e"},
    {"region": "APAC", "market": "India", "channel": None, "name": "Arjun", "role": "CM", "email": "a"},
    {"region": "APAC", "market": "India", "channel": "E-Commerce", "name": "Sneha", "role": "Lead", "email": "sn"},
    {"region": "North America", "market": "USA", "channel": None, "name": "Jake", "role": "CM", "email": "j"},
    {"region": "North America", "market": "USA", "channel": "Retailer", "name": "Rachel", "role": "Lead", "email": "r"},
]


def name(owner):
    return owner["name"] if owner else None


def recipients():
    pick = lambda region, market, channel: name(resolve_owner(OWNERS, region, market, channel))
    assert pick("APAC", "India", "E-Commerce") == "Sneha"
    assert pick("APAC", "India", "Retailer") == "Arjun"              # market, no channel owner
    assert pick("North America", "USA", "Retailer") == "Rachel"
    assert pick("North America", "USA", "E-Commerce") == "Jake"
    assert pick("EU", "Germany", "Retailer") == "Hope"               # no market owner: region head
    parent = lambda n: name(parent_owner(OWNERS, next(o for o in OWNERS if o["name"] == n)))
    assert (parent("Rachel"), parent("Jake"), parent("Emily"), parent("Sneha")) == ("Jake", "Emily", None, "Arjun")


def incident(kind, customers=(), channel="Retailer", day=None):
    i = {"kind": kind, "market": "USA", "channel": channel, "customers": list(customers)}
    if day is not None:
        i["escalation_day"] = day
    return i


def escalation_days():
    drop = incident("market_channel")
    assert escalation_day(drop, ("OK", [])) == 1                              # checked yesterday, nothing: day 1
    assert escalation_day(drop, ("OK", [incident("market_channel", day=1)])) == 2
    assert escalation_day(drop, ("OK", [incident("combined", ["A"], day=2)])) == 3
    assert escalation_day(drop, ("OK", [incident("market_channel", channel="E-Commerce", day=4)])) == 1
    assert escalation_day(drop, ("ERROR", None)) == "unconfirmed"             # a failed check proves nothing
    assert escalation_day(drop, None) == "unconfirmed"
    combined = incident("combined", ["A"])                                    # standalone yesterday, combined today
    assert escalation_day(combined, ("OK", [incident("customer", ["A"], day=1)])) == 2
    standalone = incident("customer", ["A"])                                  # market drop yesterday, customer today
    assert escalation_day(standalone, ("OK", [incident("market_channel", day=1)])) == 1


def copies():
    where = {"region": "North America", "market": "USA", "channel": "Retailer"}
    cc = lambda day: [o["name"] for o in route(OWNERS, where, day)[1]]
    assert (cc(1), cc(2), cc(3), cc("unconfirmed")) == ([], ["Jake"], ["Jake"], ["Jake"])  # never climbs past one level
    head = {"region": "North America", "market": None, "channel": None}
    assert route(OWNERS, head, 2)[1] == []                                    # region head: nobody above


def cli_scan():
    count = "SELECT (SELECT COUNT(*) FROM run_log), (SELECT setting_value FROM settings WHERE setting_key='as_of_date')"

    def state():
        with get_ro_connection(load_config()) as conn:
            cur = conn.cursor()
            cur.execute(count)
            return cur.fetchone()

    before = state()
    as_of = date.fromisoformat(before[1])                      # the real date moves forward as the agent runs
    scan = subprocess.run([sys.executable, "-m", "src.cli", "--scan", "--day", str(as_of)], cwd=ROOT,
                          capture_output=True, text=True, timeout=300)
    assert scan.returncode == 0 and "Done." in scan.stdout, scan.stdout + scan.stderr
    refused = subprocess.run([sys.executable, "-m", "src.cli", "--scan", "--day", str(as_of + timedelta(days=1))], cwd=ROOT,
                             capture_output=True, text=True, timeout=300)
    assert refused.returncode == 2 and "after as_of_date" in refused.stdout, refused.stdout
    no_ai = subprocess.run([sys.executable, "-c", "import sys, src.cli; print('groq' in sys.modules)"], cwd=ROOT,
                           capture_output=True, text=True, timeout=60)
    assert no_ai.stdout.strip() == "False", "the scan imports the AI client"
    assert state() == before, "the scan changed run_log or settings"


check("Ingest date step verified: sales_orders boundary checked against yesterday.", ingest_rules)
check("4-week same-weekday median baseline calculated accurately.", median_rule)
check("Sub-$5k baselines and exact 30.0% drops successfully excluded.", thresholds)
check("Market+channel drops >30% correctly detected.", drop_found)
check("Market+channel with no sales on the day reported as a 100% drop.", no_sales_is_100_percent)
check("Zero-order customers detected from absent sales view rows.", zero_customers)
check("Coincident alerts merged into combined incident naming customers.", merged_alerts)
check("Pending days worked out from run_log: history skipped, failed day still pending.", pending_from_log)
check("Recipient hierarchy resolved from owners.", recipients)
check("Day 1/2/3 escalation resolved from run_log, including a standalone-then-combined issue.", escalation_days)
check("Copy goes one level up from day 2 and never climbs further.", copies)
check("CLI --scan outputs formatted anomaly report without database writes or AI calls.", cli_scan)

if failures:
    print(f"STATUS: Phase 2 NOT complete ({len(failures)} failed).")
    sys.exit(1)
print("STATUS: Phase 2 Complete.")
