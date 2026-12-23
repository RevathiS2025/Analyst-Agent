"""Phase 4 "Done when" test. Run from the project folder: python -m tests.test_phase4

Rules use fake data. Live checks: Google Docs (reads Bruce's brief), Groq (one narrative), the database (read only).
"""
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from docx import Document

from src.ai.client import make_client
from src.config import load_config
from src.context.google_docs import BriefUnavailable, doc_id, load_stakeholders, read_brief
from src.db.connection import get_ro_connection
from src.digest.calendar import auto_week, check_week_arg, latest_complete_week
from src.digest.metrics import monthly_impact, pct_change, scorecard
from src.digest.narrative import MAX_STEPS, validate, write_narrative, write_narrative_with_db
from src.reports.digest_content import SECTION_ORDER
from src.reports.docx_digest import file_name, write_digest
from src.reports.email_digest import build_email
from tests.fakes import FakeClient, reply

failures = []
live = {}
D = date.fromisoformat
WEEK = D("2026-07-13")          # holds the ElectroHub USA incident
BRUCE = {"name": "Bruce Haryali", "role": "CEO", "email": "x@example.com", "doc_link": ""}
LONG_BRIEF = "I am the CEO. I want money first and plain English. " * 8  # over the 30-word minimum


def check(message, test):
    try:
        test()
        print("[PASS] " + message)
    except Exception as e:
        print(f"[FAIL] {message}  -> {type(e).__name__}: {e}")
        failures.append(message)


def card():
    if "card" not in live:
        with get_ro_connection(load_config()) as conn:
            live["card"] = scorecard(conn, WEEK)
    return live["card"]


GOOD = dict(brief_usable=True, headline="Net sales held, but one USA customer went quiet.", insights=["Only USA Retailer moved."],
            causes=["ElectroHub USA ordered nothing, about 75% of the drop."], actions=["Call ElectroHub USA. Owner: Country Manager. By: Tuesday."],
            decision="Escalate to the USA Country Manager, or wait one more day.", attention=["net_sales"])


# ---- checks ----

def week_rules():
    assert latest_complete_week(D("2026-09-30")) == D("2026-09-21")      # 27 Sep is the last complete Sunday
    assert latest_complete_week(D("2026-09-27")) == D("2026-09-21")      # a Sunday counts as complete
    assert latest_complete_week(D("2026-10-04")) == D("2026-09-28")
    assert auto_week(D("2026-09-30"), D("2026-09-30")) is None            # 21-27 Sep is history on the first run
    assert auto_week(D("2026-09-30"), D("2026-10-04")) == D("2026-09-28")  # 28 Sep-4 Oct is the first digest
    today = D("2026-12-23")
    assert check_week_arg(D("2026-09-21"), D("2026-09-30"), today) is None
    assert "not complete" in check_week_arg(D("2026-09-28"), D("2026-09-30"), today)  # Sunday 4 Oct is after as_of
    assert "Monday" in check_week_arg(D("2026-09-22"), D("2026-09-30"), today)
    assert "never reports on today" in check_week_arg(D("2026-12-21"), D("2026-12-31"), today)  # week still running


def scorecard_numbers():
    c = card()
    with get_ro_connection(load_config()) as conn:
        cur = conn.cursor()

        def week(start, end):  # an independent, simpler query than the one in metrics.py
            cur.execute("SELECT SUM(net_sales), SUM(gross_margin), SUM(sold_qty) FROM v_sales_daily WHERE date BETWEEN %s AND %s", (start, end))
            return [float(v) for v in cur.fetchone()]

        net, margin, units = week("2026-07-13", "2026-07-19")
        net0, margin0, units0 = week("2026-07-06", "2026-07-12")
        cur.execute("SELECT SUM(net_sales_target) FROM targets_daily WHERE date BETWEEN '2026-07-13' AND '2026-07-19'")
        target = float(cur.fetchone()[0])
    near = lambda a, b: abs(a - b) < 0.01
    assert near(c["net_sales"]["value"], net) and near(c["net_sales"]["last"], net0)
    assert near(c["gm_dollars"]["value"], margin) and near(c["units"]["value"], units) and near(c["units"]["last"], units0)
    assert near(c["gm_pct"]["value"], margin / net * 100) and near(c["gm_pct"]["last"], margin0 / net0 * 100)
    assert near(c["net_sales"]["target"], target) and near(c["net_sales"]["vs_target_pct"], (net - target) / target * 100)
    assert near(c["impact"]["weekly_margin_change"], margin - margin0)
    assert near(c["impact"]["monthly_if_continues"], (margin - margin0) * 52 / 12)
    assert "target" not in c["gm_pct"] and "target" not in c["gm_dollars"] and "target" not in c["units"]  # only net sales has one
    assert monthly_impact(-1_000_000) == -1_000_000 * 52 / 12 and pct_change(5, 0) is None and pct_change(110, 100) == 10


