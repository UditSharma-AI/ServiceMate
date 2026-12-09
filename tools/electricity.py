"""Electricity service tools. Every function reads or changes SQLite; none invents data.

Tools never take the acting customer from the model: the identity comes from ToolContext, which
is set at login. A customer_id argument, if given, is only compared with it (ownership check).
"""
from __future__ import annotations

import calendar
import hashlib
from datetime import date

from database.db import transaction
from tools.base import ToolContext, ToolError

MAX_UNITS_PER_DAY = {"Domestic": 60, "Commercial": 400}
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS |= {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m} | {"sept": 9}


def own_customer(ctx: ToolContext, customer_id: str | None = None):
    if customer_id and customer_id.upper() != ctx.customer_id:
        raise ToolError("NOT_OWNER", "That account does not belong to the signed-in customer.")
    row = ctx.conn.execute(
        "SELECT c.*, a.name AS area FROM customers c JOIN areas a USING(area_id) WHERE customer_id=?",
        (ctx.customer_id,)).fetchone()
    if not row:
        raise ToolError("NO_CUSTOMER", "Customer record not found.")
    return row


def get_customer_details(ctx: ToolContext, customer_id: str | None = None) -> dict:
    r = own_customer(ctx, customer_id)
    return {"customer_id": r["customer_id"], "name": r["name"], "area": r["area"],
            "meter_no": r["meter_no"], "tariff": r["tariff"], "status": r["status"]}


def resolve_month(month: str | None, today: date) -> str | None:
    """Turn 'September', 'sep 2026' or '2026-09' into YYYY-MM (most recent past month)."""
    if not month:
        return None
    t = month.strip().lower().replace(",", " ")
    if t in {"latest", "current", "this month", "now", "last"}:
        return None
    if t == "last month":
        y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
        return f"{y}-{m:02d}"
    if len(t) == 7 and t[4] == "-" and t.replace("-", "").isdigit() and 1 <= int(t[5:]) <= 12:
        return t
    parts = t.split()
    num = next((MONTHS[p] for p in parts if p in MONTHS), None)
    if num is None:
        raise ToolError("BAD_MONTH", f"'{month}' is not a month I recognise.")
    year = next((int(p) for p in parts if p.isdigit() and len(p) == 4), None)
    if year is None:
        year = today.year if num <= today.month else today.year - 1
    return f"{year}-{num:02d}"


def _bill(r, today: date) -> dict:
    status = r["status"]
    if status == "UNPAID" and r["due_date"] < today.isoformat():
        status = "OVERDUE"
    return {"bill_id": r["bill_id"], "period": f"{r['period_start']} to {r['period_end']}", "units": r["units"],
            "amount": f"{r['amount']:.2f}", "due_date": r["due_date"], "status": status}


def check_electricity_bill(ctx: ToolContext, month: str | None = None, customer_id: str | None = None) -> dict:
    own_customer(ctx, customer_id)
    ym = resolve_month(month, ctx.today)
    q = "SELECT * FROM bills WHERE customer_id=?" + (" AND substr(period_start,1,7)=?" if ym else "")
    row = ctx.conn.execute(q + " ORDER BY period_start DESC LIMIT 1",
                           (ctx.customer_id, ym) if ym else (ctx.customer_id,)).fetchone()
    if not row:
        raise ToolError("NO_BILL", f"No bill is recorded for {ym or 'this account'}.",
                        hint="list_recent_bills shows which months exist")
    return _bill(row, ctx.today)


def list_recent_bills(ctx: ToolContext) -> dict:
    own_customer(ctx)
    rows = ctx.conn.execute("SELECT * FROM bills WHERE customer_id=? ORDER BY period_start DESC LIMIT 4",
                            (ctx.customer_id,)).fetchall()
    if not rows:
        raise ToolError("NO_BILL", "No bills are recorded for this account.")
    return {"bills": [_bill(r, ctx.today) for r in rows]}


