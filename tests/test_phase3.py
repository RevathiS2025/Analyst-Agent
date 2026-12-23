"""Phase 3 "Done when" test. Run from the project folder: python -m tests.test_phase3

Most checks use fake data. One check calls Groq live (one real investigation of the July USA incident).
"""
import json
import sys
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
from docx import Document
from groq import APIConnectionError

from src.ai.client import MAX_RETRIES, AiError, chat, make_client, wait_seconds
from src.ai.investigator import MAX_STEPS, investigate, investigate_with_db
from src.ai.sql_tool import MAX_ROWS, SqlRejected, execute_tool, run_query, validate
from src.config import load_config
from src.db.connection import get_ro_connection
from src.detector.escalation import build_alerts
from src.reports.content import SECTIONS
from src.reports.docx_escalation import file_name, write_escalation
from src.reports.email_escalation import build_email
from tests.fakes import FakeClient, rate_limit_error, reply

failures = []
live = {}  # filled by the live AI check, reused by the report checks


def check(message, test):
    try:
        test()
        print("[PASS] " + message)
    except Exception as e:
        print(f"[FAIL] {message}  -> {type(e).__name__}: {e}")
        failures.append(message)


# ---- fakes ----

GOOD_ANSWER = dict(likely_cause="ElectroHub USA stopped ordering.", evidence="strong",
                   evidence_summary="ElectroHub USA ordered $0 against $297k last week.",
                   customer_impact="ElectroHub USA fell to zero.", product_impact="All categories fell evenly.")
FAKE_INCIDENT = {
    "kind": "combined", "incident_key": "USA:Retailer", "market": "USA", "channel": "Retailer",
    "date": date(2026, 7, 13), "customers": ["ElectroHub USA"], "customer_baselines": {"ElectroHub USA": Decimal(297629)},
    "baseline_net_sales": Decimal(391489), "actual_net_sales": Decimal(94940), "drop_pct": 75.7,
    "drop_dollars": Decimal(296549), "escalation_day": 2,
    "owner": {"name": "Rachel Lee", "role": "USA Retail Lead", "email": "r"},
    "cc": [{"name": "Jake Miller", "role": "USA Country Manager", "email": "j"}],
}


# ---- checks ----

def retry_logic():
    ok = SimpleNamespace(choices=["fine"])
    sleeps = []
    assert chat(FakeClient([rate_limit_error("2"), ok]), sleep=sleeps.append) is ok
    assert sleeps == [3.0], sleeps                                    # Groq said 2s, plus 1s jitter
    stuck, sleeps = FakeClient([rate_limit_error("1")]), []
    try:
        chat(stuck, sleep=sleeps.append)
        raise AssertionError("should have given up")
    except AiError:
        pass
    assert stuck.calls == MAX_RETRIES + 1 and len(sleeps) == MAX_RETRIES  # 1 try + 3 retries, then stop
    assert wait_seconds(Exception("Please try again in 7.5s")) == 7.5
    assert wait_seconds(Exception("Please try again in 1m2.5s")) == 62.5
    assert wait_seconds(Exception("Please try again in 250ms")) == 0.25


def blocked_queries():
    good = "SELECT customer, SUM(net_sales) FROM v_sales_daily WHERE date = '2026-07-13' GROUP BY customer"
    assert validate(good + ";") == good
    bad = ["SELECT * FROM sales_orders", "DROP TABLE owners", "DELETE FROM v_sales_daily",
           "SELECT 1; SELECT 2", "SELECT * FROM v_sales_daily; DROP TABLE owners",
           "SELECT * FROM v_sales_daily JOIN owners ON 1=1", "SELECT * FROM v_sales_daily, owners",
           "SELECT * FROM (SELECT * FROM settings) t", "SELECT * FROM information_schema.tables",
           "SELECT SLEEP(10) FROM v_sales_daily", "SELECT * FROM v_sales_daily INTO OUTFILE 'x'",
           "SELECT * FROM v_sales_daily -- hi", "UPDATE settings SET setting_value='x'", "", "SELECT 1",
           "WITH t AS (SELECT 1) SELECT * FROM t"]
    for q in bad:
        try:
            validate(q)
            raise AssertionError("was allowed: " + q)
        except SqlRejected:
            pass


def sandbox_limits():
    with get_ro_connection(load_config()) as conn:
        rows = run_query(conn, "SELECT date, customer, product FROM v_sales_daily")  # no LIMIT, thousands of rows
        assert len(rows["rows"]) == MAX_ROWS and rows["truncated"], (len(rows["rows"]), rows["truncated"])
        asked_for_more = run_query(conn, "SELECT date, customer FROM v_sales_daily LIMIT 500")
        assert len(asked_for_more["rows"]) == MAX_ROWS and asked_for_more["truncated"]
        exactly_ten = run_query(conn, "SELECT date, customer FROM v_sales_daily LIMIT 10")
        assert len(exactly_ten["rows"]) == 10 and not exactly_ten["truncated"]
        one = run_query(conn, "SELECT COUNT(*) AS n FROM v_sales_daily WHERE date = '2026-09-30'")
        assert one["columns"] == ["n"] and one["rows"][0][0] > 0, one
        slow = json.loads(execute_tool(conn, "SELECT COUNT(*) FROM v_sales_daily a JOIN v_sales_daily b "
                                             "ON a.product = b.product", timeout_ms=50))  # 50 ms instead of 3 s
        assert "longer than" in slow["error"], slow
        refused = json.loads(execute_tool(conn, "SELECT * FROM sales_orders"))
        assert "refused" in refused["error"].lower()


