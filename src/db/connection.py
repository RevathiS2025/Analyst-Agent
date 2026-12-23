"""Two MySQL logins: agent_ro for all reads and run_log writes, agent_ingest only for moving as_of_date."""
from contextlib import contextmanager

import mysql.connector

CONNECT_TIMEOUT_SECONDS = 5


class DbError(Exception):
    """A database problem, explained in plain English and without the password."""


@contextmanager
def _connect(db, label):
    try:
        conn = mysql.connector.connect(
            host=db.host, port=db.port, database=db.database,
            user=db.user, password=db.password,
            connection_timeout=CONNECT_TIMEOUT_SECONDS,
        )
    except mysql.connector.Error as e:
        raise DbError(f"Could not connect to MySQL as {label} ({db.user}@{db.host}:{db.port}): {e.msg}") from None
    try:
        yield conn
    finally:
        # Nothing is committed here: callers commit on purpose, so an error never half-writes.
        conn.close()


def get_ro_connection(cfg):
    """agent_ro: SELECT on the view and support tables, INSERT on run_log."""
    return _connect(cfg.ro_db, "agent_ro")


def get_ingest_connection(cfg):
    """agent_ingest: SELECT on sales_orders, SELECT and UPDATE on settings. Nothing else."""
    return _connect(cfg.ingest_db, "agent_ingest")
