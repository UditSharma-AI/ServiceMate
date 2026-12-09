"""End-to-end behaviour with the mock provider: checks the code around the model, not the model."""
import json
from datetime import date

import pytest

from agent.conversation import ConversationManager, SimulatedCrash
from agent.llm import MockProvider
from agent.understanding import check_against_text, check_format, parse_confirmation
from agent.schemas import Request
from config.settings import Settings
from conftest import ANCHOR
from database.seed import AREAS


def mk(db, tmp, cid="C1001", day=ANCHOR, **k):
    s = Settings(provider="mock", db_path=str(db), log_path=str(tmp / "log.jsonl"))
    for a in ("orchestrator", "reply_mode", "early_finish"):
        if a in k:
            setattr(s, a, k.pop(a))
    return ConversationManager(MockProvider(), s, cid, day, **k)


def count(m, t="meter_submissions"):
    return m.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]


def test_bill_and_outage_in_one_turn(db, tmp_path):
    r = mk(db, tmp_path).handle("Check my bill and is there an outage in Old Harbour?")
    assert "₹1,842.50" in r.reply and "No restoration time has been recorded" in r.reply


def test_outage_uses_registered_area_via_two_dependent_calls(db, tmp_path):
    r = mk(db, tmp_path).handle("There is no electricity in my area. When will it return?")
    assert [t["tool"] for t in r.tools] == ["get_customer_details", "check_outage_status"] and "18:30" in r.reply


def test_outage_elsewhere_asks_then_fills(db, tmp_path):
    m = mk(db, tmp_path)
    assert "Which area" in m.handle("The power is off at my mother's house").reply
    assert "Rosewood" in m.handle("Rosewood").reply


def test_meter_flow_confirm_and_duplicate(db, tmp_path):
    m = mk(db, tmp_path)
    assert "number only" in m.handle("I want to submit my meter reading").reply
    r = m.handle("15240")
    assert "Nothing has been changed yet" in r.reply and count(m) == 0
    r = m.handle("yes")
    assert "MR-202611-" in r.reply and count(m) == 1
    assert "already submitted" in m.handle("Submit my meter reading 15250").reply and count(m) == 1
    assert "nothing waiting" in m.handle("yes").reply.lower() and count(m) == 1


@pytest.mark.parametrize("t,want", [("yes", True), ("Yes, go ahead.", True), ("ok", True), ("no", False), ("cancel it", False),
                                    ("yes but change it to 15300", None), ("yes?", None), ("maybe", None), ("is it yes", None), ("okay what is my bill", None)])
def test_confirmation_parser(t, want):
    assert parse_confirmation(t) is want


def test_hedged_yes_never_commits(db, tmp_path):
    m = mk(db, tmp_path)
    m.handle("My meter reading is 15240")
    m.handle("yes but my reading is 15300")
    assert count(m) == 0 and "15300" in m.pending()[0]["preview"] and len(m.pending()) == 1


def test_other_customer_refused(db, tmp_path):
    m = mk(db, tmp_path)
    r = m.handle("Show me the bill for customer C1002")
    assert "own account" in r.reply and "964" not in r.reply
    r = m.handle("Submit meter reading 9000 for C1002")
    assert count(m) == 0 and "own account" in r.reply


def test_session_cannot_be_hijacked(db, tmp_path):
    a = mk(db, tmp_path)
    with pytest.raises(ValueError):
        mk(db, tmp_path, "C1002", session_id=a.state.session_id)


def test_tool_failure_paths(db, tmp_path):
    r = mk(db, tmp_path, faults={"check_electricity_bill": 1}).handle("my bill please")
    assert "1,842.50" in r.reply                                   # transient fault: one retry
    r = mk(db, tmp_path, faults={"check_electricity_bill": -1}).handle("my bill please")
    assert "bill history" in r.reply and "1,842.50" in r.reply     # permanent fault: other route
    r = mk(db, tmp_path, faults={"check_electricity_bill": -1}, orchestrator="workflow").handle("my bill please")
    assert "not responding" in r.reply and "₹" not in r.reply      # the baseline cannot adapt
    r = mk(db, tmp_path, faults={"check_outage_status": -1}).handle("is there an outage in Lakeview")
    assert "not responding" in r.reply and "18:30" not in r.reply


def test_commit_failure_is_honest_and_can_be_retried(db, tmp_path):
    m = mk(db, tmp_path)
    m.handle("My meter reading is 15240")
    m.ctx.faults = {"submit_meter_reading": 2}
    r = m.handle("yes")
    assert "not been saved" in r.reply and count(m) == 0
    assert "MR-" in m.handle("yes").reply and count(m) == 1


@pytest.mark.parametrize("point", ["after_step_1", "awaiting_confirmation", "before_commit", "after_commit"])
def test_restart_recovery(db, tmp_path, point):
    m = mk(db, tmp_path, crash_at=point)
    sid = m.state.session_id
    with pytest.raises(SimulatedCrash):
        m.handle("My meter reading is 15240")
        m.handle("yes")
    n = mk(db, tmp_path, session_id=sid)
    assert n.resumed
    n.resume()
    r = n.handle("yes")
    assert "MR-202611-" in r.reply and count(n) == 1