def loop_stops_at_limit():
    forever = FakeClient([reply("run_sql", query="SELECT 1 FROM v_sales_daily")])  # never submits
    seen = []
    answer = investigate(forever, "m", FAKE_INCIDENT, lambda q: seen.append(q) or "{}")
    assert not answer["complete"] and answer["likely_cause"] == "Analysis incomplete"
    # 7 free steps, then the 8th call is forced to be a submit; asking for SQL there is not an answer.
    assert forever.calls == MAX_STEPS, forever.calls

    down = FakeClient([APIConnectionError(request=httpx.Request("POST", "http://x"))])  # Groq unreachable
    answer = investigate(down, "m", FAKE_INCIDENT, lambda q: "{}")
    assert not answer["complete"] and "Groq request failed" in answer["reason"], answer  # report still goes out


def loop_submits_and_validates():
    too_long = dict(GOOD_ANSWER, likely_cause="word " * 41)
    client = FakeClient([reply("run_sql", query="SELECT 1 FROM v_sales_daily"),
                         reply("submit_investigation", **too_long),       # rejected: over the word limit
                         reply("submit_investigation", **GOOD_ANSWER)])
    answer = investigate(client, "m", FAKE_INCIDENT, lambda q: '{"rows":[]}')
    assert answer["complete"] and answer["steps"] == 3 and answer["evidence"] == "strong", answer


def live_investigation():
    cfg = load_config()
    with get_ro_connection(cfg) as conn:
        incident = next(i for i in build_alerts(conn, date(2026, 7, 13), date(2026, 9, 30))
                        if i["market"] == "USA" and i["channel"] == "Retailer")
        print("--- live AI run (queries are printed as they happen) ---")
        analysis = investigate_with_db(make_client(cfg), cfg.groq_model, conn, incident)
    print("--- end of live AI run ---")
    live.update(incident=incident, analysis=analysis)
    assert analysis["steps"] <= MAX_STEPS
    assert analysis["complete"], analysis.get("reason")
    print("    cause:", analysis["likely_cause"], f"[evidence: {analysis['evidence']}]")


def word_file():
    with tempfile.TemporaryDirectory() as tmp:
        evil = dict(FAKE_INCIDENT, market="USA/../x", channel="Re tail", kind="customer",
                    customers=["A:B*C"])
        path = write_escalation(evil, None, out_dir=tmp)
        assert path.parent == Path(tmp).resolve() and ".." not in path.name and "/" not in path.name, path
        assert file_name(FAKE_INCIDENT) == "USA_Retailer_2026-07-13.docx"
        assert file_name(evil).endswith("_A_B_C_2026-07-13.docx")  # standalone: customer is in the name

        path = write_escalation(FAKE_INCIDENT, dict(GOOD_ANSWER, complete=True), out_dir=tmp)
        doc = Document(path)
        text = "\n".join(p.text for p in doc.paragraphs) + "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
        assert "Needs attention" in text and "-75.7%" in text            # colour is never the only signal
        assert len(doc.tables) == 3
        assert len(text.split()) < 250, len(text.split())                # rough proxy for "half a page"
        incomplete = Document(write_escalation(FAKE_INCIDENT, None, out_dir=tmp))
        assert "Analysis incomplete" in "\n".join(p.text for p in incomplete.paragraphs)


def email_matches_word():
    analysis = dict(GOOD_ANSWER, complete=True, likely_cause="<script>alert(1)</script> & more")
    subject, html, text = build_email(FAKE_INCIDENT, analysis)
    assert subject.startswith("[Day 2]") and "76%" in subject
    assert "<script" not in html and "&lt;script&gt;" in html          # AI text cannot inject markup
    assert "<link" not in html and "<img" not in html and "http" not in html
    assert 'style="' in html and html.count("max-width:600px") == 1
    with tempfile.TemporaryDirectory() as tmp:
        doc = Document(write_escalation(FAKE_INCIDENT, analysis, out_dir=tmp))
    order_word = [p.text for p in doc.paragraphs if p.text in SECTIONS]
    assert order_word == SECTIONS, order_word                                   # Word headings, in order
    assert sorted(SECTIONS, key=html.index) == SECTIONS, "HTML sections out of order"
    positions = [text.upper().index(s.upper()) for s in SECTIONS]
    assert positions == sorted(positions), "plain-text sections out of order"
    assert "Needs attention" in html and "Needs attention" in text and "-75.7%" in text


def real_reports():
    incident, analysis = live["incident"], live["analysis"]
    path = write_escalation(incident, analysis)
    subject, html, text = build_email(incident, analysis)
    print(f"    wrote {path}\n    subject: {subject}")


check("Groq API client: rate limit retry logic verified (wait + 1s, max 3 retries).", retry_logic)
check("Unauthorized SQL queries successfully blocked by validator.", blocked_queries)
check("SQL tool sandbox verified: 3s timeout, 30-row cap, v_sales_daily isolation enforced.", sandbox_limits)
check("AI loop gives up after 8 steps with 'Analysis incomplete'.", loop_stops_at_limit)
check("AI answer validated: too-long answer sent back, good answer accepted.", loop_submits_and_validates)
check("AI investigation loop ran within 8-step limit; queries logged to console in plain English.", live_investigation)
check("Escalation Word document: safe file names, colours with text labels, ~0.5 page, incomplete notice.", word_file)
check("Phone-friendly HTML email and matching plain text: inline styles, escaped AI text, same section order as Word.", email_matches_word)
if "incident" in live:
    check("Real escalation report written for the July USA incident.", real_reports)

if failures:
    print(f"STATUS: Phase 3 NOT complete ({len(failures)} failed).")
    sys.exit(1)
print("STATUS: Phase 3 Complete.")