def breakdowns():
    c = card()
    assert len(c["regions"]) == 5 and len(c["categories"]) == 14
    assert abs(sum(r["net_sales"] for r in c["regions"]) - c["net_sales"]["value"]) < 0.01
    assert abs(sum(k["units"] for k in c["categories"]) - c["units"]["value"]) < 0.01
    for r in c["regions"]:
        assert r["discount_pct"] > 0 and r["gm_pct"] > 0 and r["net_sales_change_pct"] is not None
    with get_ro_connection(load_config()) as conn:
        cur = conn.cursor()
        k = c["categories"][0]
        cur.execute("SELECT SUM(gross_sales) / SUM(sold_qty), SUM(manufacturing_cost) / SUM(sold_qty) FROM v_sales_daily "
                    "WHERE category = %s AND date BETWEEN '2026-07-13' AND '2026-07-19'", (k["category"],))
        price, cost = [float(v) for v in cur.fetchone()]
    assert abs(k["price_per_unit"] - price) < 0.01 and abs(k["cost_per_unit"] - cost) < 0.01


def brief_reading():
    cfg = load_config()
    stakeholder = load_stakeholders()[0]
    assert stakeholder["name"] == "Bruce Haryali" and doc_id(stakeholder["doc_link"])
    text, source = read_brief(cfg, stakeholder)                       # live from Google Docs
    assert source == "live" and "Weekly digest brief" in text and "Flag it when" in text, (source, text[:80])
    live["brief"] = text
    with tempfile.TemporaryDirectory() as tmp:
        broken = SimpleNamespace(documents=lambda: (_ for _ in ()).throw(ConnectionError("offline")))
        try:
            read_brief(cfg, stakeholder, Path(tmp), service=broken)
            raise AssertionError("no saved copy should have been an error")
        except BriefUnavailable:
            pass                                                       # skipped and retried, never a generic digest
        (Path(tmp) / "bruce_haryali.md").write_text("saved brief", encoding="utf-8")
        assert read_brief(cfg, stakeholder, Path(tmp), service=broken) == ("saved brief", "cache")


def narrative_rules():
    card_ = card()
    never = FakeClient([reply("submit_digest", **GOOD)])
    short = write_narrative(never, "m", "too short", card_, lambda q: "{}")
    assert not short["complete"] and never.calls == 0                  # a tiny brief never even calls the AI

    unusable = write_narrative(FakeClient([reply("submit_digest", brief_usable=False)]), "m", LONG_BRIEF, card_, lambda q: "{}")
    assert not unusable["complete"] and "unusable" in unusable["reason"]

    ok = write_narrative(FakeClient([reply("run_sql", query="SELECT 1 FROM v_sales_daily"), reply("submit_digest", **GOOD)]),
                         "m", LONG_BRIEF, card_, lambda q: '{"rows":[]}')
    assert ok["complete"] and ok["steps"] == 2 and ok["attention"] == ["net_sales"]

    forever = FakeClient([reply("run_sql", query="SELECT 1 FROM v_sales_daily")])
    stuck = write_narrative(forever, "m", LONG_BRIEF, card_, lambda q: "{}")
    assert not stuck["complete"] and forever.calls == MAX_STEPS == 10   # the 10-step limit

    # the AI's answer is checked before it is used
    assert validate(dict(GOOD, insights=["a", "b", "c", "d"]))
    assert validate(dict(GOOD, headline="word " * 21))
    assert validate(dict(GOOD, actions=["a", "b", "c"]))
    assert validate(dict(GOOD, attention=["net_sales", "profit"]))
    assert validate(dict(GOOD, decision=""))
    assert validate(GOOD) == [] and validate({"brief_usable": False}) == []


def live_narrative():
    cfg = load_config()
    print("--- live AI run (queries are printed as they happen) ---")
    with get_ro_connection(cfg) as conn:
        narrative = write_narrative_with_db(make_client(cfg), cfg.groq_model, conn, live["brief"], card())
    print("--- end of live AI run ---")
    live["narrative"] = narrative
    assert narrative["steps"] <= MAX_STEPS
    assert narrative["complete"], narrative.get("reason")
    print("    headline:", narrative["headline"])
    print("    attention:", narrative["attention"], "| decision:", narrative["decision"])