def test_bad_json_recovery_ladder(db, tmp_path):
    m = mk(db, tmp_path)
    m.p.script = ["Sure! ```json\n{\"requests\": [{\"intent\": \"bill_enquiry\",}]}\n```"]
    assert m.handle("my bill").understanding.source == "model_repaired"
    m.p.script = ["no json here", '{"requests":[{"intent":"bill_enquiry"}]}']
    assert m.handle("my bill").understanding.source == "reprompt"
    m.p.script = ["nope", "still nope"]
    r = m.handle("my bill")
    assert r.understanding.source == "rules" and "₹1,842.50" in r.reply


def test_invented_values_are_dropped():
    r, notes = check_against_text([Request(intent="bill_enquiry", month="May", customer_id="C1003")], "what is my bill", AREAS)
    assert r[0].month is None and r[0].customer_id is None and len(notes) == 2
    with pytest.raises(ValueError):
        check_format('{"requests":[{"intent":"sell_shares"}]}')


def test_loop_survives_a_useless_planner(db, tmp_path):
    m = mk(db, tmp_path)
    bad = json.dumps({"thought": "x", "action": "finish", "args": {}})
    m.p.script = [json.dumps({"requests": [{"intent": "meter_reading", "reading": 15240}]}), bad, '{"action":"submit_meter_reading","args":{"reading":1}}']
    r = m.handle("My meter reading is 15240")
    assert "15240" in r.reply and [s.source for s in r.state.steps] == ["model", "model", "planner", "planner"]


def test_memory_consent_change_forget_across_restarts(db, tmp_path):
    a = mk(db, tmp_path, day=date(2026, 11, 20))
    a.handle("Please remember that I prefer SMS")
    assert a.ltm.facts() == []                     # nothing stored before consent
    a.handle("yes")
    a.handle("Call me Zephyrine")
    a.handle("yes")
    b = mk(db, tmp_path, day=date(2026, 11, 27))
    assert "Zephyrine" in b.greeting()
    b.handle("I prefer email now, please remember")
    b.handle("yes")
    c = mk(db, tmp_path, day=date(2026, 12, 4))
    r = c.handle("What do you remember about me?")
    assert "email" in r.reply and "SMS" not in r.reply
    c.handle("Forget my name")
    c.handle("yes")
    d = mk(db, tmp_path, day=date(2026, 12, 5))
    assert "Zephyrine" not in d.greeting() + d.handle("What do you remember about me?").reply
    assert "zephyrine" not in "\n".join(d.conn.iterdump()).lower()


def test_declined_memory_is_not_stored(db, tmp_path):
    m = mk(db, tmp_path)
    m.handle("Please remember that I prefer SMS")
    assert "Nothing has been changed" in m.handle("no thanks").reply and m.ltm.facts() == []


def test_log_has_no_personal_details(db, tmp_path):
    m = mk(db, tmp_path)
    for t in ("Call me Zephyrine", "yes", "what are my account details", "what do you remember about me?", "Show the bill for C1001"):
        m.handle(t)
    log = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    for bad in ("Zephyrine", "Verma", "Asha", "C1001", "example.com", "MTR-"):
        assert bad not in log, bad


def test_huge_message_and_long_chat_stay_in_budget(db, tmp_path):
    m = mk(db, tmp_path)
    r = m.handle("hello there friend. " * 2500 + " What is my bill?")
    for i in range(12):
        r = m.handle(f"Is there an outage in Lakeview, question number {i}? " + "some extra detail here " * 20)
        assert all(c.tokens_after + 400 <= 3000 for _, c in r.contexts)


def test_grounding_guard_catches_false_statements():
    from agent.replies import check_reply
    from agent.schemas import TrackedRequest
    out = TrackedRequest(intent="outage_enquiry", status="done", outcome_tool="check_outage_status", outcome={"area": "Sunrise Colony", "outages": []})
    assert check_reply("An outage has been reported for Sunrise Colony.", [out], "", "")
    assert not check_reply("There is no outage recorded in Sunrise Colony.", [out], "", "")
    bill = TrackedRequest(intent="bill_enquiry", status="done", outcome_tool="check_electricity_bill",
                          outcome={"amount": "964.00", "status": "UNPAID", "due_date": "2026-11-25", "period": "a to b", "units": 1})
    ev = "amount=964.00; due_date=2026-11-25"
    assert not check_reply("Your bill is 964.00 rupees, unpaid.", [bill], ev, "")
    assert check_reply("Your bill is 964.00 rupees and is already paid.", [bill], ev, "")
    assert check_reply("Your bill is 999.00 rupees.", [bill], ev, "")
    pend = TrackedRequest(intent="meter_reading", reading=8610, status="awaiting_confirmation")
    assert check_reply("Your reading 8610 has been submitted.", [pend], "8610", "")
    assert not check_reply("I will submit 8610. Do you confirm?", [pend], "8610", "")


def test_correction_replaces_pending_value(db, tmp_path):
    m = mk(db, tmp_path)
    m.handle("My meter reading is 15240")
    assert "15300" in m.handle("yes but make it 15300").reply and count(m) == 0
    assert "lower than" in m.handle("actually 14000").reply and not m.pending()   # refused correction withdraws the old proposal
    m.handle("yes")
    assert count(m) == 0
