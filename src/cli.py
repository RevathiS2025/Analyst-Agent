"""Task 2.7: python -m src.cli --scan [--day YYYY-MM-DD]

Lists drops and stopped customers. Reads only: no AI, no email, nothing written.
Without --day it scans every day with 4 weeks of history up to as_of_date.
"""
import argparse
import sys
from datetime import date, timedelta

from src.config import load_config
from src.db.connection import DbError, get_ro_connection
from src.detector.aggregator import detect_day
from src.detector.data import first_date
from src.detector.escalation import load_owners, market_regions, parent_owner, resolve_owner


def _iso(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a date like 2026-09-30")


def read_as_of(conn):
    cur = conn.cursor()
    cur.execute("SELECT setting_value FROM settings WHERE setting_key = 'as_of_date'")
    value = date.fromisoformat(cur.fetchone()[0])
    cur.close()
    return value


def check_day(day, as_of, today):
    """Return an error message, or None if the day may be analysed."""
    if day > as_of:
        return f"--day {day} is after as_of_date {as_of}. Only complete days up to as_of_date can be checked."
    if day >= today:
        return f"--day {day} is today or later. The agent never checks today."
    return None


def _money(x):
    return f"${x:,.0f}"


def print_incident(incident, owners, regions):
    owner = resolve_owner(owners, regions[incident["market"]], incident["market"], incident["channel"])
    up = parent_owner(owners, owner)
    label = {"combined": "DROP + STOPPED CUSTOMER", "market_channel": "DROP", "customer": "STOPPED CUSTOMER"}
    d = incident["date"]
    print(f"{d} ({d:%a})  {incident['market']} / {incident['channel']}  {label[incident['kind']]}")
    print(f"    normal {_money(incident['baseline_net_sales'])}  actual {_money(incident['actual_net_sales'])}  "
          f"-{incident['drop_pct']:.1f}% (-{_money(incident['drop_dollars'])})")
    for name, base in incident["customer_baselines"].items():
        print(f"    no orders: {name} (normal day {_money(base)})")
    print(f"    owner: {owner['name']} ({owner['role']}); copied from day 2: {up['name'] if up else 'nobody (region head)'}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m src.cli", description=__doc__.splitlines()[0])
    parser.add_argument("--scan", action="store_true", help="list drops and stopped customers (changes nothing)")
    parser.add_argument("--day", type=_iso, metavar="YYYY-MM-DD", help="only this day")
    args = parser.parse_args(argv)
    if not (args.scan or args.day):
        parser.print_help()
        return 2

    try:
        with get_ro_connection(load_config()) as conn:
            as_of = read_as_of(conn)
            if args.day:
                error = check_day(args.day, as_of, date.today())
                if error:
                    print("Refused: " + error)
                    return 2
                days = [args.day]
            else:
                first = first_date(conn) + timedelta(days=28)
                days = [first + timedelta(days=n) for n in range((as_of - first).days + 1)]

            print(f"Scanning {days[0]} to {days[-1]} (as_of_date is {as_of}). Read-only: no AI, no email, no writes.")
            owners, regions = load_owners(conn), market_regions(conn)
            found = 0
            for d in days:
                incidents = detect_day(conn, d)
                if incidents is None:
                    print(f"{d}: skipped, fewer than 4 weeks of history.")
                    continue
                for incident in incidents:
                    print_incident(incident, owners, regions)
                    found += 1
            print(f"Done. {found} issue(s) found in {len(days)} day(s).")
            return 0
    except (DbError, ValueError) as e:
        print("Error: " + str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
