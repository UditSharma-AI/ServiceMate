"""Shared tool types: context, result envelope, errors and fault injection."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel


class ToolError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False, hint: str | None = None,
                 data: dict | None = None):
        super().__init__(message)
        self.code, self.message, self.retryable, self.hint, self.data = code, message, retryable, hint, data or {}


class ToolResult(BaseModel):
    """The only thing the agent ever sees from a tool."""
    tool: str
    ok: bool
    data: dict = {}
    error_code: str | None = None
    message: str | None = None
    hint: str | None = None
    retryable: bool = False
    needs_confirmation: bool = False
    preview: str | None = None


@dataclass
class ToolContext:
    conn: sqlite3.Connection
    customer_id: str          # set at login, never by the model
    session_id: str
    today: date
    # tool name -> number of upcoming calls that should fail (-1 = always). Test use only.
    faults: dict[str, int] = field(default_factory=dict)

    @property
    def now(self) -> str:
        return f"{self.today.isoformat()}T12:00:00"

    def maybe_fail(self, tool: str) -> None:
        n = self.faults.get(tool, 0)
        if n:
            if n > 0:
                self.faults[tool] = n - 1
            raise ToolError("BACKEND_UNAVAILABLE", "The back-end system did not respond.", retryable=True)
