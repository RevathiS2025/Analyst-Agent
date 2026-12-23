"""Task 5.3: the whole morning run, in order. Code decides what happens; the AI only writes words.

Days are processed oldest first and stop at the first failed day. The weekly digest runs after that,
whatever happened to the daily checks. Each step is printed in plain English.
"""
from dataclasses import dataclass
from datetime import date
from typing import Callable

from src.ai.client import make_client
from src.ai.investigator import investigate_with_db
from src.cli import check_day, read_as_of
from src.context.google_docs import BriefUnavailable, load_stakeholders, read_brief
from src.db.connection import get_ro_connection
from src.db.run_log import RunLog, day_checked, digest_sent, force_error, sent_incidents
from src.detector.escalation import build_alerts
from src.digest.calendar import auto_week, check_week_arg, sunday_of
from src.digest.metrics import scorecard
from src.digest.narrative import write_narrative_with_db
from src.email.sender import send_email
from src.ingest.freshness import advance_as_of_date, read_run_log, starting_date
from src.reports import email_digest, email_escalation
from src.reports.docx_digest import write_digest
from src.reports.docx_escalation import write_escalation


@dataclass
class Deps:
    """Everything the run touches outside the database. Tests swap these for fakes."""
    advance: Callable        # (cfg) -> (as_of, start, pending days)
    start_for: Callable      # (cfg, as_of) -> starting date, for replays
    investigate: Callable    # (conn, incident) -> analysis
    send: Callable           # (to, cc, subject, html, text, attachment) -> (status, msg_id, error)
    stakeholders: Callable   # () -> list of stakeholders
    brief: Callable          # (stakeholder) -> (text, source); may raise BriefUnavailable
    narrate: Callable        # (conn, brief_text, card) -> narrative
    log: RunLog


def real_deps(cfg):
    client = make_client(cfg)
    return Deps(
        advance=lambda c: advance_as_of_date(c),
        start_for=lambda c, as_of: starting_date(read_run_log(c)[0], as_of),
        investigate=lambda conn, inc: investigate_with_db(client, cfg.groq_model, conn, inc),
        send=lambda to, cc, subject, html, text, att: send_email(cfg, to, cc, subject, html, text, att),
        stakeholders=load_stakeholders,
        brief=lambda s: read_brief(cfg, s),
        narrate=lambda conn, brief, card: write_narrative_with_db(client, cfg.groq_model, conn, brief, card),
        log=RunLog(cfg))


def _deliver(ctx, to, cc, subject, html, text, path):
    """Send (or skip with --no-email). Returns (sent, msg_id, error)."""
    if ctx.no_email:
        print(f"    --no-email: not sending to {', '.join(to)}. File saved: {path}")
        return False, None, None
    where = f"{ctx.cfg.test_inbox} (TEST_INBOX; meant for {', '.join(to)})" if ctx.cfg.test_inbox else ", ".join(to)
    print(f"    Sending email to {where} ...")
    status, msg_id, error = ctx.deps.send(to, cc, subject, html, text, path)
    print(f"    {'Sent. Gmail message id ' + msg_id if status == 'OK' else 'FAILED: ' + str(error)}")
    return status == "OK", msg_id, error


@dataclass
class Ctx:
    cfg: object
    conn: object
    deps: Deps
    start: date = None
    no_email: bool = False
    force: bool = False


# ---- one day ----

def process_day(ctx, d):
    """True when the day finished OK (even with nothing found)."""
    log, test = ctx.deps.log, bool(ctx.cfg.test_inbox)
    print(f"Checking {d} ({d:%A}) ...")
    already = {} if ctx.force else sent_incidents(log.rows("daily_check"), d)
    entries, errors = [], []
    try:
        incidents = build_alerts(ctx.conn, d, ctx.start)
        if incidents is None:
            print("  Fewer than 4 weeks of history before this day, so nothing can be compared. Nothing to report.")
            incidents = []
        print(f"  {len(incidents)} issue(s) found." if incidents else "  No sales drop or stopped customer found.")
        for inc in incidents:
            key = f"{inc['market']}/{inc['channel']}/{inc['kind']}"
            if key in already:
                print(f"  {key}: already emailed on an earlier run. Not sending again.")
                entries.append(already[key])
                continue
            print(f"  {inc['market']} / {inc['channel']}: day {inc['escalation_day']}, owner {inc['owner']['name']}.")
            analysis = ctx.deps.investigate(ctx.conn, inc)
            path = write_escalation(inc, analysis)
            subject, html, text = email_escalation.build_email(inc, analysis)
            to, cc = [inc["owner"]["email"]], [c["email"] for c in inc["cc"]]
            sent, msg_id, error = _deliver(ctx, to, cc, subject, html, text, path)
            if error:
                errors.append(f"{key}: {error}")
            entries.append({"incident_key": key, "kind": inc["kind"], "market": inc["market"],
                            "channel": inc["channel"], "customers": list(inc["customers"]),
                            "escalation_day": inc["escalation_day"], "recipient": to[0], "cc": cc,
                            "report_path": str(path), "gmail_msg_id": msg_id, "sent": sent})
    except Exception as e:  # a failed day must be logged and stop the run, never crash it
        errors.append(f"{type(e).__name__}: {e}")
        print(f"  ERROR: {errors[-1]}")

    if ctx.no_email:
        print("  --no-email: nothing recorded in run_log, so this day is checked again on the next real run.")
    else:
        ctx.deps.log.write("daily_check", d, "ERROR" if errors else "OK",
                           {"target_date": d, "error_message": "; ".join(errors) or None, "incidents": entries,
                            **({"test": True} if test else {})})
    return not errors