def word_pages(path):
    """Page count from Word itself, or None if Word is not installed."""
    script = (f"$w = New-Object -ComObject Word.Application; $w.Visible = $false; "
              f"$d = $w.Documents.Open('{path}', $false, $true); $d.ComputeStatistics(2); $d.Close($false); $w.Quit()")
    run = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=120)
    return int(run.stdout.strip().splitlines()[-1]) if run.returncode == 0 and run.stdout.strip() else None


def docx_text(path):
    doc = Document(path)
    return doc, "\n".join(p.text for p in doc.paragraphs), "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)


def word_digest():
    with tempfile.TemporaryDirectory() as tmp:
        assert file_name(BRUCE, WEEK, D("2026-07-19")) == "bruce_haryali_2026-07-13_to_2026-07-19.docx"
        evil = write_digest(dict(BRUCE, name="../../Bad Name"), card(), dict(GOOD, complete=True), out_dir=tmp)
        assert evil.parent == Path(tmp).resolve() and ".." not in evil.name, evil

        doc, paras, tables = docx_text(write_digest(BRUCE, card(), dict(GOOD, complete=True), out_dir=tmp))
        headings = [p.text for p in doc.paragraphs if p.text in SECTION_ORDER]
        assert headings == ["Scorecard", "Headline", "Insights", "Causes", "Actions", "Decision needed"], headings
        assert "Needs attention" in tables                                   # flagged: a word, never colour alone
        assert "%" in tables and ("+" in tables or "-" in tables)           # signs kept for black and white
        assert len(doc.tables) == 1 and len(doc.tables[0].rows) == 7        # header + 6 scorecard rows

        flagged = {r.cells[0].text for r in doc.tables[0].rows if r.cells[4].text == "Needs attention"}
        assert "Net sales" in flagged and flagged <= {"Net sales", "Net sales target"}, flagged  # only what the AI marked

        _, paras2, _ = docx_text(write_digest(BRUCE, card(), {"complete": False}, "cache", out_dir=tmp))
        assert "Personalized analysis incomplete" in paras2 and "last saved copy" in paras2


def real_word_digest():
    path = write_digest(BRUCE, card(), live["narrative"])
    live["docx"] = path
    doc, paras, tables = docx_text(path)
    headings = [p.text for p in doc.paragraphs if p.text in SECTION_ORDER]
    assert headings[:2] == ["Scorecard", "Headline"] and "Decision needed" in headings
    pages = word_pages(path)
    print(f"    wrote {path}")
    print(f"    pages in Word: {pages if pages is not None else 'not checked (Word not available)'}")
    assert pages in (None, 1), f"the digest is {pages} pages; it must be one"


def email_digest():
    narrative = dict(GOOD, complete=True, headline="<script>alert(1)</script> & more")
    subject, html, text = build_email(BRUCE, card(), narrative)
    assert subject.startswith("AtliQ weekly digest:") and "2026" in subject
    assert "<script" not in html and "&lt;script&gt;" in html
    assert "<link" not in html and "<img" not in html and "http" not in html
    assert 'style="' in html and html.count("max-width:600px") == 1
    assert "Needs attention" in html and "Needs attention" in text
    for body in (html, text.upper()):
        positions = [body.index(s if body is html else s.upper()) for s in ["Scorecard", "Headline", "Insights", "Causes", "Actions", "Decision needed"]]
        assert positions == sorted(positions), "sections out of order"
    _, html2, text2 = build_email(BRUCE, card(), {"complete": False})
    assert "Personalized analysis incomplete" in html2 and "Personalized analysis incomplete" in text2 and "Insights" not in html2


check("Week completeness checked: validated against as_of_date.", week_rules)
check("Company scorecard calculated: Net Sales vs Target, Margin %, Margin $, Units, Impact.", scorecard_numbers)
check("Pre-AI breakdowns calculated: regional sales/margin/discount and category price/cost/units.", breakdowns)
check("Stakeholder brief retrieved from Google Docs API (or cache fallback).", brief_reading)
check("Narrative rules: tiny or unusable brief handled, answer validated, 10-step limit.", narrative_rules)
if "brief" in live:
    check("AI generated personalized narrative within 10-step limit.", live_narrative)
check("Word digest: file names, section order, text labels, incomplete and saved-copy notes.", word_digest)
if "narrative" in live:
    check("One-page Word digest generated at digests/<file>.docx.", real_word_digest)
check("Mobile-friendly HTML email scorecard and body rendered, same order as Word.", email_digest)

if failures:
    print(f"STATUS: Phase 4 NOT complete ({len(failures)} failed).")
    sys.exit(1)
print("STATUS: Phase 4 Complete.")
