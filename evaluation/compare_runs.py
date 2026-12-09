"""Did a code change alter the agent? Compares every model output of a new local run with the historical run.
    python -m evaluation.compare_runs logs/regression_local_2026-12-09.jsonl
"""
import json
import sys
from pathlib import Path

from config.settings import ROOT, utf8_console
from evaluation.analyze import completed_stages


def load(p):
    return completed_stages([json.loads(x) for x in Path(p).read_text(encoding="utf-8").split("\n") if x.strip()])[0]


def calls(ev, config):
    out = {}
    for e in ev:
        if e["event"] == "llm_call" and e.get("config") == config:
            key = (e["case_id"], e["session_date"], e["turn"], e["step"])
            out.setdefault(key, []).append((e["output"], e["input_tokens"], e["output_tokens"]))
    return out


if __name__ == "__main__":
    utf8_console()
    old, new, res = load(ROOT / "logs" / "final_run.jsonl"), load(sys.argv[1]), {"log": Path(sys.argv[1]).as_posix()}
    for cfg in ("final", "smollm"):
        a, b = calls(old, cfg), calls(new, cfg)
        ca = {e["case_id"]: e["passed"] for e in old if e["event"] == "case_result" and e["config"] == cfg}
        cb = {e["case_id"]: e["passed"] for e in new if e["event"] == "case_result" and e["config"] == cfg}
        res[cfg] = {"calls": sum(map(len, b.values())), "calls_historical": sum(map(len, a.values())), "identical_outputs": sum(x == y for k in b for x, y in zip(a.get(k, []), b[k])),
                    "different": [list(map(str, k)) for k in b if a.get(k) != b[k]], "cases": len(cb), "passed": sum(cb.values()), "changed_results": [c for c in cb if cb[c] != ca.get(c)],
                    "within_budget": sum(e["context"]["within_budget"] for e in new if e["event"] == "llm_call" and e.get("config") == cfg),
                    "engine_count_matches": sum(e["input_tokens"] == e["context"]["tokens_after"] for e in new if e["event"] == "llm_call" and e.get("config") == cfg)}
    (ROOT / "reports" / "regression.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))
