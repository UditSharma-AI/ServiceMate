"""Generation settings for the two kinds of turn: extraction (understand) and wording (reply)."""
from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

from agent.conversation import ConversationManager, TurnResult
from agent.logger import RunLogger
from agent.react import plan_next
from agent.understanding import enrich, rule_understand
from config.settings import GenSettings, Settings
from database.seed import AREAS, seed
from evaluation.nlu import run_nlu

REPLY_TEXTS = [("C1001", "Please tell me my bill"), ("C1002", "Is there an outage in Lakeview?"), ("C1003", "Is there an outage in Old Harbour?"), ("C1002", "my bill for August"),
               ("C1002", "Is there an outage in Tech Valley?"), ("C1001", "Submit meter reading 15240"), ("C1006", "what is my tariff"), ("C1001", "Submit meter reading 14000")]


def run_temperature(provider, items: list[dict], log: RunLogger) -> None:
    for temp, seeds in ((0.4, (1, 2, 3)), (0.8, (1, 2, 3))):     # temperature 0 is the main few-shot run
        for s in seeds:
            run_nlu(provider, items, version="v2", prompting="few_shot", gen=GenSettings(temperature=temp, top_p=0.95, max_tokens=200, seed=s), log=log, config=f"temp_{temp}_seed{s}")
            print("temperature", temp, s, flush=True)


def run_reply_temperature(provider, log: RunLogger, log_path: str, run_id: str) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db = Path(td) / "r.db"
        seed(db, date(2026, 11, 20))
        for temp, seeds in ((0.0, (1,)), (0.3, (1, 2, 3)), (0.9, (1, 2, 3))):
            for s in seeds:
                for i, (cid, text) in enumerate(REPLY_TEXTS):
                    st = Settings(db_path=str(db), reply_mode="llm", prompt_version="v2", prompting="few_shot")
                    st.gen = {**st.gen, "reply": GenSettings(temperature=temp, top_p=0.9 if temp else 1.0, max_tokens=200, seed=s)}
                    m = ConversationManager(provider, st, cid, date(2026, 11, 20), logger=RunLogger(log_path, run_id=run_id), case_id=f"reply{i}", config=f"reply_temp_{temp}")
                    m._turn = TurnResult("", None, m.state)
                    m.state.requests = [enrich(r) for r in rule_understand(text, AREAS)]
                    m._think = plan_next        # fixed plan: only the wording call is under test
                    m._orchestrate()
                    sent = m._reply(text, m.state.requests)
                    m.log.write("reply_temperature", temperature=temp, seed=s, item=i, problems=m._turn.guard_problems, passed=not m._turn.guard_problems, sent_source=m._turn.reply_source, sent=sent)
                    m.conn.close()
            print("reply temperature", temp, flush=True)
