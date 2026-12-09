"""Persistent long-term memory: semantic facts, episodic events, ranked retrieval, forgetting.

Retrieval score = 0.6 * relevance + 0.25 * importance + 0.15 * recency
 - relevance: IDF-weighted share of query terms found in the item's index terms
 - importance: fixed per fact type (a medical device matters more than a nickname)
 - recency: exponential decay, 60-day half-life
Alternatives kept for comparison: 'recency' (newest first) and 'all' (everything).
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from dataclasses import dataclass
from datetime import date

from database.db import transaction

FACTS = {  # key: (label, importance, index terms describing when it matters)
    "preferred_name": ("Preferred name", 0.5, "name call address greeting hello hi who"),
    "contact_channel": ("Contact channel", 0.7, "contact channel notify update updates alert message reach sms email phone outage reading"),
    "language": ("Language", 0.6, "language speak write reply"),
    "alternate_area": ("Other area of interest", 0.6, "area outage power electricity mother parents shop office second other"),
    "availability": ("Availability", 0.5, "available availability time visit technician call home when schedule"),
    "home_equipment": ("Important equipment at home", 0.9, "equipment medical device outage power electricity backup priority restore restoration"),
    "note": ("Note", 0.4, ""),
}
CHANNELS = {"sms": "SMS", "text": "SMS", "text message": "SMS", "email": "email", "e-mail": "email", "mail": "email",
            "phone": "phone call", "call": "phone call", "phone call": "phone call", "calls": "phone call",
            "phone calls": "phone call", "whatsapp": "WhatsApp"}
STOP = set("a an the is are was were be to of in on at for my me i you your it and or do does did can could please what "
           "when will there that this with about have has had any tell show give am im we our from".split())


def terms(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w not in STOP:
            out.add(w[:-1] if len(w) > 4 and w.endswith("s") else w)
    return out


@dataclass
class MemoryItem:
    item_type: str
    item_id: int
    key: str
    text: str
    score: float
    updated: str


class LongTermMemory:
    def __init__(self, conn: sqlite3.Connection, customer_id: str, today: date):
        self.conn, self.cid, self.today = conn, customer_id, today

    # ---------- write ----------
    def _index(self, kind: str, item_id: int, text: str) -> None:
        self.conn.execute("DELETE FROM memory_index WHERE customer_id=? AND item_type=? AND item_id=?",
                          (self.cid, kind, item_id))
        self.conn.executemany("INSERT INTO memory_index VALUES (?,?,?,?)",
                              [(self.cid, kind, item_id, t) for t in terms(text)])

    @staticmethod
    def normalise(key: str, value: str) -> tuple[str, str]:
        value = " ".join(value.strip().strip(".\"'").split())
        if key == "contact_channel":
            low = value.lower()
            hit = next((v for k, v in sorted(CHANNELS.items(), key=lambda kv: -len(kv[0]))
                        if re.search(rf"\b{re.escape(k)}\b", low)), None)
            value = hit or value
        if key == "note":
            slug = "_".join(sorted(terms(value))[:3]) or "general"
            key = f"note_{slug}"
        return key, value

    def save_fact(self, key: str, value: str) -> dict:
        """Insert or replace. The old value is overwritten, not archived."""
        key, value = self.normalise(key, value)
        base = key.split("_")[0] if key.startswith("note_") else key
        label, importance, tags = FACTS[base]
        with transaction(self.conn):
            old = self.conn.execute("SELECT * FROM memory_facts WHERE customer_id=? AND key=?", (self.cid, key)).fetchone()
            self.conn.execute(
                "INSERT INTO memory_facts(customer_id,key,value,importance,created_at,updated_at) VALUES (?,?,?,?,?,?)"
                " ON CONFLICT(customer_id,key) DO UPDATE SET value=excluded.value, version=version+1,"
                " updated_at=excluded.updated_at",
                (self.cid, key, value, importance, self.today.isoformat(), self.today.isoformat()))
            row = self.conn.execute("SELECT * FROM memory_facts WHERE customer_id=? AND key=?", (self.cid, key)).fetchone()
            self._index("fact", row["fact_id"], f"{label} {value} {tags}")
        return {"key": key, "label": label, "value": value, "replaced": bool(old and old["value"] != value),
                "version": row["version"]}

    def add_event(self, kind: str, summary: str, importance: float = 0.5) -> int:
        with transaction(self.conn):
            cur = self.conn.execute("INSERT INTO memory_events(customer_id,event_date,kind,summary,importance)"
                                    " VALUES (?,?,?,?,?)", (self.cid, self.today.isoformat(), kind, summary, importance))
            self._index("event", cur.lastrowid, f"{kind} {summary} last previous earlier history")
        return cur.lastrowid

    # ---------- read ----------
    def facts(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM memory_facts WHERE customer_id=? ORDER BY key", (self.cid,)).fetchall()

    def events(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM memory_events WHERE customer_id=? ORDER BY event_date DESC, event_id DESC"
                                 " LIMIT ?", (self.cid, limit)).fetchall()

    def _items(self) -> list[tuple[MemoryItem, float, set[str]]]:
        idx: dict[tuple[str, int], set[str]] = {}
        for r in self.conn.execute("SELECT * FROM memory_index WHERE customer_id=?", (self.cid,)):
            idx.setdefault((r["item_type"], r["item_id"]), set()).add(r["term"])
        out = []
        for f in self.facts():
            label = FACTS["note" if f["key"].startswith("note_") else f["key"]][0]
            out.append((MemoryItem("fact", f["fact_id"], f["key"], f"{label}: {f['value']}", 0.0, f["updated_at"]),
                        f["importance"], idx.get(("fact", f["fact_id"]), set())))
        for e in self.events(200):
            out.append((MemoryItem("event", e["event_id"], e["kind"], f"{e['event_date']}: {e['summary']}", 0.0,
                                   e["event_date"]), e["importance"], idx.get(("event", e["event_id"]), set())))
        return out

    def retrieve(self, query: str, k: int = 4, method: str = "hybrid", min_relevance: float = 0.0) -> list[MemoryItem]:
        items = self._items()
        if method == "all":
            return [i for i, _, _ in items]
        if method == "recency":
            return [i for i, _, _ in sorted(items, key=lambda t: t[0].updated, reverse=True)[:k]]
        q = terms(query)
        n = len(items) or 1
        idf = {t: math.log(1 + n / (1 + sum(t in ts for _, _, ts in items))) for t in q}
        total = sum(idf.values()) or 1.0
        scored = []
        for item, importance, ts in items:
            rel = sum(idf[t] for t in q & ts) / total
            if rel <= min_relevance:
                continue
            age = max(0, (self.today - date.fromisoformat(item.updated[:10])).days)
            item.score = round(0.6 * rel + 0.25 * importance + 0.15 * 0.5 ** (age / 60), 4)
            scored.append(item)
        return sorted(scored, key=lambda i: -i.score)[:k]

    # ---------- forget ----------
    def forget(self, key: str, about: str | None = None) -> dict:
        """Delete matching memory from every store: facts, events, index, transcripts, saved state, pending actions.

        key: a fact key, 'note', 'history' (past events) or 'all'.
        """
        with transaction(self.conn):
            facts = self.facts()
            if key == "all":
                doomed = facts
            elif key == "history":
                doomed = []
            elif key == "note":
                want = terms(about or "")
                notes = [f for f in facts if f["key"].startswith("note_")]
                doomed = [f for f in notes if not want or want & terms(f["value"])]
            else:
                doomed = [f for f in facts if f["key"] == key]
            values = [f["value"] for f in doomed]
            for f in doomed:
                self.conn.execute("DELETE FROM memory_facts WHERE fact_id=?", (f["fact_id"],))
                self.conn.execute("DELETE FROM memory_index WHERE customer_id=? AND item_type='fact' AND item_id=?",
                                  (self.cid, f["fact_id"]))
            n_events = 0
            for e in self.events(10_000):
                if key in ("all", "history") or any(v.lower() in e["summary"].lower() for v in values):
                    self.conn.execute("DELETE FROM memory_events WHERE event_id=?", (e["event_id"],))
                    self.conn.execute("DELETE FROM memory_index WHERE customer_id=? AND item_type='event' AND item_id=?",
                                      (self.cid, e["event_id"]))
                    n_events += 1
            for v in values:
                self._scrub(v)
            for f in doomed:
                base = "note" if f["key"].startswith("note_") else f["key"]
                for p in self.conn.execute("SELECT action_id, args_json FROM pending_actions WHERE customer_id=?"
                                           " AND tool='update_customer_memory'", (self.cid,)).fetchall():
                    if json.loads(p["args_json"]).get("key") == base:
                        self.conn.execute("DELETE FROM pending_actions WHERE action_id=?", (p["action_id"],))
        return {"key": key, "facts_removed": len(doomed), "events_removed": n_events}

    def _scrub(self, value: str) -> None:
        pat = re.compile(rf"(?<!\w){re.escape(value)}(?!\w)", re.I)
        sid = "SELECT session_id FROM sessions WHERE customer_id=?"
        for r in self.conn.execute(f"SELECT turn_id,text,digest FROM turns WHERE session_id IN ({sid})", (self.cid,)).fetchall():
            t, d = pat.sub("[forgotten]", r["text"]), pat.sub("[forgotten]", r["digest"]) if r["digest"] else r["digest"]
            if (t, d) != (r["text"], r["digest"]):
                self.conn.execute("UPDATE turns SET text=?, digest=? WHERE turn_id=?", (t, d, r["turn_id"]))
        for r in self.conn.execute("SELECT session_id,state_json FROM sessions WHERE customer_id=?", (self.cid,)).fetchall():
            s = pat.sub("[forgotten]", r["state_json"])
            if s != r["state_json"]:
                self.conn.execute("UPDATE sessions SET state_json=? WHERE session_id=?", (s, r["session_id"]))
