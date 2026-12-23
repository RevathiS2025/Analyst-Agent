# Implementation Tasks: AtliQ Morning Digest Agent

This document defines the complete, atomic, dependency-phased implementation plan for the **AtliQ Morning Digest Agent**.

### Core Architecture & Operating Principles
1. **Separation of Concerns:** Plain Python code identifies anomalies, calculates all metrics, enforces boundaries, and decides recipient routing. The AI only investigates root causes and writes explanatory narrative.
2. **Persistence Boundary:** The database (`settings.as_of_date` and `run_log`) is the sole system of record. No external state files or local ledgers are permitted.
3. **Safety & Permissions:** The AI connects strictly via `agent_ro` (read-only). Advancing `as_of_date` is performed exclusively by deterministic code using `agent_ingest`.
4. **Execution Flow:** 5 dependency phases where each phase builds strictly upon the verified completion of prior phases.

---

## Phase 1: Project Setup and Database Connection

### Task 1.1: Virtual Environment and Dependency Specification
- **Dependencies:** None
- **Target Files:** `requirements.txt`, `.gitignore`
- **Description:** Establish the Python virtual environment and lock required runtime dependencies without third-party agent frameworks or data manipulation libraries.
- **Details:**
  - Create `requirements.txt` containing strictly:
    - `mysql-connector-python>=8.0.33`
    - `python-dotenv>=1.0.0`
    - `groq>=0.9.0`
    - `python-docx>=1.1.0`
    - `google-api-python-client>=2.100.0`
    - `google-auth>=2.23.0`
  - Explicit architectural constraint: forbid `pandas`, `langchain`, `crewai`, `llamaindex`, or ORMs.
  - Create `.gitignore` to exclude `.venv/`, `.env`, `__pycache__/`, `escalations/*.docx`, `digests/*.docx`, `logs/`, `context/cache/` (saved copies of private stakeholder briefs), `.agent.lock`, and temporary scratch files.
- **Verification:** Create `.venv` on Windows, run `pip install -r requirements.txt`, and verify `pip list` confirms exact package dependencies.

---

