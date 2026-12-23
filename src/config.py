"""Load and check the 14 settings in .env before anything else runs."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

REQUIRED = [
    "MYSQL_HOST", "MYSQL_PORT", "MYSQL_DB",
    "MYSQL_USER", "MYSQL_PASSWORD",
    "MYSQL_INGEST_USER", "MYSQL_INGEST_PASSWORD",
    "GROQ_API_KEY", "GROQ_MODEL",
    "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN",
    "EMAIL_FROM",
]
# TEST_INBOX must be present, but empty means "send to the real recipients" (setup guide E1).
MAY_BE_EMPTY = ["TEST_INBOX"]


@dataclass(frozen=True)
class DbConfig:
    host: str
    port: int
    database: str
    user: str
    password: str = field(repr=False)


@dataclass(frozen=True)
class Config:
    ro_db: DbConfig
    ingest_db: DbConfig
    groq_model: str
    email_from: str
    test_inbox: str
    groq_api_key: str = field(repr=False)
    google_client_id: str = field(repr=False)
    google_client_secret: str = field(repr=False)
    google_refresh_token: str = field(repr=False)


def load_config(env_file=None):
    """Read .env (or env_file) and return a Config. Raises ValueError naming every problem."""
    load_dotenv(env_file or ROOT / ".env")

    missing = [k for k in REQUIRED if not os.getenv(k, "").strip()]
    missing += [k for k in MAY_BE_EMPTY if os.getenv(k) is None]
    if missing:
        raise ValueError("Missing or empty in .env: " + ", ".join(missing))

    port = os.environ["MYSQL_PORT"].strip()
    if not port.isdigit():
        raise ValueError("MYSQL_PORT in .env must be a number, got: " + port)

    def env(k):
        return os.environ[k].strip()

    def db(user_key, password_key):
        return DbConfig(env("MYSQL_HOST"), int(port), env("MYSQL_DB"), env(user_key), env(password_key))

    return Config(
        ro_db=db("MYSQL_USER", "MYSQL_PASSWORD"),
        ingest_db=db("MYSQL_INGEST_USER", "MYSQL_INGEST_PASSWORD"),
        groq_model=env("GROQ_MODEL"),
        email_from=env("EMAIL_FROM"),
        test_inbox=env("TEST_INBOX"),
        groq_api_key=env("GROQ_API_KEY"),
        google_client_id=env("GOOGLE_CLIENT_ID"),
        google_client_secret=env("GOOGLE_CLIENT_SECRET"),
        google_refresh_token=env("GOOGLE_REFRESH_TOKEN"),
    )
