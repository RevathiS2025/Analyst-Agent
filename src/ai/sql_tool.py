"""Task 3.2: the one tool the AI has. It writes SQL; code checks it, caps it and runs it as agent_ro.

The read-only login is the real safety net. These checks add a second layer and keep the AI on track.
"""
import json
import re
import time
from datetime import date
from decimal import Decimal

import mysql.connector

MAX_ROWS = 30
TIMEOUT_MS = 3000
VIEW = "v_sales_daily"
MAX_RESULT_CHARS = 4000  # keeps each tool answer small for Groq's tokens-per-minute limit

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|replace|rename|grant|revoke|call|exec|execute|"
    r"into|outfile|infile|load|load_file|handler|lock|unlock|set|use|show|describe|explain|with|"
    r"sleep|benchmark)\b", re.I)


class SqlRejected(Exception):
    """The AI's query broke a rule. The message is sent back to the AI so it can fix the query."""


def validate(query):
    """Return the query if it is one plain SELECT on v_sales_daily only; otherwise raise SqlRejected."""
    q = (query or "").strip()
    if q.endswith(";"):
        q = q[:-1].rstrip()
    if not q:
        raise SqlRejected("The query is empty.")
    if ";" in q:
        raise SqlRejected("Send exactly one SELECT statement, with no extra semicolons.")
    if "--" in q or "/*" in q or "#" in q:
        raise SqlRejected("Comments are not allowed in the query.")
    if not re.match(r"select\b", q, re.I):
        raise SqlRejected("Only SELECT queries are allowed.")
    word = _FORBIDDEN.search(q)
    if word:
        raise SqlRejected(f"The word '{word.group(0)}' is not allowed. Use a plain SELECT with GROUP BY, "
                          f"WHERE, ORDER BY and LIMIT.")
    tables = re.findall(r"\b(?:from|join)\s+([`\w.]+)", q, re.I)
    if not tables:
        raise SqlRejected(f"The query must read FROM {VIEW}.")
    for table in tables:
        if table.replace("`", "").lower() not in (VIEW, f"analyst_agent.{VIEW}"):
            raise SqlRejected(f"Only the view {VIEW} may be used, not '{table}'. "
                              f"(Do not use EXTRACT/TRIM ... FROM; use YEAR(date), MONTH(date).)")
    if re.search(r"\b(?:from|join)\s+[`\w.]+(?:\s+(?:as\s+)?\w+)?\s*,", q, re.I):
        raise SqlRejected("Comma joins are not allowed. Read one view with GROUP BY.")
    return q


def _cap_rows(q):
    """Add or lower a trailing LIMIT so MySQL stops early. It stops at 31, so we can tell 'more than 30
    rows existed' from 'exactly 30'. fetchmany is the backstop for LIMIT forms we do not rewrite."""
    m = re.search(r"\blimit\s+(\d+)\s*$", q, re.I)
    if m:
        asked = int(m.group(1))
        return q[:m.start()] + f"LIMIT {asked if asked <= MAX_ROWS else MAX_ROWS + 1}"
    if re.search(r"\blimit\b", q, re.I):
        return q
    return q + f" LIMIT {MAX_ROWS + 1}"


def run_query(conn, query, timeout_ms=TIMEOUT_MS):
    """Validate, cap, time-limit and run. Returns {"columns", "rows", "truncated"}.

    Raises SqlRejected for a rule break and mysql.connector.Error for a database error or timeout.
    """
    q = _cap_rows(validate(query))
    q = f"SELECT /*+ MAX_EXECUTION_TIME({int(timeout_ms)}) */" + q[len("select"):]
    cur = conn.cursor(buffered=True)
    try:
        cur.execute(q)
        rows = cur.fetchmany(MAX_ROWS + 1)
        return {"columns": list(cur.column_names), "rows": rows[:MAX_ROWS], "truncated": len(rows) > MAX_ROWS}
    finally:
        cur.close()


def _plain(value):
    if isinstance(value, Decimal):
        return round(float(value), 0 if abs(value) >= 100 else 2)
    if isinstance(value, date):
        return value.isoformat()
    return value


def execute_tool(conn, query, timeout_ms=TIMEOUT_MS):
    """What the AI sees: a short JSON answer. Prints the query and timing in plain English."""
    print(f"  The AI asks: {' '.join(str(query).split())}")
    started = time.time()
    try:
        result = run_query(conn, query, timeout_ms)
    except SqlRejected as e:
        print(f"  -> Refused: {e}")
        return json.dumps({"error": f"Query refused: {e}"})
    except mysql.connector.Error as e:
        too_slow = e.errno == 3024
        print(f"  -> {'Timed out' if too_slow else 'Database error'}: {e.msg}")
        return json.dumps({"error": f"The query took longer than {timeout_ms // 1000} seconds. Make it simpler."
                           if too_slow else f"Database error: {e.msg}"})
    print(f"  -> {len(result['rows'])} row(s) in {time.time() - started:.2f}s"
          f"{' (cut at 30 rows)' if result['truncated'] else ''}")
    answer = {"columns": result["columns"], "rows": [[_plain(v) for v in r] for r in result["rows"]]}
    if result["truncated"]:
        answer["note"] = f"More than {MAX_ROWS} rows existed; only the first {MAX_ROWS} are shown."
    text = json.dumps(answer, separators=(",", ":"))
    if len(text) > MAX_RESULT_CHARS:
        text = json.dumps({"error": "The result is too large. Select fewer columns or add GROUP BY/LIMIT."})
    return text
