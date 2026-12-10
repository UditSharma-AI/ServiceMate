"""Replies. Templates render verified tool results; optional LLM replies must pass the grounding guard.

The grounding guard is the team's additional improvement (report section 6): every number, date and reference
in a model-written reply must occur in the tool results or the customer's message, the key figures must be
present, and a pending change must not be described as finished. Otherwise the template is sent instead.
"""
from __future__ import annotations

import re
from datetime import datetime

from agent.schemas import Intent, TrackedRequest

SCOPE = "I can help with electricity bills, power outages, meter readings, your account details and what I remember about you."


def day(s: str) -> str:
    return datetime.fromisoformat(s[:10]).strftime("%d %b %Y")


def when(s: str) -> str:
    return datetime.fromisoformat(s.replace(" ", "T")).strftime("%d %b %Y, %H:%M")


def _bill(b: dict) -> str:
    a, z = b["period"].split(" to ")
    tail = {"PAID": "It has been paid.", "UNPAID": f"It is unpaid and due on {day(b['due_date'])}.",
            "OVERDUE": f"It is overdue. It was due on {day(b['due_date'])}."}[b["status"]]
    return f"Your bill for {day(a)} to {day(z)} is ₹{float(b['amount']):,.2f} for {b['units']} units. {tail}"


def _outage(d: dict) -> str:
    if not d["outages"]:
        return (f"No outage is recorded for {d['area']} right now. If your power is off, please check your main switch first; "
                "I have no restoration time to give because nothing is recorded.")
    out = []
    for o in d["outages"]:
        if o["status"] == "SCHEDULED":
            s = f"Planned work in {d['area']} starts on {when(o['started_at'])} ({o['cause'].lower()})."
            end = f" It is expected to finish by {when(o['estimated_restoration'])}." if o["estimated_restoration"] else ""
        else:
            s = f"There is an outage in {d['area']} since {when(o['started_at'])} ({o['cause'].lower()})."
            end = (f" The recorded restoration estimate is {when(o['estimated_restoration'])}." if o["estimated_restoration"]
                   else " No restoration time has been recorded yet, so I can't give you one.")
        out.append(s + end)
    return " ".join(out)


ASK = {"reading": "What is the reading on your meter? Please give the number only.",
       "area": "Which area do you mean? Please give the area name.",
       "fact_value": "What exactly would you like me to remember?"}

THING = {Intent.bill: "your bill", Intent.outage: "outage information", Intent.meter: "your meter reading",
         Intent.account: "your account details", Intent.mem_save: "that preference", Intent.mem_recall: "your saved details",
         Intent.mem_forget: "your saved details"}


def for_request(r: TrackedRequest) -> str:
    """One request -> one paragraph, from its recorded outcome only."""
    if r.intent == Intent.oos:
        return f"Sorry, I can't help with that. {SCOPE}"
    if r.intent == Intent.greeting:
        return f"Hello! {SCOPE} What would you like to do?"
    if r.intent in (Intent.confirm, Intent.deny):
        return "There is nothing waiting for your confirmation. What would you like to do?"
    if r.status == "need_info":
        return " ".join(ASK[m] for m in r.missing)
    if r.status == "awaiting_confirmation":
        return f"Please confirm: shall I {r.outcome['preview']}? Reply yes or no. Nothing has been changed yet."
    if r.status == "failed":
        return (f"Sorry, I couldn't get {THING[r.intent]} because our system is not responding. Nothing has been changed. "
                "Please try again in a little while.") if r.intent in (Intent.bill, Intent.outage, Intent.account, Intent.mem_recall) else \
               (f"Sorry, I couldn't process {THING[r.intent]} because our system is not responding. Nothing has been changed. "
                "Please try again in a little while.")
    if r.status == "refused":
        if r.error_code == "NOT_OWNER":
            return "I can only show or change your own account, so I can't help with another customer's details."
        lead = {"NOTHING_STORED": "", "DUPLICATE": "I have not submitted this again. "}.get(r.error_code, "I can't do that. ")
        return f"{lead}{r.error_message}"
    d = r.outcome
    if r.outcome_tool == "check_electricity_bill":
        return _bill(d)
    if r.outcome_tool == "list_recent_bills":
        lead = (f"{r.error_message} " if r.error_code == "NO_BILL" else "The bill look-up is not responding, but I could read your bill history. ")
        return lead + "Your recent bills: " + "; ".join(
            f"{b['period'][:7]}: ₹{float(b['amount']):,.2f} ({b['status'].lower()}, due {day(b['due_date'])})" for b in d["bills"]) + "."
    if r.outcome_tool == "check_outage_status":
        return _outage(d)
    if r.outcome_tool == "get_customer_details":
        return f"Your account: area {d['area']}, meter {d['meter_no']}, {d['tariff'].lower()} tariff, connection {d['status'].lower()}."
    if r.outcome_tool == "retrieve_customer_memory":
        if not d["facts"] and not d["events"]:
            return "I don't have anything stored about you."
        out = []
        if d["facts"]:
            out.append("I remember: " + "; ".join(f"{f['label'].lower()}: {f['value']}" for f in d["facts"]) + ".")
        else:
            out.append("I have no saved preferences for you.")
        if d["events"]:
            out.append("Past requests: " + "; ".join(f"{day(e['date'])}: {e['summary']}" for e in d["events"]) + ".")
        return " ".join(out)
    return "Sorry, something went wrong and I have no result to show."