### Task 1.2: Environment Configuration and Validation
- **Dependencies:** Task 1.1
- **Target Files:** `.env.example`, `src/config.py`
- **Description:** Implement centralized environment variable validation ensuring all 14 required keys exist before runtime starts.
- **Details:**
  - Create `.env.example` with exact variable names:
    - `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DB`
    - `MYSQL_USER`, `MYSQL_PASSWORD` (`agent_ro` credentials)
    - `MYSQL_INGEST_USER`, `MYSQL_INGEST_PASSWORD` (`agent_ingest` credentials)
    - `GROQ_API_KEY`, `GROQ_MODEL`
    - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`
    - `EMAIL_FROM`, `TEST_INBOX`
  - Implement `src/config.py` using `python-dotenv`:
    - Validate presence and non-empty values for all required keys.
    - Provide typed accessor functions/dataclasses for database, Groq, and Google configurations.
    - Ensure sensitive credentials (passwords, tokens, keys) are masked when printed or serialized in logs.
- **Verification:** Unit test loading a dummy `.env`, asserting a descriptive `ValueError` is raised when any required key is missing.

---

### Task 1.3: Dual Database Connection Managers
- **Dependencies:** Task 1.2
- **Target Files:** `src/db/connection.py`
- **Description:** Build dual context managers for MySQL connections: read-only access for agent operations and ingest access for advancing dates.
- **Details:**
  - Implement `get_ro_connection()`:
    - Connects to MySQL host `127.0.0.1:3306`, database `atliq_digest` using `MYSQL_USER` (`agent_ro`) and `MYSQL_PASSWORD`.
    - Enforces read-only connection autocommit settings where applicable.
  - Implement `get_ingest_connection()`:
    - Connects using `MYSQL_INGEST_USER` (`agent_ingest`) and `MYSQL_INGEST_PASSWORD`.
    - Used strictly for advancing `settings.as_of_date`.
  - Provide proper resource cleanup, connection timeouts (5 seconds), and exception translation into clean application errors.
- **Verification:** Script opens and cleanly closes both connections against MySQL instance.

---

### Task 1.4: Database Permissions and Read Verification
- **Dependencies:** Task 1.3
- **Target Files:** `src/db/check_permissions.py`
- **Description:** Validate exact table-level and view-level permissions for both database user profiles.
- **Details:**
  - Run every write test (`INSERT` on `run_log`, `UPDATE` on `settings`) inside a transaction and `ROLLBACK`, so the check never changes real data. For `settings`, `UPDATE` to the current value.
  - As `agent_ro`:
    - Confirm `SELECT` works on: `v_sales_daily`, `targets_daily`, `owners`, `settings`, `run_log`.
    - Confirm `INSERT` works on: `run_log` (rolled back).
    - Confirm `SELECT` is forbidden and rejected by MySQL on Silver tables (e.g., `sales_orders`, `dim_customer`).
    - Confirm `UPDATE`/`DELETE` on `settings` is rejected.
  - As `agent_ingest`:
    - Confirm `SELECT` works on `sales_orders` and `settings`.
    - Confirm `UPDATE` works on `settings` (rolled back).
    - Confirm `INSERT` on `run_log` is rejected (all logging goes through `agent_ro`).
    - Confirm access to other Silver tables is restricted as designed.
- **Verification:** Running `src/db/check_permissions.py` asserts all expected grants pass and unauthorized queries trigger permission denied errors. Afterwards `settings.as_of_date` and the `run_log` row count are unchanged.

---

### Task 1.5: Single-Instance Process Lock
- **Dependencies:** Task 1.2
- **Target Files:** `src/utils/lock.py`
- **Description:** Implement a process-level mutual exclusion lock to guarantee that only one instance of the agent can run at a time.
- **Details:**
  - Use Windows file locking via `msvcrt.locking` on a designated `.agent.lock` file in the project root.
  - Implement as a context manager `with SingleInstance():`.
  - If another process holds the lock, fail immediately with exit code 1 and log a plain English error: `"Agent is already running. Exiting."`.
  - Ensure the lock is automatically released upon normal completion or unhandled exception.
- **Verification:** Run a test script in the background holding the lock; attempt to launch a second instance and verify immediate exit with lock error.

---

### Phase 1 "Done when" Test
```powershell
python -m tests.test_phase1
```
**Done Criteria:**
- Output displays:
  - `[PASS] Virtual environment and dependencies verified.`
  - `[PASS] Environment variables validated from .env.`
  - `[PASS] agent_ro connection successful: SELECT on v_sales_daily, targets_daily, owners, settings, run_log.`
  - `[PASS] agent_ro permission boundary enforced: Access denied to sales_orders and settings UPDATE.`
  - `[PASS] agent_ingest connection successful: SELECT on sales_orders, UPDATE test on settings (rolled back).`
  - `[PASS] No data changed by the permission checks: as_of_date and run_log row count unchanged.`
  - `[PASS] Single-instance lock acquired, collision blocked second process, and lock cleanly released.`
  - `STATUS: Phase 1 Complete.`
- Terminal exit code is `0`.

---

## Phase 2: New-Data Step and Drop Detection with No AI

### Task 2.1: Ingest Date Advance Engine (`as_of_date` Step)
- **Dependencies:** Task 1.3, Task 1.4
- **Target Files:** `src/ingest/freshness.py`
- **Description:** Check newly available complete days in `sales_orders` and advance `settings.as_of_date` up to yesterday.
- **Details:**
  - Use `agent_ingest` only to read `sales_orders` and to update `settings`. `agent_ingest` has no grant on `run_log`, so every `run_log` row is written with `agent_ro`.
  - Query `SELECT MAX(date) AS newest_order_date FROM sales_orders;`.
  - Query current `as_of_date` from `settings` table.
  - Determine `yesterday` based on the system local date at execution time.
  - Determine target date: `min(newest_order_date, yesterday)`.
  - Rule: If `target_date > current_as_of_date`, first write the `new_data` row to `run_log` (via `agent_ro`, `details` = `{"from": current_as_of_date, "to": target_date}`), then update `settings.as_of_date = target_date`. Logging first means the starting date is never lost, even if the update or a later step fails.
  - Rule: If `target_date <= current_as_of_date`, make no changes; log `new_data` with `{"from": current_as_of_date, "to": current_as_of_date}`.
  - Starting date: the `from` value of the earliest `new_data` row in `run_log`. If there is no `new_data` row yet, this is the first run and the starting date is the stored `as_of_date`.
  - First-run safeguard: days up to and including the starting date (initially `2026-09-30`) are history. They never trigger automatic alerts; replay them only with `--day`.
  - Pending daily checks are worked out from `run_log`, not from this run's date change: every date after the starting date, up to `as_of_date`, that has no `daily_check` row with `status = OK`, in date order. A day that failed on an earlier run is still pending, so it is retried even when `as_of_date` does not move.
  - Example with the demo data: the first run moves `as_of_date` from `2026-09-30` to `2026-10-04` (orders end there), so 1-4 Oct are checked in order.
- **Verification:** Unit tests with mocked `sales_orders` dates and `run_log` rows verifying that `as_of_date` never exceeds yesterday, that the `new_data` row is written before the update, that days up to the starting date are never pending, and that a day with only an `ERROR` `daily_check` row stays pending on the next run.

---

### Task 2.2: Historical Baseline Calculation Engine
- **Dependencies:** Task 1.3, Task 2.1
- **Target Files:** `src/detector/baseline.py`
- **Description:** Compute 4-week same-weekday historical median net sales for market/channel and customer baselines.
- **Details:**
  - For candidate evaluation date $D$:
    - Determine historical comparison dates: $D - 7$, $D - 14$, $D - 21$, $D - 28$ calendar days.
    - Verify that all 4 dates fall inside the dataset (not before its first order date) and are $\le \text{as\_of\_date}$. If fewer than 4 comparison weeks exist in the data, skip detection for date $D$. This test is about dates in the dataset, not about each market or customer.
    - For each market/channel or customer, a comparison date with no rows in `v_sales_daily` counts as $0.00, not as a missing week.
  - Implement pure Python median calculation:
    - Sort 4 historical net sales values $[v_1, v_2, v_3, v_4]$.
    - Median $= (v_2 + v_3) / 2.0$.
  - Enforce baseline qualification threshold: baseline must be $\ge \$5,000.00$. If median $< \$5,000.00$, the entity is exempt from drop alerts.
- **Verification:** Unit tests with controlled historical value sets verifying 4-week requirement, median calculation, $\$5,000$ threshold filtering, and that a comparison day with no rows is counted as $0.00 (for example `[0, 6000, 7000, 8000]` gives a median of $6,500).

---

### Task 2.3: Market + Channel Drop Detector
- **Dependencies:** Task 2.2
- **Target Files:** `src/detector/market_channel.py`
- **Description:** Detect material net sales drops for each market and channel combination on a given date.
- **Details:**
  - Build the list of (market, channel) pairs to check from the 4 comparison weekdays, not from date $D$. A pair with no sales at all on $D$ has no row that day and would otherwise be missed (a 100% drop).
  - Query historical sales for each pair across the 4 comparison weekdays (missing day = $0.00).
  - Query `v_sales_daily` using `agent_ro` for actual net sales grouped by `market` and `channel` on date $D$. A pair with no row on $D$ has actual net sales of $0.00.
  - Calculate 4-week median baseline for each (market, channel).
  - Apply threshold: baseline $\ge \$5,000$.
  - Trigger drop condition: `(baseline - actual) / baseline > 0.30`.
    - Strict boundary: a drop of exactly $30.0\%$ does NOT trigger. Only strictly greater than $30\%$ triggers.
  - Emit structured event: `market`, `channel`, `date`, `baseline_net_sales`, `actual_net_sales`, `drop_pct`, `drop_dollars`.
- **Verification:** Test against historical days in `v_sales_daily` verifying correct identification of drops exceeding 30% and exclusion of 30.0% or sub-$5k baselines. A unit test with a pair that has a qualifying baseline and no rows on $D$ must report a 100% drop.

---

### Task 2.4: Zero-Order Customer Detector
- **Dependencies:** Task 2.2
- **Target Files:** `src/detector/customer_drop.py`
- **Description:** Identify customers with zero orders on date $D$ whose normal same-weekday baseline is at least $5,000.
- **Details:**
  - Derive customer baseline universe:
    - Query distinct customers from `v_sales_daily` who had orders on **any** of the 4 comparison weekdays ($D - 7, D - 14, D - 21, D - 28$), with their market and channel.
    - Compute each customer's 4-week same-weekday median net sales, counting a comparison day with no orders as $0.00.
    - Filter to customers where median baseline $\ge \$5,000$.
  - Derive observed orders on date $D$:
    - Query customers present in `v_sales_daily` on date $D$.
  - Identify zero-order customers:
    - Customers in the qualified baseline universe who have **zero rows** (no orders) in `v_sales_daily` on date $D$.
  - Strict rule: a customer with reduced or down orders ($> 0$) does NOT trigger a standalone customer alert. Only zero orders qualifies.
  - Emit structured event: `customer`, `market`, `channel`, `date`, `baseline_net_sales`, `actual_net_sales=0.0`.
- **Verification:** Test on date $D$ verifying customers with no orders are detected, customers with partial orders are ignored, and customers with baseline $< \$5,000$ are excluded.

---

### Task 2.5: Alert Combination and Incident Keying
- **Dependencies:** Task 2.3, Task 2.4
- **Target Files:** `src/detector/aggregator.py`
- **Description:** Merge coincident market/channel drops and customer drop alerts on the same date into unified incidents.
- **Details:**
  - Incident grouping rules:
    - If a market+channel drop AND one or more zero-order customer events occur on the same date, market, and channel: combine into **one alert**, naming the customer(s).
    - If only zero-order customer(s) occur: generate a standalone customer alert for that market and channel.
    - If only market+channel drop occurs (without zero-order customers): generate a market/channel alert.
  - Define deterministic incident key:
    - Combined / Market+Channel: `incident_key = f"{market}:{channel}"`
    - Standalone Customer: `incident_key = f"{market}:{channel}:{customer}"`
  - Each incident also carries `customers` (the zero-order customers it names; empty for a plain market+channel drop). The key names the report file; continuity uses the matching rule below, so an issue that changes shape between days does not restart at day 1.
  - Same-issue rule (used by Task 2.6 to compare with day $D - 1$): two incidents are the same issue when their market and channel match **and** either both are market+channel drops (combined or plain), or they name at least one customer in common. Examples: a standalone alert for customer X on Monday and a combined alert naming X on Tuesday are the same issue (Tuesday is day 2). A market+channel drop on Monday and a standalone alert for X on Tuesday are different issues.
- **Verification:** Unit tests verifying that overlapping market/channel and customer drops produce a single merged incident object containing customer details, and that the same-issue rule matches each example above.

---

### Task 2.6: Owner Resolution and Escalation Level Determination
- **Dependencies:** Task 2.5
- **Target Files:** `src/detector/escalation.py`
- **Description:** Resolve alert recipients from `owners` and determine consecutive-day escalation levels using `run_log`.
- **Details:**
  - Recipient lookup hierarchy against `owners` table:
    1. Exact match on `market` and `channel`.
    2. If no match, match on `market` (with channel `NULL` or empty).
    3. If no match, match on `region` head.
  - `run_log.details` format. This task defines it and Task 5.2 writes it. `details` is one JSON object per row:
    - Every row: `{"target_date": "YYYY-MM-DD", "error_message": null}`; `new_data` rows add `from` and `to` (Task 2.1).
    - `daily_check` rows add `incidents`: a list with one entry per incident found that day (an empty list when nothing fired). Each entry has `incident_key`, `market`, `channel`, `customers`, `escalation_day` (number, or `"unconfirmed"`), `recipient`, `cc`, `report_path`, `gmail_msg_id`, `sent` (true only when Gmail returned a message ID).
    - `weekly_digest` rows add `week_monday`, `stakeholder`, `recipient`, `report_path`, `gmail_msg_id`, `sent`, `brief_source` (`live` or `cache`).
    - Never store credentials, tokens or full email bodies.
  - A `daily_check` row with `status = OK` is the record that the day was checked, including the days where nothing fired. That is what lets the next day tell "issue gone" apart from "day not checked".
  - Consecutive-day escalation tracking:
    - Read the latest `daily_check` row for calendar date $D - 1$ and look for an incident that is the same issue (Task 2.5 rule).
    - Same issue found in an `OK` row: today's escalation day = that incident's `escalation_day` + 1.
    - `OK` row for $D - 1$ with no matching incident: today is day 1.
    - $D - 1$ is on or before the starting date (Task 2.1) and so was never checked: run the deterministic detection for $D - 1$ again (read-only, no AI, no email) and use the result. If that cannot be done, the level is `"unconfirmed"`.
    - Day 1: Send to resolved owner. Copy list is empty.
    - Day 2: Send to resolved owner. Copy the next level up in hierarchy once (market/channel $\rightarrow$ market manager; market manager $\rightarrow$ regional head; regional head $\rightarrow$ no copy).
    - Day 3 and later: Keep original owner and single copy recipient. Do not climb further up the management chain.
  - Safe fallback: If prior day check failed (`status = ERROR`) or continuity cannot be proved from `run_log`, mark escalation level as `"unconfirmed"` and do not invent an escalation level. Sequential processing (Task 5.3) means $D$ normally runs only after $D - 1$ is `OK`, so this is rare.
  - For an `"unconfirmed"` level, send to the resolved owner and copy the next level up, as on day 2. This is the safest choice: the person above is never left out if the issue really did continue. The report says the level is unconfirmed.
- **Verification:** Unit tests simulating day 1, day 2, and day 3 consecutive runs verifying recipient and CC list resolution; a standalone-then-combined case reaching day 2; and an `ERROR` row on $D - 1$ giving `"unconfirmed"`.

---

### Task 2.7: CLI `--scan` Interface and Date Enforcement
- **Dependencies:** Task 2.6
- **Target Files:** `src/cli.py`
- **Description:** Implement CLI command `--scan` and date argument validation flags.
- **Details:**
  - Parse CLI arguments:
    - `--scan`: run detection on target date, print detected drops, zero-order customers, baselines, and owners in a formatted console table. Modifies no state, runs no AI, sends no email.
    - `--day YYYY-MM-DD`: evaluate a specific day.
  - Strict date boundaries:
    - Reject `--day` if requested date is greater than `settings.as_of_date`.
    - Reject `--day` if requested date equals today's local date.
- **Verification:** Run `python -m src.cli --scan --day 2026-09-30` from terminal and verify formatted output without side-effects.

---

### Phase 2 "Done when" Test
```powershell
python -m tests.test_phase2
```
**Done Criteria:**
- Output displays:
  - `[PASS] Ingest date step verified: sales_orders boundary checked against yesterday.`
  - `[PASS] 4-week same-weekday median baseline calculated accurately.`
  - `[PASS] Sub-$5k baselines and exact 30.0% drops successfully excluded.`
  - `[PASS] Market+channel drops >30% correctly detected.`
  - `[PASS] Zero-order customers detected from absent sales view rows.`
  - `[PASS] Coincident alerts merged into combined incident naming customers.`
  - `[PASS] Market+channel with no sales on the day reported as a 100% drop.`
  - `[PASS] Pending days worked out from run_log: history skipped, failed day still pending.`
  - `[PASS] Recipient hierarchy and Day 1/Day 2 escalation resolved from owners and run_log, including a standalone-then-combined issue.`
  - `[PASS] CLI --scan outputs formatted anomaly report without database writes or AI calls.`
  - `STATUS: Phase 2 Complete.`
- Terminal exit code is `0`.

---

## Phase 3: The AI Investigation Loop and the Escalation Report

### Task 3.1: Groq Client Integration and Rate-Limit Resiliency
- **Dependencies:** Task 1.2
- **Target Files:** `src/ai/client.py`
- **Description:** Implement the Groq API wrapper with exponential backoff and rate-limit handling for free-tier quotas.
- **Details:**
  - Initialize Groq SDK client using `GROQ_API_KEY` and model `GROQ_MODEL` (default: `openai/gpt-oss-120b`).
  - Implement rate-limit resilience:
    - Catch Groq API 429 rate limit exceptions.
    - Parse the `retry-after` duration from error headers/body.
    - Sleep for the specified duration plus 1.0s jitter.
    - Retry up to 3 times before raising a descriptive API error.
  - Implement payload compactness: keep system and user messages concise to stay well under the 8,000 tokens/minute rate limit.
- **Verification:** Mock a 429 response, asserting that retry sleep triggers and succeeds on subsequent mock response.

---

### Task 3.2: SQL Tool Sandbox and Query Validator
- **Dependencies:** Task 1.3, Task 1.4
- **Target Files:** `src/ai/sql_tool.py`
- **Description:** Build the secure SQL execution tool for the AI, validating queries before running them against MySQL.
- **Details:**
  - Expose a single tool to the model: `run_sql(query: str)`.
  - Enforce validation rules on the raw SQL string:
    - Exactly one `SELECT` statement (reject semicolons, chained statements).
    - Query must target ONLY the view `v_sales_daily`. Reject any query containing other tables or views.
    - Must not contain modification statements (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, etc.).
  - Enforce runtime constraints:
    - Cap output rows at 30 rows (append `LIMIT 30` or truncate result set in Python).
    - Query timeout: 3.0 seconds maximum.
    - Execute strictly using `agent_ro` connection.
  - Observability: Print every AI query and execution duration to terminal in plain English before returning results.
- **Verification:** Unit test with valid and malicious queries (`SELECT * FROM sales_orders;`, `DROP TABLE...`, multi-statement queries), confirming only approved `SELECT` queries on `v_sales_daily` execute.

---

### Task 3.3: AI Investigation Loop Engine
- **Dependencies:** Task 3.1, Task 3.2
- **Target Files:** `src/ai/investigator.py`
- **Description:** Autonomous investigation loop where AI runs queries to find root causes of detected drops.
- **Details:**
  - Build custom agent loop (no third-party frameworks).
  - Inject context: column list, metric definitions, and formulas from `data_dictionary.md`.
  - Guide initial step: compare target day to the same weekday last week, first by customer, then by product variant.
  - Step limit: enforce a maximum of 8 turns for drop investigation.
  - Model makes single tool call per turn (`run_sql`).
  - Terminal tool: `submit_investigation(likely_cause, evidence_summary, customer_impact, product_impact)`.
  - Validation: Validate submitted answer against required fields and word limits.
  - Safe fallback: If AI fails, exceeds step limit, or times out, return factual drop metrics with cause set to `"Analysis incomplete"`. If evidence is partial, qualify as partial rather than claiming proven causation.
- **Verification:** Run investigation for a known historical drop incident and verify the model executes sequential queries and submits structured root causes.

---

### Task 3.4: Escalation Word Document Generator
- **Dependencies:** Task 2.5, Task 3.3
- **Target Files:** `src/reports/docx_escalation.py`
- **Description:** Generate half-page Word reports for drop escalations using `python-docx`.
- **Details:**
  - File naming:
    - Combined / Market+Channel: `escalations/<market>_<channel>_<date>.docx`
    - Standalone Customer: `escalations/<market>_<channel>_<customer>_<date>.docx`
    - Sanitize all path components to prevent invalid characters or directory traversal.
  - Document structure:
    - Title: Escalation Incident Report (Market, Channel, Date)
    - Metadata box: Severity, Escalation Level (e.g., Day 1, Day 2), Resolved Owner, CC recipient.
    - Summary Table: Metric scorecard (Baseline, Actual, Drop %, Impact $) with red highlighting on negative variance.
    - Root Cause Analysis: AI investigation findings or "Analysis incomplete" notice.
    - Evidence Table: Breakdown by top affected customers or products.
  - Accessibility & Color styling:
    - Red for drops/attention, Blue for headers.
    - Pair every color with an explicit textual indicator (`-35% (Needs attention)`).
  - Target length: strictly half a page.
- **Verification:** Generate `.docx` file for test incident; inspect document in Word or docx parser to verify layout, table structure, and length.

---

### Task 3.5: Escalation HTML and Plain-Text Email Formatter
- **Dependencies:** Task 3.4
- **Target Files:** `src/reports/email_escalation.py`
- **Description:** Build phone-friendly HTML and plain-text email bodies matching the escalation Word report.
- **Details:**
  - Single-column HTML layout with inline CSS styles only (no external CSS, scripts, or remote images).
  - Content and section ordering identical to the Word report:
    1. Incident Summary & Escalation badge.
    2. Anomaly scorecard table.
    3. Root cause explanation and evidence.
    4. Actionable next steps for owner.
  - Text-based accessibility: Apply color inline (red: `#D32F2F`, blue: `#1976D2`) with adjacent textual indicators.
  - Plain-text alternative formatted with clean Markdown-style dividers and tables.
