"""Keeps personal details out of logs. Applied to every string before it is written."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3


def pseudonym(customer_id: str) -> str:
    return "cust_" + hashlib.sha256(f"servicemate|{customer_id}".encode()).hexdigest()[:8]


class Redactor:
    """Built per customer from the database, so it knows exactly which strings are personal."""
    GENERIC = [(re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "[email]"),
               (re.compile(r"\b\d{5}-\d{5}\b"), "[phone]"),
               (re.compile(r"\b(?:\+?91[- ]?)?[6-9]\d{9}\b"), "[phone]"),
               (re.compile(r"\bC\d{4}\b", re.I), "[customer_id]"),
               (re.compile(r"\bMTR-\d+\b", re.I), "[meter_no]"),
               (re.compile(r'("(?:fact_value|value|about)"\s*:\s*)"(?:[^"\\]|\\.)*"'), r'\1"[redacted]"')]

    def __init__(self, conn: sqlite3.Connection, customer_id: str):
        self.conn, self.cid = conn, customer_id
        self._seen: set[str] = set()
        self.refresh()

    def refresh(self, extra: list[str] | None = None) -> None:
        r = self.conn.execute("SELECT name,phone,email,address FROM customers WHERE customer_id=?", (self.cid,)).fetchone()
        if r:
            self._seen |= {r["name"], *r["name"].split(), r["phone"], r["email"], r["address"]}
        self._seen |= {x["value"] for x in self.conn.execute(
            "SELECT value FROM memory_facts WHERE customer_id=?", (self.cid,))}
        # Values that were proposed but not (yet) accepted are personal too.
        self._seen |= {v for x in self.conn.execute("SELECT args_json FROM pending_actions WHERE customer_id=?", (self.cid,))
                       if (v := json.loads(x["args_json"]).get("value"))}
        self._seen |= {e for e in (extra or []) if e}
        words = sorted((w for w in self._seen if len(w) > 1), key=len, reverse=True)
        self._pat = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, words)) + r")(?!\w)", re.I) if words else None

    def text(self, s: str) -> str:
        for p, rep in self.GENERIC:
            s = p.sub(rep, s)
        return self._pat.sub("[personal]", s) if self._pat else s

    def obj(self, o):
        if isinstance(o, str):
            return self.text(o)
        if isinstance(o, dict):
            return {k: ("[redacted]" if k in {"value", "name", "fact_value", "about", "facts"} and v else self.obj(v))
                    for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [self.obj(x) for x in o]
        return o
