# AtliQ Analyst Agent

A Python agent that checks AtliQ Hardware's sales every morning, tells the right owner when sales drop and
why, and sends each stakeholder a one-page weekly digest. A personal learning project from the Codebasics
Data Analytics Bootcamp.

**The rule:** code finds the problems and calculates every number. The AI only explains causes and writes words.

## What it does
- **Daily alert:** finds a market + channel down more than 30% against its normal weekday level, or a regular
  customer with no orders. An AI investigates with read-only SQL, then a half-page Word report goes by email to the
  owner. From day 2 of the same issue the next level up is copied.
- **Weekly digest:** a one-page scorecard (net sales vs last week and target, margin, units, money impact) written
  to each stakeholder's own brief, which is read from a Google Doc.
- **Safe by design:** a run log stops repeat sends, a failed day is retried before later days, one copy runs at a
  time, and a test mode sends everything to one inbox.

## How it works
`Task Scheduler (8 AM)` -> `main.py` -> find new data -> detect problems (code) -> route to owner (code) ->
AI explains (Groq, read-only SQL) -> Word report + email -> send with Gmail API -> record in `run_log`.
See [docs/Project_Overview.docx](docs/Project_Overview.docx) for the business story and workflow diagram.

## Layout
| Path | Purpose |
|---|---|
| `main.py`, `src/orchestrator.py` | the daily run and its command-line flags |
| `src/detector/` | baselines, drops, zero-order customers, owners and escalation |
| `src/ai/` | Groq client, SQL guard, investigator loop |
| `src/digest/`, `src/reports/` | weekly scorecard, narrative, Word and email builders |
| `src/context/` | reads each stakeholder's brief from Google Docs |
| `src/email/`, `src/db/` | Gmail sender, database connections, run log |
| `tests/` | one "done when" test per phase (`python -m tests.test_phase1` ... `test_phase5`) |
| `data/` | Gold-layer SQL and the data dictionary |
| `prd.md`, `scope.md`, `tasks.md` | the specification the agent was built from |

## Running it
Needs Python, MySQL with the Gold layer loaded, a Groq key and a Google OAuth refresh token. Copy `.env.example`
to `.env` and `stakeholders.example.csv` to `stakeholders.csv`, then fill them in. Neither file is committed.

```
python main.py --scan [--day YYYY-MM-DD]   detection only, changes nothing
python main.py --day YYYY-MM-DD            replay one day
python main.py --week YYYY-MM-DD           replay one week (the Monday)
python main.py --no-email                  write files, send nothing, record nothing
python main.py --force                     redo work (only with TEST_INBOX set)
```

## Status
Tested end to end with test emails only (every email goes to `TEST_INBOX`); not used with real recipients.

This repository is also the app's public home page for its Google sign-in screen. The privacy policy is in
[PRIVACY.md](PRIVACY.md) and the terms of service are in [TERMS.md](TERMS.md).