- **Verification:** Render sample escalation email; validate HTML against email client standards and verify plain-text formatting.

---

### Phase 3 "Done when" Test
```powershell
python -m tests.test_phase3
```
**Done Criteria:**
- Output displays:
  - `[PASS] Groq API client initialized; rate limit retry logic verified.`
  - `[PASS] SQL tool sandbox verified: 3s timeout, 30-row cap, v_sales_daily isolation enforced.`
  - `[PASS] Unauthorized SQL queries successfully blocked by validator.`
  - `[PASS] AI investigation loop ran within 8-step limit; logged queries to console in plain English.`
  - `[PASS] Escalation Word document generated at escalations/<file>.docx (~0.5 page).`
  - `[PASS] Phone-friendly HTML email body and matching plain-text alternative rendered with inline styles.`
  - `STATUS: Phase 3 Complete.`
- Terminal exit code is `0`.

---

## Phase 4: The Stakeholder Context and the Weekly Digest

### Task 4.1: Week Completeness and Calendar Boundary Evaluation
- **Dependencies:** Task 2.1
- **Target Files:** `src/digest/calendar.py`
- **Description:** Evaluate whether the latest Monday-to-Sunday week is complete and validate `--week` replay arguments.
- **Details:**
  - Define week boundary: Monday 00:00:00 to Sunday 23:59:59.
  - Check completeness: A week is complete if and only if that week's Sunday $\le \text{settings.as\_of\_date}$.
  - First-run safeguard: Do not automatically send historical weekly digests on initial agent startup. A week is sent automatically only when its Sunday is after the starting date (Task 2.1) and on or before `as_of_date`, and it has no `weekly_digest` row with `sent = true` for that stakeholder. With the demo data, the first automatic digest is the week of 28 Sep to 4 Oct 2026; earlier weeks need `--week`.
  - Implement CLI argument `--week YYYY-MM-DD` (where argument is the Monday date):
    - Compute the corresponding Sunday: $\text{Monday} + 6 \text{ days}$.
    - Reject with error if that week's Sunday $> \text{settings.as\_of\_date}$.
    - Reject with error if date falls in the future.
