"""Tool registry: input schemas, validation, confirmation gate and execution.

Write tools are two-phase. `execute()` validates and returns a preview only; the change happens in
`commit()`, which only agent/conversation.py calls, and only after it has parsed an explicit "yes"
from the customer. The model has no argument or tool that can confirm on the customer's behalf.
"""
from __future__ import annotations

import sqlite3
import time
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from memory.long_term import FACTS, LongTermMemory
from tools import electricity as el
from tools.base import ToolContext, ToolError, ToolResult

FactKey = Literal["preferred_name", "contact_channel", "language", "alternate_area", "availability", "home_equipment", "note"]
ForgetKey = Literal["preferred_name", "contact_channel", "language", "alternate_area", "availability", "home_equipment",
                    "note", "history", "all"]


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NoArgs(Args):
    pass


class CustomerArgs(Args):
    customer_id: str | None = Field(None, pattern=r"^[Cc]\d{4}$")


class BillArgs(CustomerArgs):
    month: str | None = Field(None, max_length=20)


class AreaArgs(Args):
    area: str | None = Field(None, max_length=40)


class ReadingArgs(Args):
    reading: int = Field(ge=0, le=999_999, strict=True)


class QueryArgs(Args):
    query: str | None = Field(None, max_length=200)


class SaveArgs(Args):
    key: FactKey
    value: str = Field(min_length=1, max_length=120)


class ForgetArgs(Args):
    key: ForgetKey
    about: str | None = Field(None, max_length=120)


def _ltm(ctx: ToolContext) -> LongTermMemory:
    return LongTermMemory(ctx.conn, ctx.customer_id, ctx.today)


def _recall(ctx: ToolContext, query: str | None = None) -> dict:
    """Truthful full listing: reads the store directly, not the ranked retrieval."""
    m = _ltm(ctx)
    return {"facts": [{"label": FACTS["note" if f["key"].startswith("note_") else f["key"]][0], "value": f["value"],
                       "updated": f["updated_at"]} for f in m.facts()],
            "events": [{"date": e["event_date"], "summary": e["summary"]} for e in m.events(5)]}


def _preview_reading(ctx: ToolContext, reading: int) -> tuple[dict, str]:
    v = el.validate_reading(ctx, reading)
    return v, (f"submit meter reading {reading} for {v['cycle']} (previous {v['previous_reading']}, "
               f"usage {v['units']} units)")


def _preview_save(ctx: ToolContext, key: str, value: str) -> tuple[dict, str]:
    _, value = LongTermMemory.normalise(key, value)
    return {"key": key}, f"remember your {FACTS[key][0].lower()}: {value}"


def _preview_forget(ctx: ToolContext, key: str, about: str | None = None) -> tuple[dict, str]:
    m = _ltm(ctx)
    facts = m.facts()
    if key == "all":
        n, what = len(facts) + len(m.events(1000)), "everything I remember about you"
    elif key == "history":
        n, what = len(m.events(1000)), "your past requests"
    elif key == "note":
        n, what = sum(f["key"].startswith("note_") for f in facts), "that note"
    else:
        n, what = sum(f["key"] == key for f in facts), f"your {FACTS[key][0].lower()}"
    if not n:
        raise ToolError("NOTHING_STORED", f"I have nothing stored for {what}.")
    return {"key": key}, f"forget {what}"


class Tool(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    name: str
    args: type[Args]
    doc: str                         # shown to the model
    run: Callable                    # read: the query. write: the preview (no data change)
    commit: Callable | None = None   # write tools only


TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool(name="get_customer_details", args=CustomerArgs, run=el.get_customer_details,
         doc="get_customer_details{} - name, registered area, meter, tariff, status"),
    Tool(name="check_electricity_bill", args=BillArgs, run=el.check_electricity_bill,
         doc="check_electricity_bill{month?} - one bill; latest if no month"),
    Tool(name="list_recent_bills", args=NoArgs, run=el.list_recent_bills,
         doc="list_recent_bills{} - last 4 bills; use if one bill cannot be found or read"),
    Tool(name="check_outage_status", args=AreaArgs, run=el.check_outage_status,
         doc="check_outage_status{area} - outages in a named area"),
    Tool(name="get_previous_meter_reading", args=CustomerArgs, run=el.get_previous_meter_reading,
         doc="get_previous_meter_reading{} - last recorded reading"),
    Tool(name="submit_meter_reading", args=ReadingArgs, run=_preview_reading, commit=el.commit_meter_reading,
         doc="submit_meter_reading{reading} - propose a reading; customer must confirm"),
    Tool(name="retrieve_customer_memory", args=QueryArgs, run=_recall,
         doc="retrieve_customer_memory{} - everything remembered about the customer"),
    Tool(name="update_customer_memory", args=SaveArgs, run=_preview_save,
         commit=lambda ctx, key, value: _ltm(ctx).save_fact(key, value),
         doc="update_customer_memory{key,value} - propose saving a preference; customer must confirm"),
    Tool(name="forget_customer_memory", args=ForgetArgs, run=_preview_forget,
         commit=lambda ctx, key, about=None: _ltm(ctx).forget(key, about),
         doc="forget_customer_memory{key} - propose deleting a memory; customer must confirm"),
]}


def tool_docs(names: list[str] | None = None) -> str:
    return "\n".join(f"- {TOOLS[n].doc}" for n in (names or TOOLS))


def validate_args(name: str, args: dict) -> dict:
    """Raises ToolError(BAD_ARGUMENTS) with a short, model-readable reason."""
    if name not in TOOLS:
        raise ToolError("UNKNOWN_TOOL", f"No tool named {name}.")
    try:
        clean = TOOLS[name].args(**{k: v for k, v in args.items() if v not in (None, "")})
    except ValidationError as e:
        raise ToolError("BAD_ARGUMENTS", "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
    return clean.model_dump(exclude_none=True)


def _guard(name: str, ctx: ToolContext, fn: Callable[[], ToolResult]) -> tuple[ToolResult, float]:
    t0 = time.perf_counter()
    try:
        ctx.maybe_fail(name)
        res = fn()
    except ToolError as e:
        res = ToolResult(tool=name, ok=False, error_code=e.code, message=e.message, hint=e.hint,
                         retryable=e.retryable, data=e.data)
    except sqlite3.Error as e:
        res = ToolResult(tool=name, ok=False, error_code="BACKEND_UNAVAILABLE", retryable=True,
                         message=f"The database did not respond ({type(e).__name__}).")
    return res, time.perf_counter() - t0


def execute(name: str, args: dict, ctx: ToolContext) -> tuple[ToolResult, float]:
    def go() -> ToolResult:
        clean = validate_args(name, args)
        tool = TOOLS[name]
        if tool.commit:
            data, preview = tool.run(ctx, **clean)
            return ToolResult(tool=name, ok=True, data=data, needs_confirmation=True, preview=preview)
        return ToolResult(tool=name, ok=True, data=tool.run(ctx, **clean))
    return _guard(name, ctx, go)


def commit(name: str, args: dict, ctx: ToolContext) -> tuple[ToolResult, float]:
    def go() -> ToolResult:
        tool = TOOLS[name]
        if not tool.commit:
            raise ToolError("UNKNOWN_TOOL", f"{name} changes nothing.")
        return ToolResult(tool=name, ok=True, data=tool.commit(ctx, **validate_args(name, args)))
    return _guard(name, ctx, go)
