"""Groq request allowance and usage records.

The team may send at most 50 requests to Groq in total. Each request is booked here BEFORE it is sent, so retries, failures
and crashes all count and two processes cannot both take the last one. Only when no connection could be opened at all, so that
nothing left the computer, is the booking given back (status NOT_SENT).

A counter on one computer cannot see the others. The limit therefore holds in one of two ways:
 - one shared installation (one server, one usage file): give it a share of 50 in config/groq_allowance.json
 - separate installations: each gets a named share, and the shares may not add up to more than 50
In both cases no installation can exceed its share, so the total cannot exceed 50. What code cannot prevent is someone
deleting the usage file, reusing a share name on a second computer, or calling Groq outside this project; `merge()` detects
the second one from the exported summaries.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from config.settings import ROOT

TEAM_MAX = 50
SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
  n INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, epoch REAL NOT NULL, model TEXT NOT NULL, purpose TEXT NOT NULL,
  status TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER, reasoning_tokens INTEGER, cached_tokens INTEGER,
  estimated_input INTEGER, latency_s REAL, error TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class AllowanceError(RuntimeError):
    """No request may be sent. The message says why and what to do."""


def load_allowance(path: Path | None = None) -> dict:
    path = path or ROOT / "config" / "groq_allowance.json"
    try:
        a = json.loads(path.read_text(encoding="utf-8"))
        limit, shares = a["team_limit"], a["shares"]
        numbers = [limit, *shares.values()]
    except (OSError, ValueError, KeyError, AttributeError) as e:
        raise AllowanceError(f"{path.name} cannot be read ({type(e).__name__}). No Groq requests will be sent.") from e
    if any(type(x) is not int or x < 0 for x in numbers):
        raise AllowanceError(f"{path.name}: the limit and the shares must be whole numbers of 0 or more.")
    if limit > TEAM_MAX or sum(shares.values()) > limit:
        raise AllowanceError(f"{path.name}: shares add up to {sum(shares.values())}, the team limit is {limit} and may not exceed {TEAM_MAX}. No Groq requests will be sent.")
    return a


class UsageTracker:
    def __init__(self, installation: str | None = None, db: Path | str | None = None, allowance: Path | None = None, exports: Path | None = None):
        a = load_allowance(allowance)
        self.name = (installation if installation is not None else os.getenv("SERVICEMATE_INSTALLATION", "")).strip()
        self.team_limit = a["team_limit"]
        if self.name not in a["shares"]:
            raise AllowanceError(f"Set SERVICEMATE_INSTALLATION in .env to this computer's share: {', '.join(a['shares'])}. Use a different name on every computer.")
        self.limit = a["shares"][self.name]
        self.exports = exports or ROOT / "usage"
        self.path = Path(db or os.getenv("SERVICEMATE_USAGE_DB") or ROOT / "data" / "api_usage.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._open() as c:
            c.executescript(SCHEMA)
            c.execute("INSERT OR IGNORE INTO meta VALUES ('ledger_id', ?)", (uuid.uuid4().hex[:12],))
            c.execute("INSERT OR IGNORE INTO meta VALUES ('installation', ?)", (self.name,))
            owner = c.execute("SELECT value FROM meta WHERE key='installation'").fetchone()[0]
            self.ledger_id = c.execute("SELECT value FROM meta WHERE key='ledger_id'").fetchone()[0]
        if owner != self.name:
            raise AllowanceError(f"This computer's usage file belongs to '{owner}', but SERVICEMATE_INSTALLATION is '{self.name}'. Set it back to '{owner}'.")

    def _open(self):
        return _Conn(self.path)

    def _exported(self) -> int:
        """Requests already recorded for this share in a committed summary, so deleting the local file does not reset the count."""
        f = self.exports / f"{self.name}.json"
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            return int(d["used"]) if d["ledger_id"] != self.ledger_id else 0
        except (OSError, ValueError, KeyError):
            return 0

    def _used(self, c: sqlite3.Connection) -> int:
        return c.execute("SELECT COUNT(*) FROM requests WHERE status <> 'NOT_SENT'").fetchone()[0] + self._exported()

    @property
    def used(self) -> int:
        with self._open() as c:
            return self._used(c)

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)

    def book(self, model: str, purpose: str, estimated_input: int) -> int:
        """Take one request from the share. The write lock is held while counting, so the last one cannot be taken twice."""
        with self._open() as c:
            c.execute("BEGIN IMMEDIATE")
            if self._used(c) >= self.limit:
                c.execute("ROLLBACK")
                raise AllowanceError(f"The Groq allowance of this installation is used up ({self.limit} of {self.limit} requests, share '{self.name}' of the team's {self.team_limit}). "
                                     "No request was sent. Mock mode still works; unused requests of another share can be moved in config/groq_allowance.json.")
            n = c.execute("INSERT INTO requests(ts,epoch,model,purpose,status,estimated_input) VALUES (?,?,?,?,'SENT',?)",
                          (datetime.now(timezone.utc).isoformat(timespec="seconds"), time.time(), model, purpose, estimated_input)).lastrowid
            c.execute("COMMIT")
            return n

    def settle(self, n: int, status: str, *, input_tokens=None, output_tokens=None, reasoning_tokens=None, cached_tokens=None, latency_s=None, error=None) -> None:
        with self._open() as c:
            c.execute("UPDATE requests SET status=?,input_tokens=?,output_tokens=?,reasoning_tokens=?,cached_tokens=?,latency_s=?,error=? WHERE n=?",
                      (status, input_tokens, output_tokens, reasoning_tokens, cached_tokens, latency_s, error, n))

    def seconds_until_room(self, tokens: int, per_minute: int) -> float:
        """How long to wait so that this request stays under the tokens-per-minute limit. Uses this installation's own records only."""
        now = time.time()
        with self._open() as c:
            rows = c.execute("SELECT epoch, COALESCE(input_tokens, estimated_input, 0) + COALESCE(output_tokens, 0) t FROM requests"
                             " WHERE epoch > ? AND status NOT IN ('RATE_LIMITED','NOT_SENT') ORDER BY epoch", (now - 60,)).fetchall()
        total, wait = sum(r[1] for r in rows) + tokens, 0.0
        for epoch, t in rows:            # oldest first: each leaves the window 60 seconds after it was sent
            if total <= per_minute:
                break
            total, wait = total - t, epoch + 60 - now
        return max(0.0, wait)

    def rows(self) -> list[dict]:
        with self._open() as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute("SELECT * FROM requests ORDER BY n")]

    def summary(self) -> dict:
        rows = self.rows()
        p = json.loads((ROOT / "config" / "pricing.json").read_text(encoding="utf-8"))["official_price"]
        tin, tout = sum(r["input_tokens"] or 0 for r in rows), sum(r["output_tokens"] or 0 for r in rows)
        lat = sorted(r["latency_s"] for r in rows if r["status"] == "OK")
        return {"installation": self.name, "ledger_id": self.ledger_id, "share": self.limit, "used": self.used, "remaining": self.remaining, "team_limit": self.team_limit,
                "model": sorted({r["model"] for r in rows}), "ok": sum(r["status"] == "OK" for r in rows), "errors": {s: n for s in sorted({r["status"] for r in rows} - {"OK"}) if (n := sum(r["status"] == s for r in rows))},
                "input_tokens": tin, "output_tokens": tout, "total_tokens": tin + tout, "requests_without_reported_usage": sum(r["input_tokens"] is None for r in rows),
                "median_latency_s": lat[len(lat) // 2] if lat else None, "charged_usd_on_free_plan": 0.0,
                "estimated_usd_at_list_price": round(tin * p["input_usd_per_million"] / 1e6 + tout * p["output_usd_per_million"] / 1e6, 6), "list_price_checked": p["checked"]}

    def export(self) -> Path:
        """Write usage/<share>.json. It holds counts only, no text and no key, and is meant to be committed."""
        s, f = self.summary(), self.exports / f"{self.name}.json"
        if f.exists() and (old := json.loads(f.read_text(encoding="utf-8")))["ledger_id"] != self.ledger_id:
            raise AllowanceError(f"usage/{f.name} was written by another usage file ({old['ledger_id']}, {old['used']} requests). Two computers may be using the share '{self.name}', "
                                 "or the local file was deleted. Its requests are already counted here; give this computer a share of its own.")
        self.exports.mkdir(exist_ok=True)
        f.write_text(json.dumps(s, indent=1) + "\n", encoding="utf-8", newline="\n")
        return f


class _Conn:
    """sqlite3 connection that is really closed at the end of the with block (Windows keeps open files locked)."""

    def __init__(self, path: Path):
        self.path = path

    def __enter__(self) -> sqlite3.Connection:
        self.c = sqlite3.connect(str(self.path), timeout=15, isolation_level=None)
        return self.c

    def __exit__(self, *_):
        if self.c.in_transaction:
            self.c.execute("ROLLBACK")
        self.c.close()


def merge(exports: Path | None = None) -> dict:
    """Team summary from the committed files in usage/."""
    a = load_allowance()
    rows = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((exports or ROOT / "usage").glob("*.json"))]
    ids = [r["ledger_id"] for r in rows]
    out = {"team_limit": a["team_limit"], "shares": a["shares"], "reported": {r["installation"]: r["used"] for r in rows}, "not_reported": [n for n in a["shares"] if n not in {r["installation"] for r in rows}],
           "used": sum(r["used"] for r in rows), **{k: sum(r[k] for r in rows) for k in ("input_tokens", "output_tokens", "total_tokens")},
           "estimated_usd_at_list_price": round(sum(r["estimated_usd_at_list_price"] for r in rows), 6), "problems": []}
    if len(ids) != len(set(ids)):
        out["problems"].append("the same usage file was exported under two share names")
    out["problems"] += [f"{r['installation']} used {r['used']} of {a['shares'].get(r['installation'], 0)}" for r in rows if r["used"] > a["shares"].get(r["installation"], 0)]
    return out