- **Verification:** Unit tests verifying week boundary calculations, completeness checks, and rejection of incomplete weeks.

---

### Task 4.2: Company-Wide Scorecard and Breakdown Calculation Engine
- **Dependencies:** Task 1.3, Task 4.1
- **Target Files:** `src/digest/metrics.py`
- **Description:** Calculate company-wide weekly scorecard and dimensional breakdowns entirely in deterministic Python code.
- **Details:**
  - Query `v_sales_daily` using `agent_ro` for the complete target week and prior week:
    - Total Net Sales
    - Gross Margin Dollars
    - Gross Margin Percentage ($= \sum \text{gross\_margin} / \sum \text{net\_sales} \times 100$)
    - Total Units Sold
    - Week-over-week changes for each metric.
  - Net sales target comparison:
    - Query `targets_daily` for net sales targets for all 7 days of the target week across all regions.
    - Sum to calculate company weekly target.
    - Compare actual net sales vs target.
    - **Strict rule:** Do NOT invent targets for margin %, margin $, or units. Only net sales has a target.
  - Money impact calculation:
    - Weekly impact $= \text{gross margin dollars (this week)} - \text{gross margin dollars (last week)}$.
    - Projected monthly impact $= \text{weekly margin change} \times 52 / 12$.
  - Pre-AI regional breakdown:
    - Week-over-week Net Sales, Gross Margin %, Discount % by region.
  - Pre-AI category breakdown:
    - Week-over-week Price per Unit, Cost per Unit, Units by category.
