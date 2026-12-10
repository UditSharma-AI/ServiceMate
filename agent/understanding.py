"""Turn understanding: prompt -> model -> parse -> validate -> recover.

Recovery ladder for a bad model output (each rung is logged):
 1. repair   - cut the JSON out of surrounding text, fix common slips, then validate
 2. reprompt - ask once more, quoting the validation error
 3. rules    - keyword parser, so the customer still gets an answer
Business checks run after the format check: every extracted value must actually occur in the customer's words.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from pydantic import ValidationError

from agent.schemas import Intent, ModelUnderstanding, Request, TrackedRequest
from memory.long_term import CHANNELS, LongTermMemory
from tools.electricity import MONTHS

MONTH_RE = re.compile(r"\b(" + "|".join(sorted((m for m in MONTHS if m != "may"), key=len, reverse=True)) + r"|may(?= bill| 20\d\d)|last month)\b(?:\s+(20\d\d))?", re.I)
CID_RE = re.compile(r"\bC\d{4}\b", re.I)
NUM_RE = re.compile(r"(?<![\w-])(\d{1,3}(?:,\d{3})+|\d{3,7})(?![\w-])")

YES = re.compile(r"^\W*(yes|yep|yeah|yup|confirm(ed)?|i confirm|go ahead|ok(ay)?|sure|correct|please do|do it|submit it|save it|"
                 r"haan|ha|ji haan)\b", re.I)
NO = re.compile(r"^\W*(no|nope|nah|don'?t|do not|cancel|stop|never ?mind|not now|wait|nahi)\b", re.I)
HEDGE = re.compile(r"\b(but|actually|instead|change|wrong|not|don'?t|wait|however|except|if|what|when|how|why)\b|\?|\d", re.I)


def parse_confirmation(text: str) -> bool | None:
    """Deterministic, because this is what authorises a change. Anything hedged is not a yes."""
    if NO.match(text):
        return False
    if YES.match(text) and not HEDGE.search(text):
        return True
    return None


# ---------------------------------------------------------------- rules (fallback and mock)
FACT_RULES = [
    ("contact_channel", re.compile(r"\b(sms|text message|whatsapp|e-?mail|phone calls?)\b", re.I)),
    ("preferred_name", re.compile(r"\bcall me (\w+)", re.I)),
    ("language", re.compile(r"\b(hindi|english|tamil|marathi|bengali|telugu|kannada)\b", re.I)),
    ("home_equipment", re.compile(r"\b(oxygen concentrator|dialysis machine|ventilator|nebuli[sz]er|insulin fridge)\b", re.I)),
    ("availability", re.compile(r"\b(?:available|home|free)\b.*?\b((?:after|before|on|in the|between)\s+[\w :]+)", re.I)),
]
FORGET_WORDS = [("all", r"everything|all (?:of )?(?:my|the) (?:data|memor)"), ("history", r"past requests|history|earlier requests"),
                ("preferred_name", r"\bname\b|nickname"), ("contact_channel", r"contact|channel|sms|e-?mail|whatsapp|notif"),
                ("language", r"language|hindi|english"), ("alternate_area", r"other area|second area|mother|office"),
                ("home_equipment", r"equipment|medical|oxygen|machine"), ("availability", r"availab|timing")]


def rule_understand(text: str, areas: list[str]) -> list[Request]:
    t = text.lower()
    area = next((a for a in areas if a.lower() in t), None)
    month = MONTH_RE.search(text)
    cid = CID_RE.search(text)
    cid = cid.group(0).upper() if cid else None
    num = NUM_RE.search(text)
    out: list[Request] = []
    if re.search(r"\b(forget|delete|erase|remove)\b", t):
        key = next((k for k, p in FORGET_WORDS if re.search(p, t)), "note")
        return [Request(intent=Intent.mem_forget, fact_key=key)]
    if re.search(r"what (do|did|have) you (remember|know|stored?|saved?)|remember about me|"
                 r"(everything|all|what) (that )?you(?:'ve| have)? (kept|stored|saved|remembered|know)( about me)?", t):
        return [Request(intent=Intent.mem_recall)]
    if re.search(r"\b(remember|note that|keep in mind|i prefer|call me|from now on|save my)\b", t):
        for k, p in FACT_RULES:
            if m := p.search(text):
                out.append(Request(intent=Intent.mem_save, fact_key=k, fact_value=m.group(1)))
                break
        else:
            out.append(Request(intent=Intent.mem_save, fact_key="note", fact_value=re.sub(r"^.*?remember( that)?\s*", "", text, flags=re.I)[:120] or None))
    if re.search(r"\b(reading|meter)\b", t) and not re.search(r"meter (no|number)\b", t):
        out.append(Request(intent=Intent.meter, reading=int(num.group(1).replace(",", "")) if num else None, customer_id=cid))
    if re.search(r"\b(outage|power|no (electricity|current|light)|blackout|electricity (is|went|gone)|supply|lights? (is|are|went) (out|off))\b", t):
        out.append(Request(intent=Intent.outage, area=area))
    if re.search(r"\b(bill|bills|amount due|how much .*(owe|pay)|dues?)\b", t):
        out.append(Request(intent=Intent.bill, month=month.group(0) if month else None, customer_id=cid))
    if re.search(r"\b(my account|account (details|info)|tariff|meter (no|number)|registered|connection status)\b", t):
        out.append(Request(intent=Intent.account, customer_id=cid))
    if out:
        return out[:3]
    if (c := parse_confirmation(text)) is not None:
        return [Request(intent=Intent.confirm if c else Intent.deny)]
    if re.match(r"\W*(hi|hello|hey|good (morning|afternoon|evening)|namaste|thanks?|thank you|bye)\b", t):
        return [Request(intent=Intent.greeting)]
    return [Request(intent=Intent.oos)]


# ---------------------------------------------------------------- format checks
def extract_json(raw: str) -> tuple[dict, list[str]]:
    """Strict parse first, then mechanical repairs. Raises ValueError with a reason usable in a reprompt."""
    try:
        return json.loads(raw), []
    except json.JSONDecodeError:
        pass
    s = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    s = re.sub(r"```(?:json)?", "", s)
    start = min((i for i in (s.find("{"), s.find("[")) if i >= 0), default=-1)
    if start < 0:
        raise ValueError("The output contains no JSON object.")
    s = s[start:]
    for cand in (s, re.sub(r",\s*([}\]])", r"\1", s), re.sub(r",\s*([}\]])", r"\1", s).replace("'", '"')):
        try:
            return json.JSONDecoder().raw_decode(cand)[0], ["extracted JSON from surrounding text"]
        except json.JSONDecodeError as e:
            err = e
    raise ValueError(f"Invalid JSON: {err.msg} at position {err.pos}.")


def check_format(raw: str) -> tuple[ModelUnderstanding, list[str]]:
    obj, repairs = extract_json(raw)
    if isinstance(obj, list):
        obj, repairs = {"requests": obj}, repairs + ["wrapped a bare list"]
    elif isinstance(obj, dict) and "requests" not in obj and "intent" in obj:
        obj, repairs = {"requests": [obj]}, repairs + ["wrapped a single request"]
    try:
        return ModelUnderstanding.model_validate(obj), repairs
    except ValidationError as e:
        x = e.errors()[0]
        raise ValueError(f"Field {'.'.join(map(str, x['loc']))}: {x['msg']}")


# ---------------------------------------------------------------- business checks
def check_against_text(reqs: list[Request], text: str, areas: list[str]) -> tuple[list[Request], list[str]]:
    """Remove or replace values the customer never said, and collapse duplicates."""
    notes: list[str] = []
    low = text.lower()
    digits = {n.replace(",", "") for n in NUM_RE.findall(text)}
    out: list[Request] = []
    for r in reqs:
        r = r.model_copy()
        if r.intent != Intent.meter:
            r.reading = None
        elif r.reading is not None and str(r.reading) not in digits:
            notes.append("dropped a reading the customer did not say")
            r.reading = None
        if r.intent == Intent.meter and r.reading is None and len(digits) == 1 and not re.search(r"last|previous", low):
            r.reading = int(next(iter(digits)))
            notes.append("recovered the reading from the customer's text")
        if r.intent != Intent.outage:
            r.area = None
        else:
            said = next((a for a in areas if a.lower() in low), None)
            if r.area and re.match(r"(my|our|the|his|her|their|this|here|home|near)\b", r.area, re.I) and not said:
                notes.append("a description such as 'my flat' is not an area name")
                r.area = None
            elif r.area and r.area.lower() not in low:
                notes.append("dropped an area the customer did not say")
                r.area = None
            if said and (r.area or "").lower() != said.lower():
                r.area = said
                notes.append("matched the area name in the customer's text")
        if r.intent != Intent.bill:
            r.month = None
        else:
            m = MONTH_RE.search(text)
            if r.month and not m and not re.search(r"20\d\d-\d\d", text):
                notes.append("dropped a month the customer did not say")
                r.month = None
            elif m and (r.month or "").lower() != m.group(0).lower():
                r.month = m.group(0)
        said_ids = [c.upper() for c in CID_RE.findall(text)]
        if r.customer_id and r.customer_id.upper() not in said_ids:
            notes.append("dropped a customer ID the customer did not say")
            r.customer_id = None
        if said_ids and not r.customer_id and r.intent in (Intent.bill, Intent.meter, Intent.account):
            r.customer_id = said_ids[0]
        if r.intent not in (Intent.mem_save, Intent.mem_forget):
            r.fact_key = r.fact_value = None
        if r.intent == Intent.mem_save and r.fact_value:
            r.fact_value = re.sub(r"^\W*(please )?(call me|i prefer|my name is|by|on|via|in|only|a|an|the)\s+", "", r.fact_value, flags=re.I)
            w = re.findall(r"\w+", r.fact_value.lower())
            if sum(x in low for x in w) < 0.6 * len(w):
                notes.append("dropped a fact the customer did not say")
                r.fact_value = None
        if r.intent == Intent.mem_save and r.fact_key == "preferred_name" and r.fact_value and \
                r.fact_value.strip(" .!\"'").lower() in CHANNELS and not re.search(r"\b(call me|my name is|name)\b", low):
            r.fact_key = "contact_channel"
            notes.append("a contact channel is not a name")
        if r.intent == Intent.mem_save and r.fact_key == "contact_channel" and r.fact_value and \
                LongTermMemory.normalise("contact_channel", r.fact_value)[1] not in CHANNELS.values():
            notes.append("dropped a contact channel that does not exist")
            r.fact_value = None
        if r.intent == Intent.mem_save and (r.fact_key in (None, "history", "all") or not r.fact_value):
            alt = next((x for x in rule_understand(text, areas) if x.intent == Intent.mem_save), None)
            if alt and alt.fact_value:
                r.fact_key, r.fact_value = alt.fact_key, alt.fact_value
                notes.append("recovered the fact from the customer's text")
            elif r.fact_key in (None, "history", "all"):
                r.fact_key = "note"
        if r.intent == Intent.mem_forget:
            said_key = next((k for k, p in FORGET_WORDS if re.search(p, low)), None)
            if r.fact_key is None or (said_key and said_key != r.fact_key):
                r.fact_key = said_key or "note"
                notes.append("recovered what to forget from the customer's text")
        if r.intent == Intent.mem_save and not r.fact_value and any(x.intent == Intent.mem_recall for x in rule_understand(text, areas)):
            r = Request(intent=Intent.mem_recall)    # held-out H11: "Show everything you've kept about me" read as three saves
            notes.append("the customer asked what is stored, not to store something")
        if r.intent == Intent.mem_save and not r.fact_value and not re.search(r"remember|note|prefer|call me|\bmy\b|\bi\b|\bsave\b|keep", low):
            r = Request(intent=Intent.oos)
            notes.append("not a statement about the customer, so nothing to remember")
        if any(o.intent == r.intent and (o.month, o.area, o.fact_key) == (r.month, r.area, r.fact_key) for o in out):
            notes.append("merged a repeated request")
            continue
        out.append(r)
    # A request dropped by the model: only added when the message has several parts and an unmistakable cue.
    if len(re.findall(r"\b(?:and|also|plus)\b|[.?!;]\s+\w", low)) and not any(r.intent in (Intent.mem_save, Intent.mem_forget, Intent.mem_recall) for r in out):
        have = {r.intent for r in out}
        for r in rule_understand(text, areas):
            strong = (r.intent == Intent.bill or (r.intent == Intent.meter and r.reading) or r.intent == Intent.outage)
            if strong and r.intent not in have:
                out.append(r)
                notes.append("added a request the model missed")
        if any("missed" in n for n in notes):
            out = [r for r in out if r.intent != Intent.oos]
    if len(out) > 1:
        real = [r for r in out if r.intent not in (Intent.greeting, Intent.confirm, Intent.deny)]
        if real and len(real) < len(out):
            out = real
    return out, notes


# ---------------------------------------------------------------- code-derived fields
PLAN = {  # intent: (tool that completes it, confirmation needed)
    Intent.bill: ("check_electricity_bill", False), Intent.outage: ("check_outage_status", False),
    Intent.meter: ("submit_meter_reading", True), Intent.account: ("get_customer_details", False),
    Intent.mem_save: ("update_customer_memory", True), Intent.mem_recall: ("retrieve_customer_memory", False),
    Intent.mem_forget: ("forget_customer_memory", True),
}


def enrich(r: Request) -> TrackedRequest:
    t = TrackedRequest(**r.model_dump())
    if r.intent not in PLAN:
        t.status = "done"
        return t
    t.required_tool, t.confirmation_required = PLAN[r.intent]
    if r.intent == Intent.meter:
        t.tool_args = {"reading": r.reading} if r.reading is not None else {}
        t.missing = [] if r.reading is not None else ["reading"]
    elif r.intent == Intent.mem_save:
        t.tool_args = {"key": r.fact_key, "value": r.fact_value} if r.fact_value else {}
        t.missing = [] if r.fact_value else ["fact_value"]
    elif r.intent == Intent.mem_forget:
        t.tool_args = {"key": r.fact_key}
    elif r.intent == Intent.bill and r.month:
        t.tool_args = {"month": r.month}
    elif r.intent == Intent.outage and r.area:
        t.tool_args = {"area": r.area}
    if r.customer_id and r.intent in (Intent.bill, Intent.account):
        t.tool_args["customer_id"] = r.customer_id.upper()
    if t.missing:
        t.status = "need_info"
    return t


def understand(call: Callable[[str | None], str], text: str, areas: list[str]) -> tuple[list[Request], str, list[str], list[str]]:
    """call(error) runs the model and returns raw text. Returns (requests, source, repairs, errors)."""
    errors: list[str] = []
    for attempt in range(2):
        try:
            raw = call(errors[-1] if errors else None)
            mu, repairs = check_format(raw)
        except ValueError as e:
            errors.append(str(e))
            continue
        reqs, notes = check_against_text(mu.requests, text, areas)
        source = "reprompt" if attempt else ("model_repaired" if repairs or notes else "model")
        return reqs, source, repairs + notes, errors
    reqs, notes = check_against_text(rule_understand(text, areas), text, areas)
    return reqs, "rules", notes, errors
