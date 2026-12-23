"""Phase 5 "Done when" test. Run from the project folder: python -m tests.test_phase5

Live: ONE email with a Word attachment goes to TEST_INBOX through Gmail; the database is read, and run_log
is written only inside a transaction that is rolled back. The orchestrator runs against the real database
(read only) with a fake log, fake AI and fake mail, so no real recipient can be emailed.
"""
import json
import subprocess
import sys
import tempfile
from dataclasses import replace
from datetime import date
from pathlib import Path

from docx import Document

from src.config import ROOT, load_config
from src.db.connection import get_ro_connection
from src.db.run_log import RunLog, day_checked, digest_sent, force_error, sent_incidents
from src.email.sender import build_message, send_email
from src.orchestrator import Deps, run

failures = []
D = date.fromisoformat
cfg = load_config()
REAL = replace(cfg, test_inbox="")          # pretend TEST_INBOX is empty; every send below is fake
DAY = D("2026-07-13")                         # the ElectroHub USA incident, day 1
ANALYSIS = {"complete": True, "steps": 1, "evidence": "strong", "likely_cause": "ElectroHub USA placed no orders.",
            "evidence_summary": "No rows for ElectroHub USA that day.", "customer_impact": "One customer stopped.",
            "product_impact": "None."}
GOOD = dict(brief_usable=True, headline="One USA customer went quiet.", insights=["Only USA Retailer moved."],
            causes=["ElectroHub USA ordered nothing."], actions=["Call ElectroHub USA. Owner: Country Manager. By: Tuesday."],
            decision="Escalate to the USA Country Manager, or wait one day.", attention=["net_sales"])
BRUCE = {"name": "Bruce Haryali", "role": "CEO", "email": "bruce@example.com", "doc_link": ""}


def check(message, test):
    try:
        test()
        print("[PASS] " + message)
    except Exception as e:
        print(f"[FAIL] {message}  -> {type(e).__name__}: {e}")
        failures.append(message)


class FakeLog:
    def __init__(self):
        self.data = []

    def write(self, job, as_of, status, details):
        self.data.append((job, status, json.loads(json.dumps(details, default=str))))  # as the real table stores it

    def rows(self, job):
        return [(s, i) for j, s, i in self.data if j == job]


class FakeMail:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def __call__(self, to, cc, subject, html, text, attachment):
        if self.fail:
            return "ERROR", None, "fake failure"
        self.sent.append((to, cc, subject, attachment))
        return "OK", f"msg{len(self.sent)}", None


def fake_deps(log, mail, pending=(DAY,), start="2026-07-12", as_of="2026-07-19"):
    return Deps(advance=lambda c: (D(as_of), D(start), list(pending)), start_for=lambda c, a: D(start),
                investigate=lambda conn, inc: ANALYSIS, send=mail, stakeholders=lambda: [BRUCE],
                brief=lambda s: ("brief", "live"), narrate=lambda conn, brief, card: dict(GOOD, complete=True), log=log)


# ---- checks ----

def gmail_live():
    to = cfg.test_inbox
    assert to, "TEST_INBOX is empty in .env; this test must send only to your test inbox"
    path = Path(tempfile.mkdtemp()) / "phase5_test.docx"
    doc = Document()
    doc.add_paragraph("Phase 5 test attachment.")
    doc.save(path)
    status, msg_id, error = send_email(cfg, ["someone.real@example.com"], [], "Phase 5 test email",
                                       "<html><body><h1>Phase 5 test</h1><p>It works.</p></body></html>",
                                       "Phase 5 test. It works.", path)
    assert status == "OK" and msg_id, f"send failed: {error}"
    live["id"] = msg_id
    print(f"    Gmail accepted the email to {to}, message id {msg_id}")


