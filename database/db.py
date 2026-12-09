"""SQLite access: connection settings, initialisation, transactions and PIN checks."""
from __future__ import annotations

import hashlib
import hmac
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA secure_delete = ON")  # forgotten values are overwritten on disk
    return conn


def init_db(path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    """Take the write lock up front so check-then-insert is atomic across processes."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 50_000).hex()


def authenticate(conn: sqlite3.Connection, customer_id: str, pin: str) -> bool:
    row = conn.execute("SELECT pin_salt, pin_hash FROM customers WHERE customer_id=?",
                       (customer_id,)).fetchone()
    return bool(row) and hmac.compare_digest(hash_pin(pin, row["pin_salt"]), row["pin_hash"])
