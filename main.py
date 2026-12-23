"""AtliQ Morning Digest Agent. Run with no arguments for the daily 8 AM job.

  python main.py --scan [--day YYYY-MM-DD]   detection only, changes nothing
  python main.py --day YYYY-MM-DD            replay one day
  python main.py --week YYYY-MM-DD           replay one week (give the Monday)
  python main.py --no-email                  write the files, send nothing, record nothing
  python main.py --force                     redo work already done (only with TEST_INBOX set)
"""
import argparse
import sys
from datetime import date

from src.config import load_config
from src.db.connection import DbError
from src.utils.lock import SingleInstance


def _iso(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a date like 2026-09-30")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scan", action="store_true")
    p.add_argument("--day", type=_iso, metavar="YYYY-MM-DD")
    p.add_argument("--week", type=_iso, metavar="YYYY-MM-DD")
    p.add_argument("--no-email", action="store_true")
    p.add_argument("--force", action="store_true")
    a = p.parse_args(argv)

    if a.scan:  # read-only: no lock, no AI, no email
        from src.cli import main as scan
        return scan(["--scan"] + (["--day", str(a.day)] if a.day else []))
    if a.day and a.week:
        p.error("use --day or --week, not both")

    with SingleInstance():
        try:
            from src.orchestrator import run
            return run(load_config(), a.day, a.week, a.no_email, a.force)
        except (DbError, ValueError) as e:
            print("Error: " + str(e))
            return 1


if __name__ == "__main__":
    sys.exit(main())
