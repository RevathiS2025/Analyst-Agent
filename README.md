# AI Analyst Agent

An AI agent that checks a hardware company's sales every morning, tells the right owner when sales drop and
why, and sends each stakeholder a one-page weekly digest. A personal project.

**The rule:** code finds the problems and calculates every number. The AI only explains causes and writes words.

## Demo

https://github.com/user-attachments/assets/0bafb573-e867-437a-bc46-d2080060c155

[Read the post on LinkedIn](https://lnkd.in/p/gc-zzwVt)

## About this project

I built an AI analyst agent. It checks sales every morning, so nobody has to open a dashboard.

I am learning AI by building with it.

This project showed me where AI fits and where it does not.

1. Code finds the drop and does the math.
2. AI runs read only queries and explains the likely cause.
3. AI guesses when you let it. I told it to stop at what the data shows.
4. The market owner gets a short report by email.

Built with Python, MySQL, Groq and Claude Code.

The 2 minute demo runs on sample data.

AI works fast, but it still needs someone to check its work.

P.S. What would you hand to an AI agent first: reports, emails or data checks?

#AIAgents #GenAI #DataAnalytics #Python #ClaudeCode #AnalystAgent

## What it does
- **Daily alert:** finds a market + channel down more than 30% against its normal weekday level, or a regular
  customer with no orders. An AI investigates with read-only SQL, then a half-page Word report goes by email to the
  owner. From day 2 of the same issue the next level up is copied.
- **Weekly digest:** a one-page scorecard (net sales vs last week and target, margin, units, money impact) written
  to each stakeholder's own brief, which is read from a Google Doc.
- **Safe by design:** a run log stops repeat sends, a failed day is retried before later days, one copy runs at a
  time, and a test mode sends everything to one inbox.

## Why it exists
A key customer can stop ordering or a market can slip 40%, and the company often finds out at month end, when
the revenue is gone. A CEO does not have time to open dashboards every morning. This agent watches the data
every day, stays silent when all is well, and tells the right person the same morning when it is not.

**Example.** In July 2026 one USA retail customer, ElectroHub USA, placed no orders for a week. Company sales
looked calm (about 6% down) while North America was down 28%. The agent flags the USA Retailer drop on day 1,
emails the owner a short report naming the customer, and puts the North America move in the CEO's Monday digest.

Where it applies: sales operations in retail, FMCG, B2B distribution and e-commerce, and any workflow of the kind
"find the problem with rules, explain it with AI, tell the right owner".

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
| `data/` | the source data: Silver and Gold SQL files and the data dictionary. See [data/README.md](data/README.md) |
| `prd.md`, `scope.md`, `tasks.md` | the specification the agent was built from |

## Running it
Needs Python, MySQL with both SQL files from [data/](data/README.md) imported, a Groq key and a Google OAuth refresh token. Copy `.env.example`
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
