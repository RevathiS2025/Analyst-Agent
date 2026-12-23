"""Phase 1 "Done when" test. Run from the project folder: python -m tests.test_phase1"""
import os
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path

from src.config import MAY_BE_EMPTY, REQUIRED, ROOT, load_config
from src.db.check_permissions import run_checks
from src.utils.lock import SingleInstance

NEEDED = ["mysql-connector-python", "python-dotenv", "groq", "python-docx",
          "google-api-python-client", "google-auth"]
FORBIDDEN = ["pandas", "langchain", "crewai", "llama-index", "sqlalchemy"]

failures = []


def check(passed, message, detail=""):
    print(("[PASS] " if passed else "[FAIL] ") + message + ("" if passed else f"  -> {detail}"))
    if not passed:
        failures.append(message)


def installed(name):
    try:
        metadata.version(name)
        return True
    except metadata.PackageNotFoundError:
        return False


def run_child(code, env=None):
    """Run a small Python snippet as a separate process from the project folder."""
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=60)


def test_dependencies():
    in_venv = sys.prefix != sys.base_prefix
    missing = [p for p in NEEDED if not installed(p)]
    extra = [p for p in FORBIDDEN if installed(p)]
    check(in_venv and not missing and not extra,
          "Virtual environment and dependencies verified.",
          f"in venv: {in_venv}, missing: {missing}, forbidden installed: {extra}")


def test_config():
    try:
        cfg = load_config()
        ok = True
        detail = ""
    except ValueError as e:
        ok, detail = False, str(e)

    clean_env = {k: v for k, v in os.environ.items() if k not in REQUIRED + MAY_BE_EMPTY}
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / ".env"
        # Secrets must never appear when the config is printed. Unique fake values make that checkable.
        secrets = {k: f"SECRET_{k}" for k in ["MYSQL_PASSWORD", "MYSQL_INGEST_PASSWORD", "GROQ_API_KEY",
                                              "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN"]}
        all_keys = {k: secrets.get(k, "plain") for k in REQUIRED + MAY_BE_EMPTY}
        all_keys["MYSQL_PORT"] = "3306"
        env_file.write_text("\n".join(f"{k}={v}" for k, v in all_keys.items()))
        masked = run_child(
            "from src.config import load_config\n"
            f"text = repr(load_config(r'{env_file}'))\n"
            f"print([s for s in {list(secrets.values())!r} if s in text])\n", env=clean_env)
        if masked.stdout.strip() != "[]":
            ok, detail = False, "secrets visible in repr(config): " + (masked.stdout + masked.stderr).strip()

        env_file.write_text("\n".join(f"{k}=x" for k in REQUIRED + MAY_BE_EMPTY if k != "GROQ_API_KEY")
                            .replace("MYSQL_PORT=x", "MYSQL_PORT=3306"))
        child = run_child(
            "from src.config import load_config\n"
            "try:\n"
            f"    load_config(r'{env_file}')\n"
            "    print('NO ERROR')\n"
            "except ValueError as e:\n"
            "    print(e)\n", env=clean_env)
    if "GROQ_API_KEY" not in child.stdout:
        ok, detail = False, "missing GROQ_API_KEY was not reported: " + (child.stdout + child.stderr).strip()
    check(ok, "Environment variables validated from .env.", detail)
    return cfg if ok else None


def test_permissions(cfg):
    results = run_checks(cfg)
    failed = [d for d, p in results if not p]
    ro_reads = [d for d, p in results if d.startswith("agent_ro can")]
    ro_denied = [d for d, p in results if d.startswith("agent_ro is refused")]
    ingest = [d for d, p in results if d.startswith("agent_ingest")]

    check(not any(d in failed for d in ro_reads),
          "agent_ro connection successful: SELECT on v_sales_daily, targets_daily, owners, settings, run_log.",
          [d for d in ro_reads if d in failed])
    check(not any(d in failed for d in ro_denied),
          "agent_ro permission boundary enforced: Access denied to sales_orders and settings UPDATE.",
          [d for d in ro_denied if d in failed])
    check(not any(d in failed for d in ingest),
          "agent_ingest connection successful: SELECT on sales_orders, UPDATE test on settings (rolled back).",
          [d for d in ingest if d in failed])
    check(not any(d.startswith("No data changed") for d in failed),
          "No data changed by the permission checks: as_of_date and run_log row count unchanged.",
          [d for d in failed if d.startswith("No data changed")])


def test_lock():
    second = "from src.utils.lock import SingleInstance\nwith SingleInstance():\n    print('GOT LOCK')\n"
    with SingleInstance():
        blocked = run_child(second)
    released = run_child(second)
    ok = (blocked.returncode == 1 and "already running" in blocked.stdout
          and released.returncode == 0 and "GOT LOCK" in released.stdout)
    check(ok, "Single-instance lock acquired, collision blocked second process, and lock cleanly released.",
          f"while held: exit {blocked.returncode} {blocked.stdout.strip()!r}; "
          f"after release: exit {released.returncode} {released.stdout.strip()!r} {released.stderr.strip()!r}")


def main():
    test_dependencies()
    cfg = test_config()
    if cfg:
        try:
            test_permissions(cfg)
        except Exception as e:  # e.g. MySQL not running: report it instead of a traceback
            check(False, "Database permission checks ran.", e)
    else:
        check(False, "Database permission checks ran.", "skipped because .env is not valid")
    test_lock()

    if failures:
        print(f"STATUS: Phase 1 NOT complete ({len(failures)} failed).")
        sys.exit(1)
    print("STATUS: Phase 1 Complete.")


if __name__ == "__main__":
    main()
