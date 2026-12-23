"""Task 2.1 rules, tested with fake dates (no database, nothing written).
Run: python -m tests.test_freshness
"""
from datetime import date

from src.ingest.freshness import pending_days, starting_date, target_date

D = date.fromisoformat

# as_of_date never goes past yesterday, and never backwards
assert target_date(D("2026-10-04"), D("2026-12-21"), D("2026-09-30")) == D("2026-10-04")   # orders end first
assert target_date(D("2026-10-04"), D("2026-10-02"), D("2026-09-30")) == D("2026-10-02")   # yesterday is the cap
assert target_date(D("2026-10-04"), D("2026-09-29"), D("2026-09-30")) == D("2026-09-30")   # never backwards
assert target_date(D("2026-09-30"), D("2026-12-21"), D("2026-09-30")) == D("2026-09-30")   # nothing newer

# first run starts at the stored date; later runs use the earliest logged 'from'
assert starting_date([], D("2026-09-30")) == D("2026-09-30")
assert starting_date([D("2026-09-30"), D("2026-10-04")], D("2026-10-04")) == D("2026-09-30")

# history up to the starting date is never pending; 1-4 Oct are
first_run = pending_days(D("2026-09-30"), D("2026-10-04"), set())
assert first_run == [D("2026-10-01"), D("2026-10-02"), D("2026-10-03"), D("2026-10-04")]

# a day with no OK check stays pending, even when as_of_date did not move
retry = pending_days(D("2026-09-30"), D("2026-10-04"), {D("2026-10-01"), D("2026-10-03")})
assert retry == [D("2026-10-02"), D("2026-10-04")]
assert pending_days(D("2026-09-30"), D("2026-09-30"), set()) == []

print("[PASS] Ingest date rules: capped at yesterday, never backwards, history skipped, failed day stays pending.")
