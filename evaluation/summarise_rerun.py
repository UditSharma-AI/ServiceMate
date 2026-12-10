"""Summarise the post-fix run of 10 Dec 2026 into reports/rerun_2026-12-10.json (read by the report).

    python -m evaluation.summarise_rerun --pytest "106 passed, 1 skipped"

It never touches logs/final_run.jsonl except to read it and check its SHA-256.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from evaluation.analyze import completed_stages
from evaluation.test_table import rows

ROOT = Path(__file__).resolve().parent.parent
LOG = "logs/rerun_local_2026-12-10.jsonl"
FINAL_SHA = "c16cacddef566eede07c913484ed4ba31093146340a476460b951a02958b4563"
CID = re.compile(r"\bC1\d{3}\b")


def personal_hits(lines: list[dict], names: list[str]) -> dict[str, int]:
    """Count log entries that contain a customer ID or a customer's name, by event type."""
    out: dict[str, int] = {}
    for e in lines:
        t = json.dumps(e, ensure_ascii=False)
        if CID.search(t) or any(n in t for n in names):
            out[e.get("event", "?")] = out.get(e.get("event", "?"), 0) + 1
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pytest", required=True, help="the pytest summary line of the final code")
    a = ap.parse_args()
    sha = hashlib.sha256((ROOT / "logs" / "final_run.jsonl").read_bytes()).hexdigest()
    if sha != FINAL_SHA:
        raise SystemExit("logs/final_run.jsonl has changed. Stop.")
    raw = (ROOT / LOG).read_bytes()
    lines = [json.loads(x) for x in raw.decode("utf-8").split("\n") if x.strip()]
    ev, aborted = completed_stages(lines)
    reg = rows(ROOT / LOG, "final", ROOT / "data" / "regression_cases.json")
    e2e = rows(ROOT / LOG, "final", ROOT / "data" / "test_cases.json")
    from database.seed import EXTRA, PEOPLE  # fictional demo customers
    names = [c[1] for c in PEOPLE] + list(EXTRA)
    calls = [e for e in ev if e.get("event") == "llm_call"]
    hist = [json.loads(x) for x in (ROOT / "logs" / "final_run.jsonl").read_text(encoding="utf-8").split("\n") if x.strip()]
    priv_path = ROOT / "logs" / "privacy_recheck_2026-12-10.jsonl"
    priv = [json.loads(x) for x in priv_path.read_text(encoding="utf-8").split("\n") if x.strip()]
    same = lambda e: e.get("config") == "v2_few_shot" and e.get("event") in ("nlu_result", "llm_call")  # noqa: E731
    old = personal_hits([e for e in hist if same(e)], names)
    new = personal_hits([e for e in priv if same(e)], names)
    agent = personal_hits(lines, names)
    out = {
        "log": LOG, "log_sha256": hashlib.sha256(raw).hexdigest(), "privacy_log": "logs/privacy_recheck_2026-12-10.jsonl",
        "privacy_log_sha256": hashlib.sha256(priv_path.read_bytes()).hexdigest(), "final_run_sha256": sha, "aborted_stages": len(aborted),
        "regression": {"cases": len(reg), "passed": sum(r["status"] == "PASS" for r in reg), "failed": [r["id"] for r in reg if r["status"] != "PASS"]},
        "rerun": {"cases": len(e2e), "passed": sum(r["status"] == "PASS" for r in e2e), "failed": [r["id"] for r in e2e if r["status"] != "PASS"],
                  "main": [sum(r["status"] == "PASS" for r in e2e if r["split"] == "main"), sum(r["split"] == "main" for r in e2e)],
                  "holdout": [sum(r["status"] == "PASS" for r in e2e if r["split"] == "holdout"), sum(r["split"] == "holdout" for r in e2e)]},
        "calls": len(calls), "largest_prompt": max((c["input_tokens"] for c in calls), default=0),
        "within_budget": sum(c["input_tokens"] <= 2600 for c in calls),
        "pytest": a.pytest,
        "privacy_counts": {"historical_understanding_experiments": old, "new_understanding_experiments": new, "new_agent_and_e2e_entries": agent},
    }
    o, n, g = sum(old.values()), sum(new.values()), sum(agent.values())
    out["privacy"] = (f"the understanding experiment (v2 few-shot, {sum(e.get('event') == 'nlu_result' for e in priv)} sentences, logs/privacy_recheck_2026-12-10.jsonl) has {n} entries with a customer ID or name, against {o} in the same experiment of the historical log; "
                      f"all {len(lines)} entries of logs/rerun_local_2026-12-10.jsonl have {g}." + (" Clean." if n == 0 and g == 0 else " Details in reports/rerun_2026-12-10.json."))
    (ROOT / "reports" / "rerun_2026-12-10.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
