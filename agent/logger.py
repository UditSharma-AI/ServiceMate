"""Append-only JSONL log of every model call, tool call, turn and test result."""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from memory.privacy import Redactor, pseudonym


class RunLogger:
    def __init__(self, path: str | Path, run_id: str | None = None, **common):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.common, self.redactor = common, None
        self._lock = threading.Lock()
        self._n = 0

    def bind(self, redactor: Redactor | None, **common) -> None:
        self.redactor = redactor
        self.common |= common
        if "customer_id" in self.common:
            self.common["customer"] = pseudonym(self.common.pop("customer_id"))

    def write(self, event: str, **fields) -> dict:
        self._n += 1
        rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "run_id": self.run_id, "seq": self._n,
               "event": event, **self.common, **fields}
        if self.redactor:
            self.redactor.refresh()
            rec = self.redactor.obj(rec)
        with self._lock, self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        return rec
