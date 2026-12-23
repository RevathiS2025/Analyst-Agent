"""Task 4.1: which Monday-to-Sunday week is complete, and which --week requests are allowed."""
from datetime import date, timedelta


def sunday_of(monday):
    return monday + timedelta(days=6)


def previous_week(monday):
    return monday - timedelta(days=7)


def latest_complete_week(as_of):
    """Monday of the newest week whose Sunday is on or before as_of."""
    monday = as_of - timedelta(days=as_of.weekday())
    return monday if sunday_of(monday) <= as_of else previous_week(monday)


def auto_week(start, as_of):
    """The week to send automatically, or None. It must have ended after the starting date
    (older weeks are history, replayed only with --week) and be complete."""
    monday = latest_complete_week(as_of)
    return monday if sunday_of(monday) > start else None


def check_week_arg(monday, as_of, today=None):
    """Error message for a --week request that is not allowed, else None."""
    today = today or date.today()
    if monday.weekday() != 0:
        return f"--week {monday} is a {monday:%A}. Give the Monday of the week."
    sunday = sunday_of(monday)
    if sunday > as_of:
        return f"--week {monday} ends on {sunday}, after as_of_date {as_of}. The week is not complete yet."
    if sunday >= today:
        return f"--week {monday} is not over yet. The agent never reports on today."
    return None