- **Verification:** Run calculations against known week in database and assert values match manual SQL verification.

---

### Task 4.3: Stakeholder Registry and Google Docs API Integration
- **Dependencies:** Task 1.2
- **Target Files:** `src/context/google_docs.py`, `stakeholders.csv`
- **Description:** Read stakeholder briefs from private Google Docs via Google Docs API with local caching fallback.
- **Details:**
  - Create `stakeholders.csv` with columns: `name,role,email,doc_link`.
    - Initial row: Bruce Haryali, CEO, `bruce@atliq-demo.com`, Google Doc URL.
    - Seeding Bruce's context: Store starting text in `context/bruce_context.md`.
  - Extract Google Doc ID from `doc_link` URL.
  - Authenticate using `google-auth` with refresh token:
    - Use `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`.
    - Scopes: `https://www.googleapis.com/auth/documents.readonly`.
    - No interactive prompt, no token files.
  - Fetch document body using `google-api-python-client`.
  - Fallback & Caching:
    - Cache downloaded brief to `context/cache/<sanitized_name>.md`.
    - If Google Docs API fails, load cached copy and log fallback in plain English.
    - If no cache exists, skip stakeholder, log error, and retry on next run. Never send generic digest.
- **Verification:** Unit test with mocked Docs API and local cache fallback; verify extraction of brief text.