def check_outage_status(ctx: ToolContext, area: str | None = None) -> dict:
    if not area or area.strip().lower() in {"my area", "my home", "home", "here", "my place"}:
        raise ToolError("MISSING_AREA", "An area name is needed.", hint="get_customer_details gives the registered area")
    a = ctx.conn.execute("SELECT * FROM areas WHERE name=?", (area.strip(),)).fetchone()
    if not a:
        known = [r["name"] for r in ctx.conn.execute("SELECT name FROM areas ORDER BY name")]
        raise ToolError("UNKNOWN_AREA", f"'{area}' is not in our service area. Known areas: {', '.join(known)}.")
    rows = ctx.conn.execute("SELECT * FROM outages WHERE area_id=? AND status IN ('ACTIVE','SCHEDULED')"
                            " ORDER BY status, started_at", (a["area_id"],)).fetchall()
    return {"area": a["name"], "outages": [
        {"outage_id": r["outage_id"], "kind": r["kind"], "status": r["status"], "cause": r["cause"],
         "started_at": r["started_at"].replace("T", " "),
         "estimated_restoration": r["est_restore"].replace("T", " ") if r["est_restore"] else None} for r in rows]}


def get_previous_meter_reading(ctx: ToolContext, customer_id: str | None = None) -> dict:
    c = own_customer(ctx, customer_id)
    r = ctx.conn.execute("SELECT * FROM meter_readings WHERE customer_id=? ORDER BY reading_date DESC, reading_id DESC"
                         " LIMIT 1", (ctx.customer_id,)).fetchone()
    if not r:
        raise ToolError("NO_READING", "No previous reading is recorded.")
    return {"meter_no": c["meter_no"], "previous_reading": r["reading"], "reading_date": r["reading_date"]}


def validate_reading(ctx: ToolContext, reading: int) -> dict:
    """All meter-reading business rules. Runs when proposing AND again inside the commit transaction."""
    c = own_customer(ctx)
    if c["status"] != "ACTIVE":
        raise ToolError("ACCOUNT_DISCONNECTED", "This connection is disconnected, so readings cannot be submitted.")
    cycle = ctx.today.strftime("%Y-%m")
    done = ctx.conn.execute("SELECT * FROM meter_submissions WHERE customer_id=? AND cycle=?",
                            (ctx.customer_id, cycle)).fetchone()
    if done:
        raise ToolError("DUPLICATE", f"Reading {done['reading']} was already submitted for {cycle}. "
                        f"Reference {done['reference']}.", data={"reference": done["reference"], "reading": done["reading"]})
    prev = get_previous_meter_reading(ctx)
    p = prev["previous_reading"]
    if reading < p:
        raise ToolError("LOWER_THAN_PREVIOUS", f"{reading} is lower than the previous reading {p}. "
                        "Corrections need a field visit and cannot be made in chat.", data={"previous_reading": p})
    days = max(1, (ctx.today - date.fromisoformat(prev["reading_date"])).days)
    cap = MAX_UNITS_PER_DAY[c["tariff"]] * days
    if reading - p > cap:
        raise ToolError("IMPLAUSIBLE", f"{reading} means {reading - p} units in {days} days, above the {cap}-unit limit. "
                        "Please re-check the meter.", data={"previous_reading": p})
    return {"meter_no": c["meter_no"], "cycle": cycle, "previous_reading": p, "reading": reading, "units": reading - p}


def idempotency_key(customer_id: str, cycle: str) -> str:
    return hashlib.sha256(f"meter|{customer_id}|{cycle}".encode()).hexdigest()


def commit_meter_reading(ctx: ToolContext, reading: int) -> dict:
    """Write the reading and submission in one transaction, then read the row back as proof."""
    with transaction(ctx.conn):
        v = validate_reading(ctx, reading)
        key = idempotency_key(ctx.customer_id, v["cycle"])
        ref = f"MR-{v['cycle'].replace('-', '')}-{key[:6].upper()}"
        cur = ctx.conn.execute("INSERT INTO meter_readings(customer_id,meter_no,reading,reading_date,source)"
                               " VALUES (?,?,?,?,'CUSTOMER')",
                               (ctx.customer_id, v["meter_no"], reading, ctx.today.isoformat()))
        ctx.conn.execute("INSERT INTO meter_submissions VALUES (?,?,?,?,?,?,?,?,?)",
                         (ref, ctx.customer_id, v["meter_no"], v["cycle"], v["previous_reading"], reading,
                          ctx.now, key, cur.lastrowid))
    row = ctx.conn.execute("SELECT * FROM meter_submissions WHERE reference=?", (ref,)).fetchone()
    if not row or row["reading"] != reading:
        raise ToolError("NOT_SAVED", "The reading could not be verified in the database.", retryable=True)
    return {"reference": ref, "reading": reading, "previous_reading": row["previous"],
            "units": reading - row["previous"], "cycle": row["cycle"]}
