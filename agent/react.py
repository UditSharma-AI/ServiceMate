"""Custom ReAct loop: think -> act -> observe -> repeat, with guards and a deterministic planner behind it.

Stopping rules
 - every request is settled (done, refused, failed, waiting for the customer)
 - the model chooses "finish" and nothing is open
 - max_steps model decisions
Guards on each model decision (a refusal becomes an observation the model can react to)
 - unknown tool or bad arguments          - exact call already made
 - tool unrelated to any open request     - missing prerequisite (previous reading before submission)
 - argument value that came from neither the customer nor a tool result
After two refusals in a turn the planner decides instead, so a weak model cannot strand the customer.
"""
from __future__ import annotations

import json
import time
from typing import Callable

from agent.schemas import Intent, ReActStep, StepRecord, TrackedRequest
from tools.base import ToolContext, ToolError, ToolResult
from tools.registry import execute, validate_args

RELEVANT = {
    Intent.bill: ["check_electricity_bill", "list_recent_bills"],
    Intent.outage: ["get_customer_details", "check_outage_status"],
    Intent.meter: ["get_previous_meter_reading", "submit_meter_reading"],
    Intent.account: ["get_customer_details"],
    Intent.mem_save: ["update_customer_memory"],
    Intent.mem_recall: ["retrieve_customer_memory"],
    Intent.mem_forget: ["forget_customer_memory"],
}
MAX_REFUSALS = 2
RETRY_WAIT_S = 0.2


def open_requests(reqs: list[TrackedRequest]) -> list[TrackedRequest]:
    return [r for r in reqs if r.status == "open"]


def describe(r: TrackedRequest) -> str:
    bits = [f"{k}={v}" for k, v in r.tool_args.items()]
    if r.intent == Intent.meter:
        bits.append(f"(previous reading {'known' if 'previous' in r.outcome else 'unknown'})")
    return " ".join([r.intent.value, *bits])


def done_ok(steps: list[StepRecord], tool: str) -> StepRecord | None:
    return next((s for s in reversed(steps) if s.action == tool and s.ok and not s.rejected), None)


def tried(steps: list[StepRecord], tool: str, args: dict | None = None) -> bool:
    return any(s.action == tool and not s.rejected and (args is None or s.args == args) for s in steps)


def plan_for(r: TrackedRequest, steps: list[StepRecord]) -> tuple[str, dict] | None:
    """Deterministic next action for one open request, or None when every route is used up."""
    cid = {"customer_id": r.customer_id.upper()} if r.customer_id else {}
    if r.intent == Intent.bill:
        if not tried(steps, "check_electricity_bill", r.tool_args):
            return "check_electricity_bill", dict(r.tool_args)
        return None if tried(steps, "list_recent_bills") or cid else ("list_recent_bills", {})
    if r.intent == Intent.outage:
        if r.tool_args.get("area"):
            a = {"area": r.tool_args["area"]}
            return None if tried(steps, "check_outage_status", a) else ("check_outage_status", a)
        return None if tried(steps, "get_customer_details") else ("get_customer_details", {})
    if r.intent == Intent.meter:
        if not done_ok(steps, "get_previous_meter_reading"):
            return None if tried(steps, "get_previous_meter_reading", cid) else ("get_previous_meter_reading", cid)
        return None if tried(steps, "submit_meter_reading", r.tool_args) else ("submit_meter_reading", dict(r.tool_args))
    tool = r.required_tool
    return None if tried(steps, tool, r.tool_args) else (tool, dict(r.tool_args))


def plan_next(reqs: list[TrackedRequest], steps: list[StepRecord]) -> ReActStep:
    for r in open_requests(reqs):
        nxt = plan_for(r, steps)
        if nxt:
            return ReActStep(thought=f"next step for {r.intent.value}", action=nxt[0], args=nxt[1])
    return ReActStep(thought="nothing left to do", action="finish")