---

### Task 4.4: Stakeholder-Tailored AI Narrative Generator
- **Dependencies:** Task 3.1, Task 4.2, Task 4.3
- **Target Files:** `src/digest/narrative.py`
- **Description:** Generate personalized digest narratives based on stakeholder briefs without altering calculated metrics.
- **Details:**
  - Execute tailored AI prompt per stakeholder with a 10-step turn limit.
  - Provide AI with:
    - Pre-calculated company scorecard and dimensional breakdowns.
    - Individual stakeholder brief from Google Doc.
    - Formula reference from `data_dictionary.md`.
  - AI writes fixed schema:
    1. Headline (one concise sentence).
    2. Up to 3 key insights.
    3. Root causes supported by data evidence.
    4. Up to 2 recommended actions.
    5. Primary decision needed.
    6. Scorecard attention flags (which metrics need attention according to brief).
  - Validation: Verify word limits and required sections.
  - Fallback: If brief is unusable or contradictory, output factual scorecard with narrative set to `"Personalized analysis incomplete"`.
- **Verification:** Run narrative generation with sample brief and verify generated output adheres to schema and constraints.

---

### Task 4.5: Weekly Digest Word Document Generator
- **Dependencies:** Task 4.2, Task 4.4
- **Target Files:** `src/reports/docx_digest.py`
- **Description:** Generate exactly one-page Word weekly digest report using `python-docx`.
- **Details:**
  - File naming: `digests/<name>_<monday>_to_<sunday>.docx` (e.g., `digests/bruce_haryali_2026-09-21_to_2026-09-27.docx`).
  - Strict section ordering:
    1. Scorecard Table: Net Sales vs Target, Margin %, Margin $, Units, WoW change, Monthly Impact.
    2. Headline.
    3. Insights (max 3 bullet points).
    4. Root Causes.
    5. Actions (max 2 bullet points).
    6. Decision Needed.
    7. Analysis Status / Caveats (if incomplete).
  - Formatting constraints:
    - Strictly one physical page.
    - Scorecard coloring: Green (above target / better than last week), Red (below target / marked by brief), Blue (neutral).
