"""Check that each login can do exactly what data/02_gold_agent_layer.sql grants, and nothing more.

Every write test runs inside a transaction that is rolled back, so the check changes no data.
Run: python -m src.db.check_permissions
"""
import sys

import mysql.connector

from src.config import load_config
from src.db.connection import get_ingest_connection, get_ro_connection

# MySQL error numbers for "you are not allowed to do this".
DENIED = {1142, 1143, 1044}

RO_CAN_READ = ["v_sales_daily", "targets_daily", "owners", "settings", "run_log"]
RO_CANNOT_READ = ["sales_orders", "dim_customer"]
INGEST_CANNOT_READ = ["dim_customer", "v_sales_daily", "owners"]

INSERT_RUN_LOG = ("INSERT INTO run_log (run_at, job, as_of_date, status, details) "
                  "VALUES (NOW(), 'permission_check', '2000-01-01', 'OK', 'rolled back')")
UPDATE_SETTINGS = "UPDATE settings SET setting_value = setting_value WHERE setting_key = 'as_of_date'"


def _try(conn, sql):
    """Run sql, then roll back. Return True if MySQL allowed it, False if it was refused."""
    cur = conn.cursor()
    try:
        cur.execute(sql)
        cur.fetchall() if cur.with_rows else None
        return True
    except mysql.connector.Error as e:
        if e.errno in DENIED:
            return False
        raise
    finally:
        cur.close()
        conn.rollback()


def _snapshot(conn):
    cur = conn.cursor()
    cur.execute("SELECT setting_value FROM settings WHERE setting_key = 'as_of_date'")
    as_of = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM run_log")
    count = cur.fetchone()[0]
    cur.close()
    conn.rollback()
    return as_of, count


def run_checks(cfg):
    """Return a list of (description, passed)."""
    results = []

    def expect(description, allowed, wanted):
        results.append((description, allowed == wanted))

    with get_ro_connection(cfg) as ro:
        before = _snapshot(ro)
        for t in RO_CAN_READ:
            expect(f"agent_ro can SELECT {t}", _try(ro, f"SELECT 1 FROM {t} LIMIT 1"), True)
        expect("agent_ro can INSERT into run_log (rolled back)", _try(ro, INSERT_RUN_LOG), True)
        for t in RO_CANNOT_READ:
            expect(f"agent_ro is refused SELECT on {t}", _try(ro, f"SELECT 1 FROM {t} LIMIT 1"), False)
        expect("agent_ro is refused UPDATE on settings", _try(ro, UPDATE_SETTINGS), False)
        expect("agent_ro is refused DELETE on settings", _try(ro, "DELETE FROM settings WHERE 1 = 0"), False)
        expect("agent_ro is refused DELETE on owners", _try(ro, "DELETE FROM owners WHERE 1 = 0"), False)

    with get_ingest_connection(cfg) as ing:
        expect("agent_ingest can SELECT sales_orders", _try(ing, "SELECT MAX(date) FROM sales_orders"), True)
        expect("agent_ingest can SELECT settings", _try(ing, "SELECT setting_value FROM settings"), True)
        expect("agent_ingest can UPDATE settings (rolled back)", _try(ing, UPDATE_SETTINGS), True)
        expect("agent_ingest is refused INSERT into run_log", _try(ing, INSERT_RUN_LOG), False)
        for t in INGEST_CANNOT_READ:
            expect(f"agent_ingest is refused SELECT on {t}", _try(ing, f"SELECT 1 FROM {t} LIMIT 1"), False)

    with get_ro_connection(cfg) as ro:
        after = _snapshot(ro)
    expect(f"No data changed (as_of_date {before[0]}, run_log rows {before[1]})", after == before, True)
    return results


def main():
    results = run_checks(load_config())
    for description, passed in results:
        print(("[PASS] " if passed else "[FAIL] ") + description)
    failed = sum(not p for _, p in results)
    print(f"{len(results) - failed} passed, {failed} failed.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
