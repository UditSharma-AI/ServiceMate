"""Run experiments and append everything to one log. Only available models are used; nothing is ever substituted.

    python -m evaluation.run_all --list                      stages, and which can run on this machine
    python -m evaluation.run_all                             all local stages (about 1.5 hours on 2 CPU cores)
    python -m evaluation.run_all --stages e2e_final          chosen stages
    python -m evaluation.run_all --suite groq --log logs/groq_run.jsonl            GPT-OSS 20B on 9 fixed cases, about 23 requests
    python -m evaluation.run_all --suite groq --log logs/groq_run.jsonl --resume   continue after a rate limit; finished cases are not repeated
    python -m evaluation.run_all --suite mock                checks the pipeline with rules; not a model result

Each run gets its own log (default logs/run_<time>.jsonl). logs/final_run.jsonl is the historical evidence and is refused.
"""
from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

from agent.llm import LLMError, get_provider, provider_problem
from agent.logger import RunLogger
from config.settings import ROOT, utf8_console
from evaluation.e2e import load_cases, run_e2e

HISTORICAL = ROOT / "logs" / "final_run.jsonl"


def nlu_items() -> list[dict]:
    """Every test turn that needs the model becomes one understanding item."""
    out = []
    hard = {"missing", "multi_request"}
    for c in load_cases():
        for si, s in enumerate(c["sessions"]):
            for ti, t in enumerate(s["turns"]):
                if t["gold"] and t["user"] != "@LONG_PASTE@":
                    cat = "multi_request" if len(t["gold"]) > 1 else "missing" if hard & set(c["categories"]) else "simple"
                    out.append({"id": f"{c['id']}.{si + 1}.{ti + 1}", "category": cat, "split": c["split"], "text": t["user"], "gold": t["gold"]})
    return out


def hard_items() -> list[dict]:
    return json.loads((Path(__file__).resolve().parent.parent / "data" / "nlu_hard.json").read_text(encoding="utf-8"))["items"]


def version(pkg: str) -> str | None:
    try:
        return md.version(pkg)
    except md.PackageNotFoundError:
        return None


def git(*args: str) -> str | None:
    try:
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8").stdout.strip()
    except OSError:     # git is not installed
        return None


def cpu_name() -> str:
    f = Path("/proc/cpuinfo")
    if f.exists():
        return next((x.split(":")[1].strip() for x in f.read_text(encoding="utf-8").splitlines() if x.startswith("model name")), platform.processor())
    return platform.processor()


def environment(log: RunLogger, providers) -> None:
    pk = {p: version(p) for p in ("llama-cpp-python", "openai", "tiktoken", "pydantic", "streamlit", "matplotlib", "pytest", "reportlab", "numpy")}
    dirty = git("status", "--porcelain", "--", "agent", "context", "memory", "tools", "prompts", "evaluation", "data")
    log.write("environment", git_commit=git("rev-parse", "HEAD") or None, code_modified_since_commit=None if dirty is None else bool(dirty), python=platform.python_version(),
              platform=platform.platform(), cpu=cpu_name(), cores=os.cpu_count(), packages=pk, models=[{**p.info, "sha256_verified": p.verify()} for p in providers])


def finished(path: Path, event: str, config: str) -> set[str]:
    """IDs already completed in this log, for --resume."""
    if not path.exists():
        return set()
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x.strip()]
    return {e["case_id"] for e in rows if e["event"] == event and e.get("config") == config}


NLU_CONFIGS = [  # name, provider, prompt version, prompting, grammar. Unchanged since the historical run.
    ("v1_zero_shot", "qwen", "v1", "zero_shot", True), ("v2_zero_shot", "qwen", "v2", "zero_shot", True), ("v2_few_shot", "qwen", "v2", "few_shot", True),
    ("v2_zero_unconstrained", "qwen", "v2", "zero_shot", False), ("v2_few_unconstrained", "qwen", "v2", "few_shot", False),
    ("smollm_few_shot", "smollm", "v2", "few_shot", True), ("smollm_few_unconstrained", "smollm", "v2", "few_shot", False)]