- **Verification:** Generate `.docx` for test week; verify section ordering, table layout, and single-page constraint.

---

### Task 4.6: Weekly Digest HTML and Plain-Text Email Formatter
- **Dependencies:** Task 4.5
- **Target Files:** `src/reports/email_digest.py`
- **Description:** Generate phone-friendly HTML email and plain-text alternative for weekly digest.
- **Details:**
  - Mobile-responsive single-column HTML with inline CSS.
  - Small, clean scorecard table with colored numeric pills and clear text signs (`+` / `-`).
  - Section ordering strictly identical to Word document.
  - Readable on mobile phone within 2 minutes.
  - Plain-text alternative formatted with clear ASCII hierarchy.
- **Verification:** Render digest HTML and plain-text; verify table structure, responsive styling, and accessibility.

---

### Phase 4 "Done when" Test
```powershell
python -m tests.test_phase4
```
**Done Criteria:**
- Output displays:
  - `[PASS] Week completeness checked: validated against as_of_date.`
  - `[PASS] Company scorecard calculated: Net Sales vs Target, Margin %, Margin $, Units, Impact.`
  - `[PASS] Pre-AI breakdowns calculated: regional sales/margin and category price/cost.`
  - `[PASS] Stakeholder brief retrieved from Google Docs API (or cache fallback).`
  - `[PASS] AI generated personalized narrative within 10-step limit.`
  - `[PASS] One-page Word digest generated at digests/<file>.docx.`
  - `[PASS] Mobile-friendly HTML email scorecard and body rendered.`
  - `STATUS: Phase 4 Complete.`
- Terminal exit code is `0`.

---

## Phase 5: Email, Run Log and the Daily Schedule

### Task 5.1: Gmail API Client and Email Dispatcher
- **Dependencies:** Task 1.2
- **Target Files:** `src/email/sender.py`
- **Description:** Send HTML emails with Word attachments via the Gmail API with test redirection safeguards.
- **Details:**
  - Authenticate using Google OAuth with refresh token:
    - Scope: `https://www.googleapis.com/auth/gmail.send`.
    - Sender: `EMAIL_FROM`.
  - Construct MIME multipart message:
    - Root: `multipart/mixed`
    - Alternative body: `multipart/alternative` containing plain text and HTML.
    - Attachment: Word document (`.docx`) with proper MIME type (`application/vnd.openxmlformats-officedocument.wordprocessingml.document`).
  - Safety redirection:
    - If `TEST_INBOX` is set in `.env`, reroute all emails to `TEST_INBOX`, clearly documenting intended recipient and CC list in the subject/header.
  - Delivery confirmation rule:
    - An email counts as sent (`status = OK`) ONLY when Gmail API returns a message ID (`id`).
    - Any error, timeout, or missing ID is treated as `status = ERROR`.
- **Verification:** Send test email to `TEST_INBOX` with attachment; verify receipt, body rendering, and returned message ID.

---