def guard(step: ReActStep, reqs: list[TrackedRequest], steps: list[StepRecord]) -> tuple[ReActStep, TrackedRequest]:
    """Check a model decision and fill arguments the request already fixes. Raises ToolError to refuse it."""
    live = open_requests(reqs)
    if step.action == "finish":
        raise ToolError("NOT_FINISHED", f"Still open: {'; '.join(describe(r) for r in live)}.")
    owner = next((r for r in live if step.action in RELEVANT.get(r.intent, [])), None)
    if not owner:
        raise ToolError("IRRELEVANT_TOOL", f"{step.action} does not help with: {'; '.join(describe(r) for r in live)}.")
    # several requests of one kind (two areas, two months): prefer the one this call matches or has not been tried for
    same = [r for r in live if step.action in RELEVANT.get(r.intent, [])]
    owner = next((r for r in same if step.args and all(r.tool_args.get(k) == v for k, v in step.args.items())), None) or \
        next((r for r in same if not tried(steps, step.action, r.tool_args)), owner)
    if step.action == "submit_meter_reading" and not done_ok(steps, "get_previous_meter_reading"):
        raise ToolError("PREREQUISITE", "Call get_previous_meter_reading before submit_meter_reading.")
    if step.action == "list_recent_bills" and not tried(steps, "check_electricity_bill"):
        raise ToolError("PREREQUISITE", "Call check_electricity_bill first. list_recent_bills is only for when it fails.")
    if step.action == "check_outage_status" and not owner.tool_args.get("area"):
        raise ToolError("PREREQUISITE", "The area is unknown. Call get_customer_details first.")
    if step.action in (owner.required_tool, "check_electricity_bill"):
        for k, v in step.args.items():
            if v not in (None, "") and k in owner.tool_args and str(owner.tool_args[k]).lower() != str(v).lower():
                raise ToolError("UNGROUNDED_ARGUMENT", f"{k} must be {owner.tool_args[k]}, as the customer said.")
        args = dict(owner.tool_args)
    else:
        args = {"customer_id": owner.customer_id.upper()} if owner.customer_id and step.action in (
            "get_customer_details", "get_previous_meter_reading") else {}
    args = validate_args(step.action, args)
    if tried(steps, step.action, args):
        raise ToolError("REPEATED_CALL", f"{step.action} was already called with these arguments. Choose a different step.")
    return ReActStep(thought=step.thought, action=step.action, args=args), owner


def compact(data: dict) -> str:
    out = []
    for k, v in data.items():
        if k in ("bills", "outages", "facts", "events"):
            out.append(f"{k}=[" + " | ".join(", ".join(f"{a}={b}" for a, b in i.items()) for i in v) + "]")
        elif v is not None:
            out.append(f"{k}={v}")
    return "; ".join(out)


def observation(res: ToolResult) -> str:
    if res.ok:
        return f"OK {compact(res.data)}" + (f" AWAITING CONFIRMATION: {res.preview}" if res.needs_confirmation else "")
    return f"ERROR {res.error_code}: {res.message}" + (f" Hint: {res.hint}." if res.hint else "")


def settle(r: TrackedRequest, res: ToolResult, steps: list[StepRecord], reqs: list[TrackedRequest]) -> None:
    """Update request status from what the tool actually returned."""
    if res.ok and res.tool == "get_customer_details":
        for o in open_requests(reqs):
            if o.intent == Intent.outage and not o.tool_args.get("area"):
                o.tool_args["area"] = res.data["area"]
            if o.intent == Intent.account:
                o.status, o.outcome_tool, o.outcome = "done", res.tool, res.data
        return
    if res.ok and res.tool == "get_previous_meter_reading":
        r.outcome = {"previous": res.data}
        return
    if res.ok:
        r.outcome_tool, r.outcome = res.tool, res.data
        r.status = "awaiting_confirmation" if res.needs_confirmation else "done"
        return
    r.error_code, r.error_message = res.error_code, res.message
    r.outcome |= res.data
    if plan_for(r, steps) is None:
        r.status = "failed" if res.retryable else "refused"
    elif not res.retryable and res.error_code not in ("NO_BILL", "MISSING_AREA"):
        r.status = "refused"    # a business rule said no; another route must not work around it