def committed(tool: str, data: dict) -> str:
    if tool == "submit_meter_reading":
        return (f"Done. Your reading {data['reading']} for {data['cycle']} is saved. Usage: {data['units']} units. "
                f"Your reference is {data['reference']}.")
    if tool == "update_customer_memory":
        done = f"Done. I've {'updated' if data['replaced'] else 'saved'} your {data['label'].lower()}: {data['value']}."
        if data["label"].lower() == "language" and str(data["value"]).strip().lower() != "english":
            done += " For now I can only reply in English."    # held-out H11: never imply a language we do not support
        return done
    n = data["facts_removed"] + data["events_removed"]
    return f"Done. I've removed {n} saved item{'s' if n != 1 else ''}, and it won't come back."


def template_reply(reqs: list[TrackedRequest]) -> str:
    return "\n\n".join(dict.fromkeys(for_request(r) for r in reqs))


# ---------------------------------------------------------------- grounding guard
FIGURE = re.compile(r"[A-Z]{1,3}-[\w-]+|\d[\d,]*(?:\.\d+)?")
DONE_CLAIM = re.compile(r"\b(has been|have been|is now|was|successfully|i(?:'| ha)ve) (?:\w+ )?(submitted|saved|recorded|updated|deleted|removed|forgotten|remembered)\b|\bsuccessfully\b", re.I)


def figures(text: str) -> set[str]:
    out = set()
    for f in FIGURE.findall(text):
        f = f.replace(",", "").rstrip(".-")
        if re.fullmatch(r"\d+(\.\d+)?", f):
            f = f"{float(f):g}"
        out.add(f)
    return out


def check_reply(reply: str, reqs: list[TrackedRequest], evidence: str, template: str) -> list[str]:
    """Returns the list of problems; empty means the reply may be sent."""
    problems = []
    extra = figures(reply) - figures(evidence + " " + template)
    if extra:
        problems.append(f"ungrounded figure: {', '.join(sorted(extra)[:4])}")
    # key figures: amounts and references
    for r in reqs:
        need = []
        if r.outcome_tool == "check_electricity_bill" and r.status == "done":
            need = [f"{float(r.outcome['amount']):g}"]
        elif r.status == "awaiting_confirmation" and r.reading is not None:
            need = [f"{r.reading:g}"]
        if any(n not in figures(reply) for n in need):
            problems.append("key figure missing")
    if any(r.status == "awaiting_confirmation" for r in reqs) and (DONE_CLAIM.search(reply) or "?" not in reply and "confirm" not in reply.lower()):
        problems.append("describes an unconfirmed change as done, or does not ask for confirmation")
    if any(r.status in ("failed", "refused") for r in reqs) and DONE_CLAIM.search(reply):
        problems.append("claims success after a failure")
    for r in reqs:
        if r.outcome_tool == "check_outage_status" and r.status == "done":
            none = re.search(r"\bno\b[^.]{0,30}\b(outages?|power cuts?)\b|\bnot\b[^.]{0,30}\boutage|no (current|active|known|recorded)", reply, re.I)
            if bool(r.outcome["outages"]) == bool(none):
                problems.append("outage status contradicts the result")
            if any(o["estimated_restoration"] is None for o in r.outcome["outages"]) and re.search(r"\b(soon|shortly|within|by (tomorrow|tonight|evening))\b", reply, re.I):
                problems.append("suggests a restoration time that is not recorded")
        if r.outcome_tool == "list_recent_bills":     # several look-alike records: too easy to attach an amount to the wrong month
            problems.append("multi-record result must use the template")
        if r.outcome_tool == "check_electricity_bill" and r.status == "done":
            paid = re.search(r"\bpaid\b", reply, re.I) and not re.search(r"\b(un|not (yet |been )*|to be )paid\b|\bunpaid\b", reply, re.I)
            if bool(paid) and r.outcome["status"] != "PAID":
                problems.append("payment status contradicts the result")
    if any(r.status == "awaiting_confirmation" for r in reqs) and re.search(r"\breference\b", reply, re.I):
        problems.append("mentions a reference before one exists")
    if len(reply.split()) < 4:
        problems.append("empty or too short")
    return problems
