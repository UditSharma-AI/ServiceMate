"""Long-term memory retrieval: hybrid ranking against newest-first and dump-everything."""
from __future__ import annotations

import json
import tempfile
from datetime import date
from pathlib import Path

from agent.logger import RunLogger
from config.settings import ROOT
from database.db import connect
from database.seed import seed
from memory.long_term import LongTermMemory


def match(item, gold: str) -> bool:
    if gold.startswith("event:"):
        return item.item_type == "event" and gold[6:].lower() in item.text.lower()
    if gold.startswith("note:"):
        return item.key.startswith("note_") and gold[5:].lower() in item.text.lower()
    return item.key == gold


def run_memory(counter, log: RunLogger, k: int = 3) -> None:
    d = json.loads((ROOT / "data" / "memory_queries.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db = Path(td) / "m.db"
        seed(db, date(2026, 11, 20))
        conn = connect(db)
        for key, value, day in d["facts"]:
            LongTermMemory(conn, d["customer"], date.fromisoformat(day)).save_fact(key, value)
        for kind, summary, day, imp in d["events"]:
            LongTermMemory(conn, d["customer"], date.fromisoformat(day)).add_event(kind, summary, imp)
        m = LongTermMemory(conn, d["customer"], date(2026, 11, 20))
        for method in ("hybrid", "recency", "all"):
            for qi, (query, gold) in enumerate(d["queries"]):
                got = m.retrieve(query, k=k, method=method)
                rank = next((i for i, it in enumerate(got, 1) if any(match(it, g) for g in gold)), None)
                log.write("memory_retrieval", method=method, k=k, query_no=qi, query=query, hit=rank is not None, rank=rank, returned=len(got),
                          tokens=counter.count("\n".join(f"- {i.text}" for i in got)) if got else 0)
        conn.close()
