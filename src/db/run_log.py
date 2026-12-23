"""Task 5.2: the run_log table (written and read with agent_ro) and the rules that stop a repeat send.

details is one JSON object per row; see Task 2.6 for the fields. A row with "test": true was sent only to
TEST_INBOX. Test rows never count as done, so they can never stop a real send later.
"""
import json
from datetime import date

from src.db.connection import get_ro_connection

JOBS = ("new_data", "daily_check", "weekly_digest")


class RunLog:
    """conn is for tests only: with it nothing is committed, so the caller can roll back."""

    def __init__(self, cfg, conn=None):
        self.cfg, self.conn = cfg, conn

    def _run(self, work):
        if self.conn:
            return work(self.conn)
        with get_ro_connection(self.cfg) as conn:
            return work(conn)

    def write(self, job, as_of, status, details):
        if job not in JOBS or status not in ("OK", "ERROR"):
            raise ValueError(f"run_log does not accept job={job!r} status={status!r}")

        def work(conn):
            cur = conn.cursor()
            cur.execute("INSERT INTO run_log (run_at, job, as_of_date, status, details) VALUES (NOW(), %s, %s, %s, %s)",
                        (job, as_of, status, json.dumps(details, default=str)))
            if not self.conn:
                conn.commit()
        self._run(work)

    def rows(self, job):
        """[(status, details dict)] oldest first."""
        def work(conn):
            cur = conn.cursor()
            cur.execute("SELECT status, details FROM run_log WHERE job = %s ORDER BY run_id", (job,))
            return [(s, json.loads(d) if d else {}) for s, d in cur.fetchall()]
        return self._run(work)


def force_error(test_inbox, force):
    """--force may only resend into TEST_INBOX, never to real people."""
    if force and not test_inbox:
        return "--force is only allowed when TEST_INBOX is set in .env. It never resends to real recipients."
    return None


def sent_incidents(rows, day):
    """{incident_key: entry} already sent to real recipients for this day (from any earlier row)."""
    found = {}
    for _, info in rows:
        if info.get("target_date") == str(day) and not info.get("test"):
            found.update({e["incident_key"]: e for e in info.get("incidents", []) if e.get("sent")})
    return found


def digest_sent(rows, monday, stakeholder_name):
    return any(s == "OK" and not i.get("test") and i.get("sent") and i.get("week_monday") == str(monday)
               and i.get("stakeholder") == stakeholder_name for s, i in rows)


def day_checked(rows, day):
    """True when a real (not test) OK daily_check exists for this day."""
    return any(s == "OK" and i.get("target_date") == str(day) and not i.get("test") for s, i in rows)
