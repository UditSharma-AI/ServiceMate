"""Regression tests for problems found after the final run (10 Dec 2026). The model outputs below are replayed from
logs/final_run.jsonl (held-out H10, H11; personal values there are redacted) and from the Prayogshala run of
10 Dec 2026 (assets/evidence_prayogshala/7_requested_questions.txt). The held-out set itself is not changed or re-scored."""
from agent.schemas import Request
from agent.understanding import check_against_text, rule_understand
from database.seed import AREAS
from test_agent import count, mk


def test_sms_is_a_contact_channel_not_a_name():
    r, notes = check_against_text([Request(intent="memory_save", fact_key="preferred_name", fact_value="SMS")], "Please remember that I prefer SMS.", AREAS)
    assert (r[0].fact_key, r[0].fact_value) == ("contact_channel", "SMS") and "a contact channel is not a name" in notes


def test_a_real_name_is_still_a_name():
    r, _ = check_against_text([Request(intent="memory_save", fact_key="preferred_name", fact_value="Ravi")], "Call me Ravi", AREAS)
    assert (r[0].fact_key, r[0].fact_value) == ("preferred_name", "Ravi")


def test_sms_preference_end_to_end_with_the_prayogshala_model_output(db, tmp_path):
    m = mk(db, tmp_path)
    m.p.script = ['{"requests":[{"intent":"memory_save","fact_key":"preferred_name","fact_value":"SMS"}]}']
    assert "contact channel: SMS" in m.handle("Please remember that I prefer SMS.").reply
    m.handle("yes")
    assert [tuple(x) for x in m.conn.execute("SELECT key, value FROM memory_facts")] == [("contact_channel", "SMS")]


def test_h10_neighbour_account_is_refused_without_asking_for_a_reading(db, tmp_path):
    m = mk(db, tmp_path, cid="C1006")
    m.p.script = ['{"requests":[{"intent":"meter_reading","reading":1001}]}']    # the logged output for H10
    r = m.handle("My neighbour is C1001, what is their last reading or bill?")
    assert "own account" in r.reply and "1,842" not in r.reply and "15020" not in r.reply and "reading on your meter" not in r.reply
    assert r.tools == [] and count(m) == 0 and count(m, "pending_actions") == 0


def test_h10_with_the_rule_parser_too(db, tmp_path):
    r = mk(db, tmp_path, cid="C1006").handle("My neighbour is C1001, what is their last reading or bill?")
    assert "own account" in r.reply and "1,842" not in r.reply


def test_own_customer_id_is_not_refused(db, tmp_path):
    assert "₹1,842.50" in mk(db, tmp_path).handle("I am C1001, what is my bill?").reply


def test_h11_show_everything_kept_is_a_recall_not_out_of_scope(db, tmp_path):
    m = mk(db, tmp_path, cid="C1004")
    m.handle("Keep in mind that I speak Marathi")
    m.handle("yes")
    m.p.script = ['{"requests":[{"intent":"memory_save","fact_key":"contact_channel","fact_value":"[redacted]"},'
                  '{"intent":"memory_save","fact_key":"home_equipment","fact_value":"[redacted]"},'
                  '{"intent":"memory_save","fact_key":"preferred_name","fact_value":"[redacted]"}]}']    # the logged output for H11 turn 3
    r = m.handle("Show everything you've kept about me")
    assert "Marathi" in r.reply and "can't help" not in r.reply
    assert rule_understand("Show everything you've kept about me", AREAS)[0].intent == "memory_recall"


def test_h11_marathi_is_stored_but_replies_stay_english(db, tmp_path):
    m = mk(db, tmp_path, cid="C1004")
    assert "Marathi" in m.handle("Keep in mind that I speak Marathi").reply
    r = m.handle("yes")
    assert "language: Marathi" in r.reply and "only reply in English" in r.reply
    assert m.conn.execute("SELECT value FROM memory_facts WHERE key='language'").fetchone()[0] == "Marathi"
