from datetime import date

from memory.long_term import LongTermMemory
from memory.privacy import Redactor


def mem(ctx, cid="C1001", day=date(2026, 11, 20)):
    return LongTermMemory(ctx.conn, cid, day)


def test_change_replaces_old(ctx):
    m = mem(ctx)
    m.save_fact("contact_channel", "by SMS please")
    r = mem(ctx, day=date(2026, 12, 1)).save_fact("contact_channel", "email")
    assert r["replaced"] and r["version"] == 2
    assert [f["value"] for f in m.facts()] == ["email"]
    assert not ctx.conn.execute("SELECT 1 FROM memory_index WHERE item_type='fact' AND term='mail'").fetchall()


def test_customers_are_isolated(ctx):
    mem(ctx).save_fact("preferred_name", "Ash")
    assert mem(ctx, "C1002").facts() == [] and mem(ctx, "C1002").retrieve("what is my name") == []


def test_forget_clears_every_store(ctx, db):
    m = mem(ctx)
    ctx.conn.execute("INSERT INTO sessions VALUES ('S1','C1001','a','a',0,'{\"note\":\"Zephyrine\"}')")
    ctx.conn.execute("INSERT INTO turns(session_id,turn_no,role,text,digest) VALUES ('S1',1,'user','Call me Zephyrine','name Zephyrine')")
    ctx.conn.execute("INSERT INTO pending_actions VALUES ('P','S1','C1001','update_customer_memory',"
                     "'{\"key\":\"preferred_name\",\"value\":\"Zephyrine\"}','remember Zephyrine','DONE','a',NULL)")
    m.save_fact("preferred_name", "Zephyrine")
    m.add_event("chat", "Asked to be called Zephyrine")
    m.save_fact("contact_channel", "email")
    r = m.forget("preferred_name")
    assert r["facts_removed"] == 1 and r["events_removed"] == 1
    dump = "\n".join(ctx.conn.iterdump()).lower()
    assert "zephyrine" not in dump and "email" in dump
    ctx.conn.close()
    raw = db.read_bytes().lower()  # secure_delete: the value is gone from the file itself, not just unlinked
    assert b"zephyrine" not in raw


def test_ranking(ctx):
    m = mem(ctx)
    m.save_fact("home_equipment", "oxygen concentrator")
    m.save_fact("preferred_name", "Ash")
    m.add_event("meter_reading", "Submitted meter reading 15240", 0.7)
    assert m.retrieve("there is a power outage", k=1)[0].key == "home_equipment"
    assert m.retrieve("my last meter reading", k=1)[0].key == "meter_reading"


def test_redactor(ctx):
    mem(ctx).save_fact("preferred_name", "Ash")
    r = Redactor(ctx.conn, "C1001")
    s = r.text('Hi Ash / Asha Verma, C1001, asha.c1001@example.com, 00000-10001, {"fact_value": "oxygen"} reading 15240')
    for bad in ("Ash", "Verma", "C1001", "@example", "10001", "oxygen"):
        assert bad not in s
    assert "15240" in s
