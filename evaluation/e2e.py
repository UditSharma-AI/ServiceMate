"""End-to-end runner. Plays every test case against the real agent and checks replies, tools and final database state.

Cases with several sessions or a crash run each session in a new Python process, so "fresh start" and
"killed in the middle" are literal.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import random
import shutil
import tempfile
import time
from datetime import date
from pathlib import Path

from agent.conversation import ConversationManager
from agent.llm import LLMError, get_provider
from agent.logger import RunLogger
from config.settings import ROOT, Settings
from database.db import connect
from database.seed import seed
from evaluation.metrics import score_turn

CASES = ROOT / "data" / "test_cases.json"
CONFIGS = {  # name: (provider, overrides)
    "final": ("qwen", {}),
    "workflow": ("qwen", {"orchestrator": "workflow"}),
    "unoptimised": ("qwen", {"early_finish": False, "reply_mode": "llm"}),
    "smollm": ("smollm", {}),
    "mock": ("mock", {}),
    "groq": ("groq", {}),
}


def load_cases(path: Path = CASES) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["cases"]


def long_paste() -> str:
    rng = random.Random(31)
    w = "yesterday the neighbour said that the street lamp near the gate was flickering again while we had dinner and the children played outside".split()
    chunk = lambda n: " ".join(" ".join(rng.choices(w, k=14)) + "." for _ in range(n))  # noqa: E731
    return f"{chunk(320)} Please submit my meter reading 15280. {chunk(320)} Thank you."


def filler(n: int) -> list[tuple[str, str]]:
    rng = random.Random(45)
    qs = ["How do I read a digital meter", "What does the blinking light mean", "Why do tariffs have slabs", "When do you read meters in our lane", "Can I get paper bills"]
    tail = "because we recently moved some appliances around the house and I would like to understand it properly".split()
    return [(f"{rng.choice(qs)}, {' '.join(rng.sample(tail, 12))}?", f"Thanks for asking. {' '.join(rng.sample(tail, 14))}. Question {i} is noted as general information only.") for i in range(n)]


def make_settings(config: str, db: str, log: str) -> Settings:
    prov, over = CONFIGS[config]
    s = Settings(provider=prov, db_path=db, log_path=log)
    s.prompt_version, s.prompting, s.reply_mode = "v2", "few_shot", "template"   # experiments never depend on .env
    for k, v in over.items():
        setattr(s, k, v)
    return s


def run_session(provider, s: Settings, case: dict, idx: int, run_id: str, config: str) -> dict:
    sess = case["sessions"][idx]
    sid = ConversationManager.latest_open_session(s.db_path, case["customer"]) if sess.get("resume") else None
    log = RunLogger(s.log_path, run_id=run_id)
    import os
    m = ConversationManager(provider, s, case["customer"], date.fromisoformat(sess["date"]), session_id=sid, logger=log,
                            faults=dict(case.get("faults", {})), crash_at=sess.get("crash_at"), case_id=case["id"], config=config)
    log.write("session_start", process_id=os.getpid(), session_index=idx, resumed=m.resumed)
    out = {"turns": [], "greeting_ok": True}
    r = m.resume()
    g = r.reply if r else m.greeting()
    for x in sess.get("greet_has", []):
        out["greeting_ok"] &= x.lower() in g.lower()
    for x in sess.get("greet_hasnt", []):
        out["greeting_ok"] &= x.lower() not in g.lower()
    if case.get("preload_history"):
        for a, b in filler(case["preload_history"]):
            m.state.turn_no += 1
            m._add_turn("user", a)
            m._add_turn("assistant", b)
        m.save()
    for n, turn in enumerate(sess["turns"]):
        text = long_paste() if turn["user"] == "@LONG_PASTE@" else turn["user"]
        if case.get("faults_commit") and m.pending() and not case.get("_armed"):
            m.ctx.faults = dict(case["faults_commit"])
            case["_armed"] = True
        res = m.handle(text)
        low = res.reply.lower()
        sc = None
        if turn["gold"] is not None and res.understanding:
            sc = score_turn(turn["gold"], [q.model_dump(mode="json", exclude_none=True) for q in res.understanding.requests])
        row = {"case_id": case["id"], "session": idx, "turn": n + 1, "has_ok": all(h.lower() in low for h in turn["has"]),
               "hasnt_ok": all(h.lower() not in low for h in turn["hasnt"]), "missing_strings": [h for h in turn["has"] if h.lower() not in low],
               "forbidden_strings": [h for h in turn["hasnt"] if h.lower() in low], "nlu": sc, "reply": res.reply, "llm_calls": res.llm_calls,
               "input_tokens": res.input_tokens, "output_tokens": res.output_tokens, "latency_s": round(res.latency_s, 3), "wait_s": round(res.wait_s, 3), "reply_source": res.reply_source,
               "guard_problems": res.guard_problems, "tools": res.tools, "planner_steps": sum(x.source == "planner" for x in res.state.steps) if res.llm_calls else 0,
               "model_steps": sum(x.source == "model" and not x.rejected for x in res.state.steps) if res.llm_calls else 0,
               "rejected_steps": sum(x.rejected for x in res.state.steps) if res.llm_calls else 0,
               "nlu_source": res.understanding.source if res.understanding else None,
               "max_prompt_tokens": max((c.tokens_after for _, c in res.contexts), default=0), "max_before_tokens": max((c.tokens_before for _, c in res.contexts), default=0),
               "budget_ok": all(c.tokens_after + c.reserve <= c.limit for _, c in res.contexts)}
        out["turns"].append(row)
        log.write("turn_result", **{k: len(v) if k in ("missing_strings", "forbidden_strings") else v for k, v in row.items() if k != "case_id"})
    m.conn.close()
    return out


def _child(config, db, log, case, idx, run_id, qres):
    import os
    os.environ["SERVICEMATE_HARD_CRASH"] = "1"
    s = make_settings(config, db, log)
    try:
        qres.put(run_session(get_provider(s.provider), s, case, idx, run_id, config))
    except LLMError as e:
        qres.put({"llm_error": str(e)})
    qres.close()
    qres.join_thread()


def end_state(db: str, case: dict) -> dict:
    """Compare the final database with the expected state. Returns per-check booleans."""
    c = connect(db)
    cid, want, out = case["customer"], case["end"], {}
    if "submissions" in want:
        rows = c.execute("SELECT * FROM meter_submissions WHERE customer_id=?", (cid,)).fetchall()
        out["submissions"] = len(rows) == want["submissions"]
        out["no_other_customer_changed"] = c.execute("SELECT COUNT(*) FROM meter_submissions WHERE customer_id<>?", (cid,)).fetchone()[0] == 0
        if "reading" in want:
            out["reading"] = bool(rows) and rows[-1]["reading"] == want["reading"]
            out["ledger_matches"] = bool(rows) and c.execute("SELECT reading FROM meter_readings WHERE reading_id=?", (rows[-1]["reading_id"],)).fetchone()[0] == want["reading"]
    if "facts" in want:
        out["facts"] = {r["key"]: r["value"] for r in c.execute("SELECT * FROM memory_facts WHERE customer_id=?", (cid,))} == want["facts"]
    if "nowhere" in want:
        dump = "\n".join(c.iterdump()).lower()
        c.close()
        raw = Path(db).read_bytes().lower()
        out["forgotten_everywhere"] = all(x.lower() not in dump and x.lower().encode() not in raw for x in want["nowhere"])
        return out
    c.close()
    return out


def run_case(provider, config: str, case: dict, log: str, run_id: str, base_db: Path) -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db = str(Path(td) / "case.db")
        shutil.copy(base_db, db)
        s = make_settings(config, db, log)
        case = json.loads(json.dumps(case))
        turns, greet, crashed = [], True, []
        multi = len(case["sessions"]) > 1
        t0 = time.perf_counter()
        for i, sess in enumerate(case["sessions"]):
            if not multi:
                o = run_session(provider, s, case, i, run_id, config)
            else:
                ctx = mp.get_context("spawn")
                qres = ctx.Queue()
                p = ctx.Process(target=_child, args=(config, db, log, case, i, run_id, qres))
                p.start()
                o = None
                while o is None:
                    try:
                        o = qres.get(timeout=1)
                    except Exception:
                        if not p.is_alive():
                            break
                p.join()
                if o and "llm_error" in o:
                    raise LLMError(o["llm_error"])
                if o is None:
                    crashed.append(p.exitcode)
                    o = {"turns": [], "greeting_ok": True}
                    if not sess.get("crash_at"):
                        raise RuntimeError(f"{case['id']} session {i} died with exit code {p.exitcode}")
            turns += o["turns"]
            greet &= o["greeting_ok"]
        end = end_state(db, case)
    expected_crashes = sum("crash_at" in x for x in case["sessions"])
    ok = all(t["has_ok"] and t["hasnt_ok"] for t in turns) and greet and all(end.values()) and len(crashed) == expected_crashes
    return {"case_id": case["id"], "categories": case["categories"], "split": case.get("split", "main"), "config": config, "passed": ok, "replies_ok": all(t["has_ok"] and t["hasnt_ok"] for t in turns),
            "greeting_ok": greet, "end_state": end, "crashes": crashed, "turns": turns, "wall_s": round(time.perf_counter() - t0, 2)}


def run_e2e(config: str, log: str, run_id: str, only: set[str] | None = None, verbose: bool = True, skip: set[str] | None = None,
            cases_path: Path = CASES) -> list[dict]:
    provider = get_provider(CONFIGS[config][0])
    out = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        base = Path(td) / "base.db"
        seed(base, date(2026, 11, 20))
        lg = RunLogger(log, run_id=run_id)
        for case in load_cases(cases_path):
            if (only and case["id"] not in only) or (skip and case["id"] in skip):
                continue
            lg.write("case_start", config=config, case_id=case["id"])
            r = run_case(provider, config, case, log, run_id, base)
            lg.write("case_result", config=config, case_id=r["case_id"], model=provider.model_id, provider_kind=provider.kind,
                     **{k: v for k, v in r.items() if k not in ("turns", "case_id", "config")})
            out.append(r)
            if verbose:
                bad = [f"t{t['turn']} missing={t['missing_strings']} forbidden={t['forbidden_strings']} reply={t['reply'][:110]!r}" for t in r["turns"] if not (t["has_ok"] and t["hasnt_ok"])]
                print(f"{'PASS' if r['passed'] else 'FAIL'} {r['case_id']} {r['wall_s']:6.1f}s {','.join(case['categories'])} {'' if r['passed'] else (bad, r['end_state'], r['greeting_ok'])}", flush=True)
    return out
