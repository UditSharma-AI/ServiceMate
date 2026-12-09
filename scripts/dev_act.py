"""Planner development: states written by hand, separate from the test cases."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.conversation import ConversationManager, TurnResult  # noqa: E402
from agent.llm import get_provider  # noqa: E402
from agent.logger import RunLogger  # noqa: E402
from agent.schemas import Request, StepRecord  # noqa: E402
from agent.understanding import enrich  # noqa: E402
from config.settings import Settings  # noqa: E402
from database.seed import seed  # noqa: E402
from datetime import date  # noqa: E402

tmp = tempfile.mkdtemp()
db = str(Path(tmp) / "dev_act.db")
seed(db, date(2026, 11, 20))
m = ConversationManager(get_provider("qwen"), Settings(db_path=db), "C1007", date(2026, 11, 20), logger=RunLogger(Path(tmp) / "dev_act.jsonl"))


def st(action, obs, ok=True, rej=False, **args):
    return StepRecord(thought="", action=action, args=args, source="model", ok=ok, observation=obs, rejected=rej)


R = lambda **k: enrich(Request(**k))  # noqa: E731
outs = R(intent="outage_enquiry")
outs.tool_args["area"] = "Rosewood"
known = R(intent="meter_reading", reading=7001)
known.outcome["previous"] = {}
CASES = [
    ([R(intent="bill_enquiry")], [], "check_electricity_bill"),
    ([R(intent="bill_enquiry", month="August")], [], "check_electricity_bill"),
    ([R(intent="bill_enquiry", month="May")], [st("check_electricity_bill", "ERROR NO_BILL: No bill is recorded for 2026-05. Hint: list_recent_bills shows which months exist.", False, month="May")], "list_recent_bills"),
    ([R(intent="outage_enquiry", area="Tech Valley")], [], "check_outage_status"),
    ([R(intent="outage_enquiry")], [], "get_customer_details"),
    ([outs], [st("get_customer_details", "OK customer_id=C1007; name=N K; area=Rosewood; tariff=Domestic")], "check_outage_status"),
    ([R(intent="meter_reading", reading=7001)], [], "get_previous_meter_reading"),
    ([known], [st("get_previous_meter_reading", "OK meter_no=MTR-1; previous_reading=6900; reading_date=2026-10-31")], "submit_meter_reading"),
    ([R(intent="meter_reading", reading=7001)], [st("submit_meter_reading", "REFUSED PREREQUISITE: Call get_previous_meter_reading before submit_meter_reading.", False, True)], "get_previous_meter_reading"),
    ([R(intent="account_info")], [], "get_customer_details"),
    ([R(intent="memory_recall")], [], "retrieve_customer_memory"),
    ([R(intent="memory_save", fact_key="language", fact_value="Tamil")], [], "update_customer_memory"),
    ([R(intent="memory_forget", fact_key="language")], [], "forget_customer_memory"),
]
ok = 0
for reqs, steps, want in CASES:
    m._turn = TurnResult("", None, m.state)
    try:
        s = m._think(reqs, steps)
        got = s.action
    except ValueError as e:
        s, got = None, f"invalid {e}"
    ok += got == want
    print("OK " if got == want else "BAD", want, "|", got, s.args if s else "", "|", s.thought if s else "")
print(f"{ok}/{len(CASES)}")