def message_id():
    assert live["id"]

    class NoId:   # Gmail answers without an id -> ERROR
        def users(self): return self
        def messages(self): return self
        def send(self, **kw): return self
        def execute(self): return {}

    class Boom(NoId):
        def execute(self): raise TimeoutError("slow")

    assert send_email(cfg, ["a@x.com"], [], "s", "<p>h</p>", "t", service=NoId())[0] == "ERROR"
    status, msg_id, error = send_email(cfg, ["a@x.com"], [], "s", "<p>h</p>", "t", service=Boom())
    assert status == "ERROR" and msg_id is None and "TimeoutError" in error
    # the message shape: mixed > alternative(text, html) + docx; test mode sends only to TEST_INBOX
    path = Path(tempfile.mkdtemp()) / "a.docx"
    path.write_bytes(b"x")
    msg, rcpts = build_message(cfg, ["real@x.com"], ["boss@x.com"], "Hi", "<html><body>b</body></html>", "t", path)
    kinds = [p.get_content_type() for p in msg.walk()]
    assert kinds[:4] == ["multipart/mixed", "multipart/alternative", "text/plain", "text/html"], kinds
    assert msg.get_payload()[1].get_content_type().endswith("wordprocessingml.document")
    assert rcpts == [cfg.test_inbox] and "Cc" not in msg and "real@x.com" in msg["Subject"] and "boss@x.com" in msg["Subject"]
    real, _ = build_message(REAL, ["real@x.com"], ["boss@x.com"], "Hi", "<html><body>b</body></html>", "t")
    assert real["To"] == "real@x.com" and real["Cc"] == "boss@x.com" and real["Subject"] == "Hi"


def run_log_rows():
    with get_ro_connection(cfg) as conn:
        log = RunLog(cfg, conn)                                  # inside a transaction; rolled back below
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM run_log")
        rows_before = cur.fetchone()[0]                          # real runs may already have logged rows
        log.write("new_data", D("2026-10-04"), "OK", {"target_date": D("2026-10-04"), "error_message": None,
                                                      "from": D("2026-09-30"), "to": D("2026-10-04")})
        log.write("daily_check", D("2026-10-01"), "OK", {"target_date": D("2026-10-01"), "error_message": None,
                                                         "incidents": [{"incident_key": "k", "sent": True}]})
        log.write("weekly_digest", D("2026-10-04"), "ERROR", {"target_date": D("2026-10-04"), "error_message": "x",
                                                              "week_monday": D("2026-09-28"), "stakeholder": "B"})
        assert log.rows("new_data")[-1][1]["from"] == "2026-09-30"
        assert log.rows("daily_check")[-1][1]["incidents"][0]["incident_key"] == "k"
        assert log.rows("weekly_digest")[-1] == ("ERROR", log.rows("weekly_digest")[-1][1])
        for bad in (("lunch", "OK"), ("daily_check", "MAYBE")):
            try:
                log.write(bad[0], D("2026-10-01"), bad[1], {})
                raise AssertionError("bad value accepted")
            except ValueError:
                pass
        conn.rollback()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM run_log")
        assert cur.fetchone()[0] == rows_before, "test rows were not rolled back"


def duplicates():
    sent = {"incident_key": "USA/Retailer/combined", "sent": True}
    rows = [("OK", {"target_date": "2026-07-13", "incidents": [sent]}),
            ("OK", {"target_date": "2026-07-14", "test": True, "incidents": [sent]})]
    assert list(sent_incidents(rows, D("2026-07-13"))) == ["USA/Retailer/combined"]
    assert sent_incidents(rows, D("2026-07-14")) == {}          # a test send never blocks a real one
    assert day_checked(rows, D("2026-07-13")) and not day_checked(rows, D("2026-07-14"))
    wk = [("OK", {"week_monday": "2026-07-13", "stakeholder": "Bruce Haryali", "sent": True})]
    assert digest_sent(wk, D("2026-07-13"), "Bruce Haryali") and not digest_sent(wk, D("2026-07-13"), "Other")
    # the whole run: first run sends once, second run to the same real recipient sends nothing
    log, mail = FakeLog(), FakeMail()
    assert run(REAL, deps=fake_deps(log, mail), today=D("2026-12-23")) == 0
    first = len(mail.sent)
    assert first == 2, mail.sent                                   # one escalation + one digest
    assert run(REAL, deps=fake_deps(log, mail), today=D("2026-12-23")) == 0
    assert len(mail.sent) == first, "a real recipient was emailed twice"
    assert run(REAL, day=DAY, deps=fake_deps(log, mail), today=D("2026-12-23")) == 0 and len(mail.sent) == first