### Task 5.2: Structured Run Log Persistence and Replay Safeguards
- **Dependencies:** Task 1.3, Task 5.1
- **Target Files:** `src/db/run_log.py`
- **Description:** Implement audit logging in `run_log` and prevent duplicate delivery to real recipients.
- **Details:**
  - Write records to `run_log` table:
    - Columns: `run_id`, `run_at`, `job`, `as_of_date`, `status`, `details`.
    - Permitted `job` values: `new_data`, `daily_check`, `weekly_digest`.
    - Permitted `status` values: `OK`, `ERROR`.
  - Structured JSON encoding for `details`: use exactly the format defined in Task 2.6. Never log credentials, passwords, or tokens.
  - Write every row with the `agent_ro` connection (the only login with `INSERT` on `run_log`).
  - Deduplication and idempotency rules:
    - Before sending, query `run_log` to verify whether the report was already sent with `status = OK`.
    - Never re-send an email to a real recipient.
    - `--force` flag: Allow resending ONLY when `TEST_INBOX` is configured; refuse to resend if `TEST_INBOX` is empty.
    - `--no-email` flag: Generate reports and files on disk, but bypass Gmail dispatch and do not record as sent.
  - Sequential daily check enforcement:
    - If a daily check fails (`ERROR`), subsequent daily checks are blocked until resolved.
    - Weekly digest processing runs independently if complete-week data is available.
- **Verification:** Unit test recording `run_log` rows, querying delivery history, and enforcing resend guards.

---

### Task 5.3: Master Orchestrator and Unified CLI
- **Dependencies:** Task 1.5, Task 2.7, Task 3.5, Task 4.6, Task 5.2
- **Target Files:** `src/orchestrator.py`, `main.py`
- **Description:** Tie all components into a robust daily execution pipeline supporting CLI inspection and replay options.
- **Details:**
  - Implement master workflow in `main.py`:
    1. Acquire `SingleInstance` process lock.
    2. Check environment and database connections.
    3. Run `new_data` job: evaluate and advance `settings.as_of_date` up to yesterday.
    4. Process pending days (Task 2.1: every day after the starting date, up to `as_of_date`, without an `OK` `daily_check` row) in strict chronological order. This includes days that failed on an earlier run:
       - Run drop and zero-order detection.
       - Run AI investigation loop.
       - Generate escalation Word report and email body.
       - Dispatch email (or respect `--no-email`).
       - Record result in `run_log`.
       - If daily check fails, halt daily processing for subsequent days.
    5. Check weekly digest eligibility:
       - If latest Monday-Sunday week is complete and not yet digested:
         - Calculate company scorecard and breakdowns.
         - For each stakeholder in `stakeholders.csv`: fetch brief, generate AI narrative, generate Word report, dispatch email, log result.
         - Individual stakeholder failure does not block remaining stakeholders.
    6. Release process lock.
  - CLI Flags:
    - Default (no args): 8:00 AM daily scheduled run.
    - `--scan`: detection only, dry run.
    - `--day YYYY-MM-DD`: replay single day.
    - `--week YYYY-MM-DD`: replay single week.
    - `--no-email`: write files without sending.
    - `--force`: redo work (permitted only with `TEST_INBOX`).
  - Observability: Print every step, SQL query, and outcome in plain English to console.
- **Verification:** Run `python main.py --scan`, `python main.py --day 2026-09-30 --no-email`, and verify sequential execution.

---

### Task 5.4: Windows Task Scheduler Automation
- **Dependencies:** Task 5.3
- **Target Files:** `scripts/run_agent.bat`, `scripts/setup_scheduler.ps1`
- **Description:** Provide automated Windows Task Scheduler deployment running daily at 8:00 AM.
- **Details:**
  - Create `scripts/run_agent.bat`:
    - Set the working directory to the project root from the script's own location: `cd /d "%~dp0.."` (works when the path contains spaces, such as `d:\Code basics\Analyst Agent`).
    - Create `logs\` if it does not exist: `if not exist logs mkdir logs`.
    - Activate `.venv\Scripts\activate.bat`.
    - Execute `python main.py >> logs\agent_daily.log 2>&1`.
  - Create `scripts/setup_scheduler.ps1`:
    - Work out the batch file path from the script's own folder; never hardcode a project path:
      ```powershell
      $bat = Join-Path $PSScriptRoot 'run_agent.bat'
      schtasks /create /tn "AtliQ_Morning_Digest_Agent" /tr "`"$bat`"" /sc daily /st 08:00 /f
      ```
    - The extra quotes around `$bat` keep a path with spaces in one piece.
  - Document manual inspection and trigger commands.
- **Verification:** Execute batch runner directly and test registering the task in Windows Task Scheduler. Run `schtasks /query /tn "AtliQ_Morning_Digest_Agent" /v` and check that "Task To Run" shows the full quoted path of `run_agent.bat` inside this project.

---

### Phase 5 "Done when" Test
```powershell
python -m tests.test_phase5
```
**Done Criteria:**
- Output displays:
  - `[PASS] Gmail API client initialized; test email with attachment delivered to TEST_INBOX.`
  - `[PASS] Gmail message ID captured and verified.`
  - `[PASS] run_log persistence verified: new_data, daily_check, weekly_digest logged with structured details.`
  - `[PASS] Duplicate send prevention verified: re-send to real recipient blocked.`
  - `[PASS] --force option permitted only when TEST_INBOX is configured.`
  - `[PASS] --no-email option writes reports without triggering Gmail API or marking sent.`
  - `[PASS] Master orchestrator successfully runs daily check and weekly digest sequentially.`
  - `[PASS] Windows Task Scheduler script verified and ready for 8:00 AM execution.`
  - `STATUS: Phase 5 Complete. All phases operational.`
- Terminal exit code is `0`.