def call_tool(action: str, args: dict, ctx: ToolContext, log: Callable) -> ToolResult:
    """One quick retry for a transient fault. Business errors are never retried."""
    for attempt in (1, 2):
        res, dt = execute(action, args, ctx)
        log(action, args, res, dt, attempt, "propose_or_read")
        if res.ok or not res.retryable or attempt == 2:
            return res
        time.sleep(RETRY_WAIT_S)
    return res


def run_react(reqs: list[TrackedRequest], steps: list[StepRecord], ctx: ToolContext, *,
              think: Callable[[list[TrackedRequest], list[StepRecord]], ReActStep], log_tool: Callable,
              on_step: Callable, max_steps: int, early_finish: bool) -> None:
    """Mutates reqs and steps. on_step persists after every step so the loop can be resumed."""
    refusals = 0
    n = 0
    while n < max_steps + 4:       # hard ceiling including planner steps
        n += 1
        live = open_requests(reqs)
        if not live:
            if early_finish:
                return
            think(reqs, steps)     # unoptimised variant: ask the model to say "finish"
            return
        use_planner = refusals >= MAX_REFUSALS or n > max_steps
        source = "planner" if use_planner else "model"
        try:
            if use_planner:
                step = plan_next(reqs, steps)
                if step.action == "finish":
                    break
                owner = next(r for r in live if plan_for(r, steps) == (step.action, step.args))
            else:
                step = think(reqs, steps)
                step, owner = guard(step, reqs, steps)
        except (ToolError, ValueError) as e:
            refusals += 1
            msg = f"REFUSED {e.code}: {e.message}" if isinstance(e, ToolError) else f"REFUSED INVALID_OUTPUT: {e}"
            bad = step if isinstance(e, ToolError) else ReActStep(action="invalid")
            steps.append(StepRecord(thought=bad.thought, action=bad.action, args=bad.args, source=source, ok=False,
                                    observation=msg, rejected=True))
            on_step()
            continue
        res = call_tool(step.action, step.args, ctx, log_tool)
        steps.append(StepRecord(thought=step.thought, action=step.action, args=step.args, source=source, ok=res.ok,
                                observation=observation(res)))
        settle(owner, res, steps, reqs)
        owner.outcome.setdefault("preview", res.preview) if res.preview else None
        on_step()
    for r in open_requests(reqs):
        r.status, r.error_code = "failed", r.error_code or "STEP_LIMIT"


# ---------------------------------------------------------------- baseline
WORKFLOW = {
    Intent.bill: ["check_electricity_bill"], Intent.outage: ["get_customer_details", "check_outage_status"],
    Intent.meter: ["get_previous_meter_reading", "submit_meter_reading"], Intent.account: ["get_customer_details"],
    Intent.mem_save: ["update_customer_memory"], Intent.mem_recall: ["retrieve_customer_memory"],
    Intent.mem_forget: ["forget_customer_memory"],
}


def run_workflow(reqs: list[TrackedRequest], steps: list[StepRecord], ctx: ToolContext, *, log_tool: Callable,
                 on_step: Callable) -> None:
    """Fixed-workflow baseline: intent -> hard-coded tool sequence. Same understanding, same tools, same transient retry.
    No planning model, and no change of plan when a step fails."""
    for r in open_requests(reqs):
        for tool in WORKFLOW[r.intent]:
            if r.status != "open":
                break
            if tool == "get_customer_details" and r.intent == Intent.outage and r.tool_args.get("area"):
                continue
            args = dict(r.tool_args) if tool == r.required_tool else (
                {"customer_id": r.customer_id.upper()} if r.customer_id else {})
            res = call_tool(tool, args, ctx, log_tool)
            steps.append(StepRecord(thought="fixed workflow", action=tool, args=args, source="workflow", ok=res.ok,
                                    observation=observation(res)))
            settle(r, res, steps, reqs)
            if res.preview:
                r.outcome["preview"] = res.preview
            if not res.ok:
                r.status = "failed" if res.retryable else "refused"
            on_step()