# ---- one week ----

def process_week(ctx, monday):
    """True when every stakeholder was handled. One person failing never blocks the others."""
    sunday, test = sunday_of(monday), bool(ctx.cfg.test_inbox)
    print(f"Weekly digest for {monday} to {sunday} ...")
    card = scorecard(ctx.conn, monday)
    rows = ctx.deps.log.rows("weekly_digest")
    all_ok = True
    for s in ctx.deps.stakeholders():
        info = {"target_date": sunday, "week_monday": monday, "stakeholder": s["name"], "recipient": s["email"],
                "report_path": None, "gmail_msg_id": None, "sent": False, "brief_source": None, "error_message": None}
        if test:
            info["test"] = True
        print(f"  {s['name']}:")
        if not ctx.force and digest_sent(rows, monday, s["name"]):
            print("    Already sent for this week. Not sending again.")
            continue
        try:
            brief, info["brief_source"] = ctx.deps.brief(s)
            narrative = ctx.deps.narrate(ctx.conn, brief, card)
            path = write_digest(s, card, narrative, info["brief_source"])
            info["report_path"] = str(path)
            subject, html, text = email_digest.build_email(s, card, narrative, info["brief_source"])
            info["sent"], info["gmail_msg_id"], error = _deliver(ctx, [s["email"]], [], subject, html, text, path)
            info["error_message"] = error
        except BriefUnavailable as e:
            info["error_message"] = str(e)
            print(f"    Skipped: {e}")
        except Exception as e:
            info["error_message"] = f"{type(e).__name__}: {e}"
            print(f"    ERROR: {info['error_message']}")
        failed = bool(info["error_message"])
        all_ok &= not failed
        if not ctx.no_email:
            ctx.deps.log.write("weekly_digest", sunday, "ERROR" if failed else "OK", info)
    return all_ok


# ---- the run ----

def run(cfg, day=None, week=None, no_email=False, force=False, deps=None, today=None):
    """Exit code: 0 all fine, 1 something failed, 2 the request was refused."""
    today = today or date.today()
    error = force_error(cfg.test_inbox, force)
    if error:
        print("Refused: " + error)
        return 2
    deps = deps or real_deps(cfg)
    if cfg.test_inbox:
        print(f"TEST MODE: every email goes to {cfg.test_inbox} only, and test runs never mark days as done.")

    with get_ro_connection(cfg) as conn:
        ctx = Ctx(cfg, conn, deps, no_email=no_email, force=force)
        if day or week:  # a replay of one day or one week
            as_of = read_as_of(conn)
            ctx.start = deps.start_for(cfg, as_of)
            error = check_day(day, as_of, today) if day else check_week_arg(week, as_of, today)
            if error:
                print("Refused: " + error)
                return 2
            if day and not force and day_checked(deps.log.rows("daily_check"), day):
                print(f"{day} was already checked and emailed. Use --force (with TEST_INBOX) to redo it.")
                return 0
            return 0 if (process_day(ctx, day) if day else process_week(ctx, week)) else 1

        print("Step 1: look for new sales data.")
        as_of, ctx.start, pending = deps.advance(cfg)
        print("Step 2: daily checks, oldest day first.")
        ok = True
        for d in pending:
            if not process_day(ctx, d):
                print(f"Stopping: {d} failed. Later days wait until it succeeds.")
                ok = False
                break
        print("Step 3: weekly digest.")
        monday = auto_week(ctx.start, as_of)
        if monday:
            ok &= process_week(ctx, monday)
        else:
            print("  No new complete week to report.")
        print("Finished." if ok else "Finished with errors. See above.")
        return 0 if ok else 1