def force_rule():
    assert force_error("", True) and not force_error("a@x.com", True) and not force_error("", False)
    mail = FakeMail()
    assert run(REAL, force=True, deps=fake_deps(FakeLog(), mail)) == 2 and not mail.sent
    log = FakeLog()
    run(REAL, deps=fake_deps(log, mail), today=D("2026-12-23"))
    sends = len(mail.sent)
    # with TEST_INBOX set, --force redoes the day; the email still goes to the test inbox, never to real people
    assert run(cfg, day=DAY, force=True, deps=fake_deps(log, mail), today=D("2026-12-23")) == 0
    assert len(mail.sent) == sends + 1


def no_email():
    log, mail = FakeLog(), FakeMail(fail=True)    # any send would produce an ERROR row
    before = {p.name for p in (ROOT / "escalations").glob("*.docx")}
    assert run(REAL, no_email=True, deps=fake_deps(log, mail), today=D("2026-12-23")) == 0
    assert log.data == [], "--no-email recorded something"
    assert (ROOT / "escalations" / "USA_Retailer_2026-07-13.docx").exists()
    assert any(ROOT.joinpath("digests").glob("bruce_haryali_2026-07-13*.docx"))


def orchestrator():
    log, mail = FakeLog(), FakeMail()
    assert run(cfg, deps=fake_deps(log, mail), today=D("2026-12-23")) == 0
    jobs = [j for j, _, _ in log.data]
    assert jobs == ["daily_check", "weekly_digest"], jobs               # in this order
    day = log.data[0][2]
    assert day["incidents"][0]["sent"] and day["incidents"][0]["gmail_msg_id"] == "msg1" and day["test"]
    assert day["incidents"][0]["escalation_day"] == 1 and day["incidents"][0]["cc"] == []
    week = log.data[1][2]
    assert week["week_monday"] == "2026-07-13" and week["sent"] and week["brief_source"] == "live"
    # a failed day stops the later days; the digest still runs; a failure is logged as ERROR
    log2, mail2 = FakeLog(), FakeMail(fail=True)
    code = run(cfg, deps=fake_deps(log2, mail2, pending=[DAY, D("2026-07-14")]), today=D("2026-12-23"))
    assert code == 1
    days = [(i["target_date"], s) for j, s, i in log2.data if j == "daily_check"]
    assert days == [("2026-07-13", "ERROR")], days                      # 14 July was never started
    assert any(j == "weekly_digest" for j, _, _ in log2.data)
    # refusals
    assert run(cfg, day=D("2026-12-23"), deps=fake_deps(FakeLog(), FakeMail()), today=D("2026-12-23")) == 2
    assert run(cfg, week=D("2026-07-14"), deps=fake_deps(FakeLog(), FakeMail()), today=D("2026-12-23")) == 2


def scheduler():
    bat = (ROOT / "scripts" / "run_agent.bat").read_text()
    ps = (ROOT / "scripts" / "setup_scheduler.ps1").read_text()
    assert 'cd /d "%~dp0.."' in bat and "if not exist logs mkdir logs" in bat and "python main.py" in bat
    assert "$PSScriptRoot" in ps and "08:00" in ps and "Analyst_Agent_Daily" in ps
    assert "AI-Agent-AlitQ" not in bat + ps and "d:\\" not in (bat + ps).lower()
    cmd = ("$e=$null;[void][System.Management.Automation.Language.Parser]::ParseFile("
           f"'{ROOT / 'scripts' / 'setup_scheduler.ps1'}',[ref]$null,[ref]$e);if($e){{$e;exit 1}}")
    assert subprocess.run(["powershell", "-NoProfile", "-Command", cmd]).returncode == 0, "script has a syntax error"


live = {}
check("Gmail API client initialized; test email with attachment delivered to TEST_INBOX.", gmail_live)
if "id" in live:
    check("Gmail message ID captured and verified.", message_id)
check("run_log persistence verified: new_data, daily_check, weekly_digest logged with structured details.", run_log_rows)
check("Duplicate send prevention verified: re-send to real recipient blocked.", duplicates)
check("--force option permitted only when TEST_INBOX is configured.", force_rule)
check("--no-email option writes reports without triggering Gmail API or marking sent.", no_email)
check("Master orchestrator successfully runs daily check and weekly digest sequentially.", orchestrator)
check("Windows Task Scheduler script verified and ready for 8:00 AM execution.", scheduler)

if failures:
    print(f"STATUS: Phase 5 NOT complete ({len(failures)} failed).")
    sys.exit(1)
print("STATUS: Phase 5 Complete. All phases operational.")