def main() -> None:
    utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", help="log file to append to (default: a new logs/run_<time>.jsonl)")
    ap.add_argument("--run-id")
    ap.add_argument("--suite", choices=["local", "groq", "mock"], default="local")
    ap.add_argument("--stages", nargs="*", help="run only these stages, from any suite")
    ap.add_argument("--resume", action="store_true", help="skip groq cases already finished in this log")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = Path(a.log or ROOT / "logs" / f"{'run' if a.suite == 'local' else a.suite + '_run'}_{stamp}.jsonl")
    if path.resolve() == HISTORICAL.resolve():
        sys.exit("logs/final_run.jsonl is the historical evidence behind the report and is never written to. Choose another --log.")
    if a.resume and not path.exists():
        sys.exit("--resume needs --log with the file of the interrupted run.")
    run_id = a.run_id or path.stem
    from evaluation.context_exp import run_context, run_window_sweep
    from evaluation.memory_exp import run_memory
    from evaluation.nlu import run_nlu
    from evaluation.settings_exp import run_reply_temperature, run_temperature
    cache: dict[str, object] = {}

    def P(name: str):
        if name not in cache:
            cache[name] = get_provider(name)
        return cache[name]

    problems = {n: provider_problem(n) for n in ("qwen", "smollm", "groq", "mock")}
    items = nlu_items()
    log = None if a.list else RunLogger(path, run_id=run_id)

    def nlu(items=items):
        for cfg, prov, ver, pr, cons in NLU_CONFIGS:
            if problems[prov]:
                print(f"SKIPPED nlu {cfg}: {prov} is not available here", flush=True)
                log.write("skipped", stage="nlu", config=cfg, provider=prov, reason=problems[prov])
                continue
            run_nlu(P(prov), items, version=ver, prompting=pr, constrained=cons, log=log, config=cfg)
            print("nlu", cfg, flush=True)

    def groq_e2e():
        sub = json.loads((ROOT / "data" / "groq_subset.json").read_text(encoding="utf-8"))
        done = finished(path, "case_result", "groq")
        if done and not a.resume:
            raise LLMError(f"{path.name} already holds finished Groq cases. Use --resume, or a new log file.")
        t = P("groq").tracker
        print(f"{len(sub['cases']) - len(done)} cases to run. Requests left in share '{t.name}': {t.remaining} of {t.limit}. Expected for the full subset: about {sub['expected_requests']}.", flush=True)
        run_e2e("groq", str(path), run_id, only=set(sub["cases"]), skip=done)
        print(f"Requests left in share '{t.name}': {t.remaining} of {t.limit}.")

    # stage: (providers it needs, what it does). nlu stages skip per model instead, so they need only one of the two.
    local = {
        "environment": ((), lambda: environment(log, [P(n) for n in ("qwen", "smollm") if not problems[n]])),
        "nlu": ("any_local", nlu), "nlu_hard": ("any_local", lambda: nlu(hard_items())),
        "temperature": (("qwen",), lambda: run_temperature(P("qwen"), items, log)),
        "reply_temperature": (("qwen",), lambda: run_reply_temperature(P("qwen"), log, str(path), run_id)),
        "memory": (("qwen",), lambda: run_memory(P("qwen").counter, log)),
        "window": (("qwen",), lambda: run_window_sweep(P("qwen"), log)),
        "context": (("qwen",), lambda: run_context(P("qwen"), log, repeats=2)),
        "e2e_final": (("qwen",), lambda: run_e2e("final", str(path), run_id)),
        "e2e_workflow": (("qwen",), lambda: run_e2e("workflow", str(path), run_id)),
        "e2e_unoptimised": (("qwen",), lambda: run_e2e("unoptimised", str(path), run_id)),
        "e2e_smollm": (("smollm",), lambda: run_e2e("smollm", str(path), run_id)),
        # development cases written after the final run for the fixes of 10 Dec 2026; not part of the 53 fixed cases
        "e2e_regression": (("qwen",), lambda: run_e2e("final", str(path), run_id, cases_path=ROOT / "data" / "regression_cases.json")),
    }
    groq = {"groq_environment": (("groq",), lambda: environment(log, [P("groq")])), "groq_e2e": (("groq",), groq_e2e)}
    mock = {"mock_e2e": (("mock",), lambda: run_e2e("mock", str(path), run_id))}
    stages = {**local, **groq, **mock}

    def blocked(name: str) -> str | None:
        need = stages[name][0]
        if need == "any_local":
            return None if not (problems["qwen"] and problems["smollm"]) else problems["qwen"]
        return next((problems[n] for n in need if problems[n]), None)

    if a.list:
        for title, group in (("local (default, historical definitions)", local), ("groq (GPT-OSS 20B, uses the team allowance)", groq), ("mock (pipeline check, not a model)", mock)):
            print(f"\n{title}")
            for n in group:
                why = blocked(n)
                print(f"  {n:18} {'ready' if not why else 'not available: ' + why.split('. ')[0]}")
        return
    chosen = a.stages or list({"local": local, "groq": groq, "mock": mock}[a.suite])
    if unknown := [x for x in chosen if x not in stages]:
        sys.exit(f"Unknown stage: {', '.join(unknown)}. Use --list.")
    if any(x.startswith("groq") for x in chosen):
        os.environ.setdefault("SERVICEMATE_GROQ_MAX_WAIT", "90")      # an unattended run may wait for the per-minute limit
    if any(x.startswith("mock") for x in chosen):
        print("NOTE: mock stages use keyword rules, not a language model. Never report them as model results.", flush=True)
    print(f"Logging to {path}", flush=True)
    done, skipped = [], []
    for name in chosen:
        if why := blocked(name):
            print(f"SKIPPED {name}: {why}", flush=True)
            log.write("skipped", stage=name, reason=why)
            skipped.append(name)
            continue
        t0 = time.time()
        log.write("stage_start", stage=name)
        try:
            stages[name][1]()
        except LLMError as e:
            log.write("stage_stopped", stage=name, seconds=round(time.time() - t0, 1), reason=str(e))
            sys.exit(f"STOPPED {name}: {e}\nFinished items are kept. Continue later with the same command plus --log {path} --resume" if name.startswith("groq") else f"STOPPED {name}: {e}")
        log.write("stage_end", stage=name, seconds=round(time.time() - t0, 1))
        done.append(name)
        print(f"=== {name} {time.time() - t0:.0f}s", flush=True)
    print(f"Finished: {', '.join(done) or 'nothing'}." + (f" Skipped: {', '.join(skipped)}." if skipped else ""))


if __name__ == "__main__":
    main()
