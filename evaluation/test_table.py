"""One row per end-to-end test case, built from a run log: what was sent, what was expected, what came back.

    python -m evaluation.test_table --log logs/final_run.jsonl --config final
    python -m evaluation.test_table --log logs/rerun_local_2026-12-10.jsonl --config final --cases data/regression_cases.json

Only completed stages are used (an aborted stage in the historical log is skipped, as in evaluation.analyze).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FEATURE = [("isolation", "Customer isolation"), ("privacy", "Privacy"), ("v31", "V31 context window"), ("restart", "Restart recovery"),
           ("crash", "Restart recovery"), ("interrupted", "Restart recovery"), ("long_context", "V31 context window"), ("out_of_scope", "Out of scope"), ("duplicate", "Duplicate prevention"), ("confirm", "Confirmation"), ("correction", "Confirmation"),
           ("tool_error", "Tool failure"), ("multi_request", "Several requests"), ("returning", "Returning customer"), ("memory", "Memory"),
           ("forget", "Memory"), ("missing", "Missing details"), ("rule", "Business rule"), ("oos", "Out of scope"), ("greeting", "Greeting"),
           ("meter", "Meter reading"), ("outage", "Outage enquiry"), ("account", "Account details"), ("bill", "Bill enquiry")]


def feature(cats: list[str]) -> str:
    return next((name for key, name in FEATURE if key in cats), cats[0] if cats else "")


def expected(case: dict) -> str:
    parts = []
    for s in case["sessions"]:
        for t in s["turns"]:
            if t.get("has"):
                parts.append("reply contains " + ", ".join(f'"{h}"' for h in t["has"]))
            if t.get("hasnt"):
                parts.append("not " + ", ".join(f'"{h}"' for h in t["hasnt"]))
    if case.get("end"):
        parts.append("database: " + "; ".join(f"{k} = {v}" for k, v in case["end"].items()))
    return "; ".join(dict.fromkeys(parts))


def rows(log: Path, config: str, cases_path: Path) -> list[dict]:
    from evaluation.analyze import completed_stages
    lines = [json.loads(x) for x in log.read_text(encoding="utf-8").split("\n") if x.strip()]
    ev, _ = completed_stages(lines)
    keep = {id(e) for e in ev}
    lineno = {id(e): i + 1 for i, e in enumerate(lines)}
    cases = {c["id"]: c for c in json.loads(cases_path.read_text(encoding="utf-8"))["cases"]}
    out = []
    for e in lines:
        if id(e) not in keep or e.get("event") != "case_result" or e.get("config") != config or e["case_id"] not in cases:
            continue
        c = cases[e["case_id"]]
        tr = [t for t in ev if t.get("event") == "turn_result" and t.get("config") == config and t.get("case_id") == c["id"]]
        calls = [t for t in ev if t.get("event") == "llm_call" and t.get("config") == config and t.get("case_id") == c["id"]]
        bad = next((t for t in tr if not (t["has_ok"] and t["hasnt_ok"])), None)
        out.append({"id": c["id"], "split": c.get("split", ""), "feature": feature(c["categories"]), "categories": c["categories"],
                    "input": c["sessions"][0]["turns"][0]["user"], "turns": sum(len(s["turns"]) for s in c["sessions"]), "sessions": len(c["sessions"]),
                    "expected": expected(c), "actual": (bad or (tr[-1] if tr else {})).get("reply", ""), "status": "PASS" if e["passed"] else "FAIL",
                    "llm_calls": sum(t["llm_calls"] for t in tr), "tokens_in": sum(t["input_tokens"] for t in tr), "tokens_out": sum(t["output_tokens"] for t in tr),
                    "max_prompt": max((x["input_tokens"] for x in calls), default=0), "evidence": f"{log.as_posix().split('/')[-2]}/{log.name} line {lineno[id(e)]}"})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", default="logs/final_run.jsonl")
    ap.add_argument("--config", default="final")
    ap.add_argument("--cases", default="data/test_cases.json")
    ap.add_argument("--out")
    a = ap.parse_args()
    r = rows(ROOT / a.log, a.config, ROOT / a.cases)
    passed = sum(x["status"] == "PASS" for x in r)
    print(f"{passed} of {len(r)} passed")
    if a.out:
        Path(a.out).write_text(json.dumps(r, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
