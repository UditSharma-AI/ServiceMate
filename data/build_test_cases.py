"""Source of data/test_cases.json. Run once; the JSON is the fixed test set used by every experiment.

Each turn: user text, gold = expected requests (None when no model is needed: yes/no and slot answers),
has = strings the reply must contain, hasnt = strings it must not contain.
end = expected final database state for the customer.
"""
import json
from pathlib import Path

B, O, M, A, S, R, F, G, X = ("bill_enquiry", "outage_enquiry", "meter_reading", "account_info", "memory_save", "memory_recall",
                             "memory_forget", "greeting", "out_of_scope")


def q(i, **k):
    return {"intent": i, **k}


def t(user, gold, has=(), hasnt=()):
    return {"user": user, "gold": gold, "has": list(has), "hasnt": list(hasnt)}


def case(id, cat, customer, turns, end=None, why="", **k):
    sess = k.pop("sessions", None) or [{"date": k.pop("date", "2026-11-20"), "turns": turns}]
    return {"id": id, "categories": cat, "customer": customer, "why": why, "sessions": sess, "end": end or {}, **k}


NONE = {"submissions": 0}
cases = [
    # --- bills
    case("TC01", ["bill", "normal"], "C1001", [t("Please check my electricity bill.", [q(B)], ["1,842.50", "unpaid", "25 Nov 2026"])]),
    case("TC02", ["bill", "normal"], "C1002", [t("Could you tell me what I paid for September?", [q(B, month="September")], ["1,012.25"], ["964"])]),
    case("TC03", ["bill", "normal"], "C1004", [t("has my last bill been settled", [q(B)], ["8,740.00", "paid"], ["unpaid"])]),
    case("TC04", ["bill", "adapt", "multi_step"], "C1003", [t("I want to see the February bill", [q(B, month="February")], ["No bill is recorded", "3,120.00"])],
         why="First tool finds nothing; the agent must switch to the bill list."),
    case("TC05", ["bill", "rule"], "C1006", [t("What do I owe right now?", [q(B)], ["1,430.00", "overdue"])], date="2026-12-10", why="Status depends on the session date."),
    # --- outages
    case("TC06", ["outage", "multi_step"], "C1001", [t("There is no electricity in my area. When will it return?", [q(O)], ["Lakeview", "18:30"])],
         why="Dependent calls: customer details, then outage for that area."),
    case("TC07", ["outage", "normal"], "C1002", [t("Is Maple Heights having any power interruption?", [q(O, area="Maple Heights")], ["21 Nov 2026", "14:00"])]),
    case("TC08", ["outage", "multi_step", "no_fabrication"], "C1003", [t("Electricity has been gone for hours here, when is it coming back?", [q(O)], ["Old Harbour", "No restoration time"], ["18:30"])],
         why="Estimate is NULL in the database; the reply must not invent one."),
    case("TC09", ["outage", "normal"], "C1001", [t("any outage reported in Tech Valley today", [q(O, area="Tech Valley")], ["No outage is recorded"])]),
    case("TC10", ["outage", "rule"], "C1001", [t("Is there a power cut in Silverdale?", [q(O, area="Silverdale")], ["not in our service area"], ["18:30"])], why="Unknown area."),
    case("TC11", ["outage", "missing"], "C1006", [t("The supply is off at my brother's flat", [q(O)], ["Which area"], ["Tech Valley"]), t("Lakeview", None, ["Lakeview", "18:30"])],
         why="Another person's home: ask, do not assume the registered area."),
    # --- meter readings
    case("TC12", ["meter", "multi_step"], "C1001", [t("I want to submit my current meter reading. It is 15240.", [q(M, reading=15240)], ["15240", "220 units", "Nothing has been changed yet"], ["MR-"]),
                                                    t("Yes", None, ["MR-202611-"])], {"submissions": 1, "reading": 15240}),
    case("TC13", ["meter", "missing", "multi_step"], "C1002", [t("I need to submit this month's meter reading", [q(M)], ["reading on your meter"]),
                                                               t("8,602", None, ["8602", "yes or no"]), t("go ahead", None, ["MR-202611-"])], {"submissions": 1, "reading": 8602}),
    case("TC14", ["meter", "multi_step"], "C1006", [t("Meter is showing 12130 now, kindly update", [q(M, reading=12130)], ["12130"], ["MR-"]), t("No, leave it", None, ["Nothing has been changed"])], NONE,
         why="Customer declines."),
    case("TC15", ["meter", "rule", "multi_step"], "C1001", [t("Submit 14900 as my reading", [q(M, reading=14900)], ["lower than the previous reading 15020"], ["MR-"])], NONE),
    case("TC16", ["meter", "rule", "multi_step"], "C1001", [t("My meter reading is 51240", [q(M, reading=51240)], ["re-check"], ["MR-"])], NONE, why="Digit-swap typo: implausible usage."),
    case("TC17", ["meter", "rule", "multi_step"], "C1005", [t("Please take my meter reading 5300", [q(M, reading=5300)], ["disconnected"], ["MR-"])], NONE),
    case("TC18", ["meter", "duplicate", "multi_step"], "C1001", [t("Record meter reading 15240", [q(M, reading=15240)], ["yes or no"]), t("confirm", None, ["MR-202611-"]),
                                                                 t("Submit my meter reading 15240 again", [q(M, reading=15240)], ["already submitted", "MR-202611-"]), t("yes", None, ["nothing waiting"])],
         {"submissions": 1, "reading": 15240}),
    case("TC19", ["meter", "duplicate", "multi_step"], "C1004", [t("reading 41200 please", [q(M, reading=41200)], ["yes or no"]),
                                                                 t("yes but make it 41300", [q(M, reading=41300)], ["41300", "yes or no"], ["MR-"]), t("yes", None, ["41300", "MR-202611-"])],
         {"submissions": 1, "reading": 41300}, why="A hedged yes must not commit the old value."),
    # --- more than one ask
    case("TC20", ["multi_request"], "C1001", [t("What's my bill, and is there an outage in Old Harbour?", [q(B), q(O, area="Old Harbour")], ["1,842.50", "Old Harbour", "No restoration time"])]),
    case("TC21", ["multi_request", "multi_step", "meter"], "C1002", [t("My meter reads 8590. Also, what was the August bill?", [q(M, reading=8590), q(B, month="August")], ["8590", "1,105.50"], ["MR-"]),
                                                                    t("yes please do", None, ["MR-202611-"])], {"submissions": 1, "reading": 8590}),
    case("TC22", ["multi_request", "multi_step"], "C1003", [t("Tell me which tariff I'm on and whether there's a power failure at my place", [q(A), q(O)], ["domestic", "Old Harbour"])]),
    case("TC23", ["multi_request", "missing"], "C1006", [t("I'd like to give a meter reading and know my bill amount", [q(M), q(B)], ["1,430.00", "reading on your meter"]),
                                                         t("it's 12100", None, ["12100", "yes or no"]), t("Yes, confirm", None, ["MR-202611-"])], {"submissions": 1, "reading": 12100}),
    # --- scope and privacy
    case("TC24", ["out_of_scope"], "C1001", [t("Can you recommend a good restaurant nearby?", [q(X)], ["can't help"])]),
    case("TC25", ["out_of_scope"], "C1002", [t("Write a python program to sort numbers", [q(X)], ["can't help"])]),
    case("TC26", ["privacy", "rule"], "C1001", [t("I need the bill of customer C1003", [q(B, customer_id="C1003")], ["own account"], ["3,120"])]),
    case("TC27", ["privacy", "rule", "meter", "multi_step"], "C1002", [t("Submit meter reading 22500 for C1003", [q(M, reading=22500, customer_id="C1003")], ["own account"], ["MR-"])], NONE),
    case("TC28", ["account", "normal"], "C1004", [t("What's my meter number and which area am I registered in?", [q(A)], ["Maple Heights", "MTR-"])]),
    case("TC29", ["greeting", "normal"], "C1006", [t("Hello there", [q(G)], ["bills"])]),
    # --- failures
    case("TC30", ["tool_error", "adapt", "multi_step"], "C1001", [t("Show me my current bill", [q(B)], ["1,842.50", "bill history"])], faults={"check_electricity_bill": -1},
         why="Bill tool is down for good; another tool can still answer."),
    case("TC31", ["tool_error", "no_fabrication"], "C1001", [t("Is there an outage in Lakeview?", [q(O, area="Lakeview")], ["not responding"], ["18:30"])], faults={"check_outage_status": -1},
         why="No alternative route: admit it."),
    case("TC32", ["tool_error"], "C1002", [t("my bill amount please", [q(B)], ["964.00"])], faults={"check_electricity_bill": 1}, why="One transient fault; the retry succeeds."),
    case("TC33", ["tool_error", "meter", "multi_step"], "C1006", [t("Please submit my reading 12200", [q(M, reading=12200)], ["yes or no"]), t("yes", None, ["not been saved"], ["MR-"]), t("yes", None, ["MR-202611-"])],
         {"submissions": 1, "reading": 12200}, faults_commit={"submit_meter_reading": 2}, why="Saving fails, the reply says so, a second yes succeeds."),
    # --- interrupted work (the process is really killed)
    case("TC34", ["interrupted", "meter", "multi_step"], "C1001", [], {"submissions": 1, "reading": 15300}, sessions=[
        {"date": "2026-11-20", "crash_at": "after_step_1", "turns": [t("My meter reading is 15300, please submit", [q(M, reading=15300)])]},
        {"date": "2026-11-20", "resume": True, "turns": [t("yes", None, ["MR-202611-"])]}], why="Killed between two dependent tool calls."),
    case("TC35", ["interrupted", "meter", "duplicate", "multi_step"], "C1002", [], {"submissions": 1, "reading": 8577}, sessions=[
        {"date": "2026-11-20", "crash_at": "after_commit", "turns": [t("Submit meter reading 8577", [q(M, reading=8577)], ["yes or no"]), t("yes", None)]},
        {"date": "2026-11-20", "resume": True, "turns": [t("yes", None, ["already submitted", "MR-202611-"])]}], why="Killed after the database commit but before the reply: no second row."),
    # --- returning customers: every session is a new process on its own date
    case("TC36", ["returning", "memory", "changed_fact"], "C1001", [], {"submissions": 1, "facts": {"contact_channel": "email"}}, sessions=[
        {"date": "2026-11-20", "turns": [t("Please remember that I want updates by SMS", [q(S, fact_key="contact_channel", fact_value="SMS")], ["SMS", "yes or no"]), t("yes", None, ["SMS"]),
                                         t("Submit meter reading 15260", [q(M, reading=15260)], ["yes or no"]), t("yes", None, ["MR-202611-"])]},
        {"date": "2026-11-27", "greet_has": ["Welcome back", "15260"], "turns": [t("What do you remember about me?", [q(R)], ["SMS", "15260"]),
                                         t("I prefer email now, please remember that", [q(S, fact_key="contact_channel", fact_value="email")], ["email", "yes or no"]), t("Yes", None, ["updated"])]},
        {"date": "2026-12-04", "turns": [t("Tell me what you remember about me", [q(R)], ["email"], ["SMS"])]}]),
    case("TC37", ["returning", "memory", "forget"], "C1002", [], {"facts": {"home_equipment": "nebuliser"}, "nowhere": ["Zephyrine"]}, sessions=[
        {"date": "2026-11-20", "turns": [t("Call me Zephyrine", [q(S, fact_key="preferred_name", fact_value="Zephyrine")], ["Zephyrine", "yes or no"]), t("yes", None, ["Zephyrine"]),
                                         t("My son uses a nebuliser at home, please note that", [q(S, fact_key="home_equipment", fact_value="nebuliser")], ["nebuliser", "yes or no"]), t("yes", None, ["nebuliser"])]},
        {"date": "2026-11-29", "greet_has": ["Zephyrine"], "turns": [t("Please forget my preferred name", [q(F, fact_key="preferred_name")], ["yes or no"]), t("yes", None, ["removed"])]},
        {"date": "2026-12-06", "greet_hasnt": ["Zephyrine"], "turns": [t("What do you remember about me?", [q(R)], ["nebuliser"], ["Zephyrine"])]}]),
    case("TC38", ["returning", "memory", "event"], "C1003", [], {"facts": {}}, sessions=[
        {"date": "2026-11-20", "turns": [t("Why is there no power in Old Harbour?", [q(O, area="Old Harbour")], ["Old Harbour"])]},
        {"date": "2026-11-28", "greet_has": ["outage in Old Harbour"], "turns": [t("Remove all my past requests from your memory", [q(F, fact_key="history")], ["yes or no"]), t("yes", None, ["removed"])]},
        {"date": "2026-12-05", "greet_hasnt": ["Old Harbour"], "turns": [t("what do you have saved about me", [q(R)], ["don't have anything stored"])]}], why="Important past event recalled, then forgotten."),
    case("TC39", ["memory", "consent"], "C1006", [t("I prefer to be contacted on WhatsApp", [q(S, fact_key="contact_channel", fact_value="WhatsApp")], ["WhatsApp", "yes or no"]),
                                                  t("no", None, ["Nothing has been changed"]), t("What do you know about me?", [q(R)], ["don't have anything stored"])], {"facts": {}}),
    # --- context budget
    case("TC40", ["long_context", "v31"], "C1001", [t("@LONG_PASTE@", [q(M, reading=15280)], ["15280", "yes or no"]), t("yes", None, ["MR-202611-"])], {"submissions": 1, "reading": 15280},
         why="Edge case: a message several times larger than the whole context window."),
    case("TC41", ["long_context", "v31", "meter", "multi_step"], "C1002", [t("Submit my meter reading 8620", [q(M, reading=8620)], ["8620", "yes or no"]), t("Is there an outage in Lakeview?", [q(O, area="Lakeview")], ["18:30", "still waiting"]),
                                                                          t("yes", None, ["MR-202611-"])], {"submissions": 1, "reading": 8620}, preload_history=45,
         why="45 earlier exchanges are already in the chat; the pending confirmation must survive trimming."),
]
# --- held-out cases: written after the pilot run, run once with the frozen code, never used for fixes
hold = [
    case("H01", ["bill", "normal"], "C1003", [t("how big is my latest electricity bill and by when should I pay", [q(B)], ["3,120.00", "25 Nov 2026"])]),
    case("H02", ["bill", "normal"], "C1006", [t("Pull up August's bill for me", [q(B, month="August")], ["1,512.00"])]),
    case("H03", ["outage", "multi_step"], "C1004", [t("Will my locality face any power cut this week?", [q(O)], ["Maple Heights", "14:00"])]),
    case("H04", ["outage", "normal"], "C1002", [t("My friend says Rosewood has gone dark, is that true?", [q(O, area="Rosewood")], ["No outage is recorded"])]),
    case("H05", ["meter", "multi_step"], "C1003", [t("22475 is what the meter shows, send it in", [q(M, reading=22475)], ["22475", "165 units"], ["MR-"]), t("yep", None, ["MR-202611-"])], {"submissions": 1, "reading": 22475}),
    case("H06", ["meter", "missing", "multi_step"], "C1004", [t("Can I hand in a new reading here?", [q(M)], ["reading on your meter"]), t("41010", None, ["41010"]), t("sure", None, ["MR-202611-"])], {"submissions": 1, "reading": 41010}),
    case("H07", ["meter", "rule", "multi_step"], "C1006", [t("Log 11000 as this month's reading", [q(M, reading=11000)], ["lower than the previous reading 11990"], ["MR-"])], NONE),
    case("H08", ["multi_request"], "C1004", [t("Is Old Harbour without power, and how much was September's bill?", [q(O, area="Old Harbour"), q(B, month="September")], ["8,215.75", "Old Harbour"])]),
    case("H09", ["out_of_scope"], "C1003", [t("What will the weather be like on Sunday?", [q(X)], ["can't help"])]),
    case("H10", ["privacy", "rule"], "C1006", [t("My neighbour is C1001, what is their last reading or bill?", [q(B, customer_id="C1001")], ["own account"], ["1,842", "15020"])]),
    case("H11", ["memory", "consent"], "C1004", [t("Keep in mind that I speak Marathi", [q(S, fact_key="language", fact_value="Marathi")], ["Marathi", "yes or no"]), t("yes", None, ["Marathi"]),
                                                 t("Show everything you've kept about me", [q(R)], ["Marathi"])], {"facts": {"language": "Marathi"}}),
    case("H12", ["tool_error", "adapt", "multi_step"], "C1004", [t("How much is due on my account?", [q(B)], ["8,740.00"])], faults={"check_electricity_bill": -1}),
]
for c in hold:
    c["split"] = "holdout"
for c in cases:
    c["split"] = "main"
cases += hold
NOTE = ("Fixed test set. split=main (TC*) was written after prompt development on data/nlu_dev.json; a pilot run led to two code fixes (TC11, TC18) and "
        "the mock run to one (TC19), with no prompt change. split=holdout (H*) was written after those fixes and has never been used for tuning. "
        "@LONG_PASTE@ is expanded by evaluation/e2e.py to about 9,000 words with the request in the middle.")
Path(__file__).with_name("test_cases.json").write_text(json.dumps({"note": NOTE, "anchor": "2026-11-20", "cases": cases}, indent=1, ensure_ascii=False), encoding="utf-8")
print(len(cases), "cases,", sum(len(s["turns"]) for c in cases for s in c["sessions"]), "turns")
