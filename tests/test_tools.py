import threading
from datetime import date

from database.db import authenticate, connect
from tools.base import ToolContext
from tools.registry import commit, execute
from conftest import ANCHOR


def run(ctx, name, **a):
    return execute(name, a, ctx)[0]


def subs(ctx):
    return ctx.conn.execute("SELECT COUNT(*) FROM meter_submissions").fetchone()[0]


def test_auth(ctx):
    assert authenticate(ctx.conn, "C1001", "1001")
    assert not authenticate(ctx.conn, "C1001", "1002")
    assert not authenticate(ctx.conn, "C9999", "1001")


def test_latest_and_named_bill(ctx):
    r = run(ctx, "check_electricity_bill")
    assert r.ok and r.data["amount"] == "1842.50" and r.data["status"] == "UNPAID"
    assert run(ctx, "check_electricity_bill", month="September").data["amount"] == "1675.00"
    r = run(ctx, "check_electricity_bill", month="January")
    assert r.error_code == "NO_BILL" and "list_recent_bills" in r.hint


def test_overdue_is_derived_from_date(ctx):
    ctx.today = date(2026, 12, 20)
    assert run(ctx, "check_electricity_bill").data["status"] == "OVERDUE"


def test_ownership(ctx):
    for t in ("check_electricity_bill", "get_customer_details", "get_previous_meter_reading"):
        assert run(ctx, t, customer_id="C1002").error_code == "NOT_OWNER"
        assert run(ctx, t, customer_id="C1001").ok


def test_outages(ctx):
    assert run(ctx, "check_outage_status", area="lakeview").data["outages"][0]["estimated_restoration"].endswith("18:30")
    assert run(ctx, "check_outage_status", area="Old Harbour").data["outages"][0]["estimated_restoration"] is None
    assert run(ctx, "check_outage_status", area="Rosewood").data["outages"] == []
    assert run(ctx, "check_outage_status", area="Atlantis").error_code == "UNKNOWN_AREA"
    assert run(ctx, "check_outage_status").error_code == "MISSING_AREA"


def test_propose_does_not_write(ctx):
    r = run(ctx, "submit_meter_reading", reading=15240)
    assert r.ok and r.needs_confirmation and "220 units" in r.preview and subs(ctx) == 0


def test_reading_rules(ctx):
    assert run(ctx, "submit_meter_reading", reading=14000).error_code == "LOWER_THAN_PREVIOUS"
    assert run(ctx, "submit_meter_reading", reading=99000).error_code == "IMPLAUSIBLE"
    assert run(ctx, "submit_meter_reading", reading=-5).error_code == "BAD_ARGUMENTS"
    assert run(ctx, "submit_meter_reading", reading="abc").error_code == "BAD_ARGUMENTS"
    assert run(ctx, "submit_meter_reading", reading=1, confirmed=True).error_code == "BAD_ARGUMENTS"
    ctx.customer_id = "C1005"
    assert run(ctx, "submit_meter_reading", reading=5300).error_code == "ACCOUNT_DISCONNECTED"


def test_commit_and_duplicate(ctx):
    a = commit("submit_meter_reading", {"reading": 15240}, ctx)[0]
    assert a.ok and a.data["reference"].startswith("MR-202611-")
    b = commit("submit_meter_reading", {"reading": 15250}, ctx)[0]
    assert b.error_code == "DUPLICATE" and b.data["reference"] == a.data["reference"] and subs(ctx) == 1
    ctx.today = date(2026, 12, 5)
    assert commit("submit_meter_reading", {"reading": 15500}, ctx)[0].ok and subs(ctx) == 2


def test_concurrent_commits_write_once(db):
    out = []

    def go():
        c = connect(db)
        out.append(commit("submit_meter_reading", {"reading": 15240},
                          ToolContext(c, "C1001", "S", ANCHOR))[0])
    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sum(r.ok for r in out) == 1 and sum(r.error_code == "DUPLICATE" for r in out) == 7


def test_fault_is_reported_and_nothing_written(ctx):
    ctx.faults = {"submit_meter_reading": 1}
    r = commit("submit_meter_reading", {"reading": 15240}, ctx)[0]
    assert not r.ok and r.retryable and subs(ctx) == 0
    assert commit("submit_meter_reading", {"reading": 15240}, ctx)[0].ok
