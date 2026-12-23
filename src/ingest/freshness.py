"""Task 2.1: move settings.as_of_date forward (never past yesterday) and find the days still to check.

Plain code only, no AI. agent_ingest reads orders and updates settings; every run_log row is
written with agent_ro, because agent_ingest has no grant on run_log.
"""
import json
from datetime import date, timedelta

from src.db.connection import get_ingest_connection, get_ro_connection
from src.db.run_log import RunLog


# ---- pure rules (unit tested without a database) ----

def target_date(newest_order, yesterday, current):
    """Newest order date, never later than yesterday, never earlier than today's setting."""
    return max(current, min(newest_order, yesterday))


def starting_date(new_data_froms, current):
    """First run: the stored as_of_date. Later: the 'from' of the earliest new_data row."""
    return min(new_data_froms) if new_data_froms else current


def pending_days(start, as_of, checked_ok):
    """Every day after start, up to as_of, with no OK daily_check. Oldest first."""
    days = (start + timedelta(days=n) for n in range(1, (as_of - start).days + 1))
    return [d for d in days if d not in checked_ok]


# ---- database steps ----

def _log(cfg, job, as_of, status, details):
    RunLog(cfg).write(job, as_of, status, details)


def read_run_log(cfg):
    """Return (list of new_data 'from' dates, set of days with an OK daily_check)."""
    froms, checked = [], set()
    with get_ro_connection(cfg) as conn:
        cur = conn.cursor()
        cur.execute("SELECT job, status, details FROM run_log WHERE job IN ('new_data', 'daily_check') ORDER BY run_id")
        for job, status, details in cur.fetchall():
            info = json.loads(details) if details else {}
            if info.get("test"):
                continue  # a test send never counts as the day being done
            if job == "new_data" and "from" in info:
                froms.append(date.fromisoformat(info["from"]))
            elif job == "daily_check" and status == "OK" and info.get("target_date"):
                checked.add(date.fromisoformat(info["target_date"]))
    return froms, checked


def advance_as_of_date(cfg, today=None, dry_run=False):
    """Run the new_data step. Returns (as_of_date, starting_date, pending days)."""
    yesterday = (today or date.today()) - timedelta(days=1)

    with get_ingest_connection(cfg) as conn:
        cur = conn.cursor()
        cur.execute("SELECT MAX(date) FROM sales_orders")
        newest = cur.fetchone()[0]
        cur.execute("SELECT setting_value FROM settings WHERE setting_key = 'as_of_date'")
        current = date.fromisoformat(cur.fetchone()[0])
        print(f"Newest order is {newest}; yesterday was {yesterday}; as_of_date is {current}.")

        target = target_date(newest, yesterday, current)
        details = {"target_date": target, "error_message": None, "from": current, "to": target}

        if dry_run:
            print(f"(dry run) would set as_of_date to {target}. Nothing written.")
        else:
            # Log first so the starting date is never lost, even if the update fails.
            _log(cfg, "new_data", target, "OK", details)
            if target > current:
                print(f"Moving as_of_date from {current} to {target}.")
                try:
                    cur.execute("UPDATE settings SET setting_value = %s WHERE setting_key = 'as_of_date'",
                                (target.isoformat(),))
                    conn.commit()
                except Exception as e:
                    conn.rollback()
                    _log(cfg, "new_data", current, "ERROR", {**details, "to": current, "error_message": str(e)})
                    raise
            else:
                print("No newer complete day. as_of_date stays the same.")

    froms, checked = read_run_log(cfg)
    start = starting_date(froms, current)
    pending = pending_days(start, target, checked)
    print(f"Days to check: {[str(d) for d in pending] or 'none'} (history up to {start} is skipped).")
    return target, start, pending
