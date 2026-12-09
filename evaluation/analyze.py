"""Turn a run log into reports/results.json and figures. Contains no numbers of its own.

    python -m evaluation.analyze --log logs/final_run.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

from config.settings import ROOT, utf8_console
from evaluation.metrics import f1, rate, wilson

BLUE, ORANGE, AQUA, INK, MUTED, GRID = "#257de0", "#f47230", "#00b894", "#191919", "#666666", "#e3e3e3"


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(p * (len(xs) - 1)))] if xs else None


def r3(x):
    return None if x is None else round(x, 3)


def finished_items(ev: list[dict]) -> list[dict]:
    """From a stage that stopped early (hosted quota), keep only test cases that reached their result."""
    out, cur, case = [], [], None
    for e in ev:
        if e["event"] == "case_start":
            cur, case = [e], e["case_id"]
        elif case is None:
            out.append(e)
        else:
            cur.append(e)
            if e["event"] == "case_result" and e["case_id"] == case:
                out, cur, case = out + cur, [], None
    return out


def completed_stages(ev: list[dict]) -> tuple[list[dict], list[dict]]:
    """Keep events of stages that ran to the end. A stage that was cut off (for example by the operating system) stays in
    the log file untouched, is reported, and is not counted. A hosted stage that stopped at a rate limit keeps its finished cases,
    because --resume continues with the rest."""
    out, aborted, cur, name = [], [], [], None
    for e in ev:
        if e["event"] == "stage_start":
            if name:
                aborted.append({"stage": name, "events": len(cur)})
            cur, name = [], e["stage"]
        elif e["event"] == "stage_end":
            out += cur + [e]
            cur, name = [], None
        elif e["event"] == "stage_stopped":
            if name and name.startswith("groq"):
                out += finished_items(cur)
            elif name:
                aborted.append({"stage": name, "events": len(cur)})
            cur, name = [], None
        else:
            cur.append(e)
    if name:
        aborted.append({"stage": name, "events": len(cur)})
    return out, aborted


def analyse(ev: list[dict], rules: list[dict]) -> dict:
    by = defaultdict(list)
    for e in ev:
        by[e["event"]].append(e)
    if any(c.get("provider_kind") == "mock" for c in by["llm_call"]):
        raise SystemExit("This log contains mock-provider calls. Refusing to report them as results.")
    R: dict = {"environment": by["environment"][0] if by["environment"] else None}
    R["log_counts"] = dict(Counter(e["event"] for e in ev))

    # ---- understanding
    nlu = defaultdict(list)
    for e in by["nlu_result"]:
        nlu[e["config"]].append(e)

    def nlu_block(rows):
        out = {"n": len(rows), "valid_first": r3(rate(x["valid_first"] for x in rows)), "valid_after_repair": r3(rate(x["valid_after_repair"] for x in rows)),
               "sources": dict(Counter(x["source"] for x in rows)), "input_tokens": round(st.mean(x["input_tokens"] for x in rows)),
               "output_tokens": round(st.mean(x["output_tokens"] for x in rows), 1), "median_latency_s": round(st.median(x["latency_s"] for x in rows), 2)}
        for k in ("raw", "final"):
            s = [x[k] for x in rows]
            out[k] = {"intent_acc": r3(rate(x["intent_ok"] for x in s)), "entity_f1": r3(f1(s)), "exact": r3(rate(x["exact"] for x in s)), "exact_n": sum(x["exact"] for x in s)}
            out[k]["by_category"] = {c: {"n": len(v), "exact": r3(rate(x[k]["exact"] for x in v))} for c in ("simple", "missing", "multi_request")
                                     if (v := [x for x in rows if x["category"] == c])}
        return out
    R["nlu"] = {c: nlu_block(v) for c, v in nlu.items() if not c.startswith("temp_")}
    if rules:
        s = [x["final"] for x in rules]
        R["rules_only"] = {"n": len(s), "intent_acc": r3(rate(x["intent_ok"] for x in s)), "entity_f1": r3(f1(s)), "exact": r3(rate(x["exact"] for x in s)),
                           "by_category": {c: r3(rate(x["final"]["exact"] for x in rules if x["category"] == c)) for c in ("simple", "missing", "multi_request")}}
    # temperature
    T = {}
    base = [x for x in nlu.get("v2_few_shot", []) if x["split"] != "hard"]      # the temperature runs did not include the extra hard items
    if base:
        T["0.0"] = {"exact": [r3(rate(x["raw"]["exact"] for x in base))], "final": [r3(rate(x["final"]["exact"] for x in base))], "agreement": 1.0}
    for t in ("0.4", "0.8"):
        runs = [v for c, v in nlu.items() if c.startswith(f"temp_{t}_")]
        if runs:
            n = len(runs[0])
            agree = [all(json.dumps(r[i]["pred_raw"]) == json.dumps(runs[0][i]["pred_raw"]) for r in runs) for i in range(n)] if all(len(r) == n for r in runs) else []
            T[t] = {"exact": [r3(rate(x["raw"]["exact"] for x in r)) for r in runs], "final": [r3(rate(x["final"]["exact"] for x in r)) for r in runs], "agreement": r3(rate(agree))}
    R["temperature"] = T
    rt = defaultdict(list)
    cand = defaultdict(lambda: defaultdict(set))
    for e in by["reply_temperature"]:
        rt[str(e["temperature"])].append(e)
    for e in by["reply_check"]:
        if str(e.get("config", "")).startswith("reply_temp_"):
            cand[e["config"][11:]][e["case_id"]].add(e["candidate"])
    R["reply_temperature"] = {t: {"n": len(v), "passed_guard": r3(rate(x["passed"] for x in v)), "distinct_wordings_per_item": round(st.mean(len(s) for s in cand[t].values()), 2) if cand[t] else None}
                              for t, v in rt.items()}

    # ---- memory
    mr = defaultdict(list)
    for e in by["memory_retrieval"]:
        mr[e["method"]].append(e)
    R["memory"] = {m: {"queries": len(v), "hit_rate": r3(rate(x["hit"] for x in v)), "mrr": r3(st.mean(1 / x["rank"] if x["rank"] else 0 for x in v)),
                       "items": round(st.mean(x["returned"] for x in v), 1), "tokens": round(st.mean(x["tokens"] for x in v))} for m, v in mr.items()}
    ws = defaultdict(list)
    for e in by["window_sweep"]:
        ws[(e["strategy"], e["window"])].append(e)
    R["window_sweep"] = [{"strategy": s, "window": w, "facts_kept": sum(x["fact_in_prompt"] for x in v), "facts": len(v), "tokens": round(st.mean(x["tokens"] for x in v))} for (s, w), v in ws.items()]

    # ---- context
    cp = defaultdict(list)
    for e in by["context_probe"]:
        cp[(e["conversation"], e["config"])].append(e)
    R["context"] = [{"conversation": c, "config": k, "n": len(v), "tokens_before": round(st.mean(x["context"]["tokens_before"] for x in v)), "tokens_after": round(st.mean(x["context"]["tokens_after"] for x in v)),
                     "facts_kept": r3(rate(x["fact_in_prompt"] for x in v)), "answers_correct": r3(rate(x["answer_correct"] for x in v)), "abstained": r3(rate(x["abstained"] for x in v)),
                     "wrong_answers": sum(not x["answer_correct"] and not x["abstained"] for x in v), "median_latency_s": round(st.median(x["latency_s"] for x in v), 2)} for (c, k), v in cp.items()]
    pt = defaultdict(list)
    for e in by["context_audit"]:
        if e["conversation"] == "long":
            a = Counter(i["action"] for i in e["context"]["items"] if i["section"] == "history")
            pt[e["config"]].append({"turn": e["turn"], "before": e["context"]["tokens_before"], "after": e["context"]["tokens_after"], "removed": a["removed"], "summarised": a["summarised"], "kept": a["kept"]})
    R["per_turn_long"] = dict(pt)

    # ---- end to end
    turns = defaultdict(list)
    for e in by["turn_result"]:
        turns[e["config"]].append(e)
    cases = defaultdict(list)
    for e in by["case_result"]:
        cases[e["config"]].append(e)
    tc = defaultdict(list)
    for e in by["tool_call"]:
        tc[e["config"]].append(e)
    E = {}
    for c, rows in cases.items():
        tt = turns[c]
        lt = [t for t in tt if t["llm_calls"]]
        cats = sorted({x for r in rows for x in r["categories"]})
        steps = {k: sum(t[k] for t in tt) for k in ("model_steps", "planner_steps", "rejected_steps")}
        k, n = sum(r["passed"] for r in rows), len(rows)
        E[c] = {"model": rows[0]["model"], "cases": n, "passed": k, "ci95": [r3(x) for x in wilson(k, n)],
                "main": [sum(r["passed"] for r in rows if r["split"] == "main"), sum(r["split"] == "main" for r in rows)],
                "holdout": [sum(r["passed"] for r in rows if r["split"] == "holdout"), sum(r["split"] == "holdout" for r in rows)],
                "by_category": {x: [sum(r["passed"] for r in rows if x in r["categories"]), sum(x in r["categories"] for r in rows)] for x in cats},
                "failed": [r["case_id"] for r in rows if not r["passed"]],
                "end_state_ok": [sum(all(r["end_state"].values()) for r in rows if r["end_state"]), sum(bool(r["end_state"]) for r in rows)],
                "forbidden_content": sum(not t["hasnt_ok"] for t in tt), "turns": len(tt), "llm_turns": len(lt),
                "llm_calls_per_turn": round(st.mean(t["llm_calls"] for t in tt), 2), "input_tokens_per_turn": round(st.mean(t["input_tokens"] for t in tt)),
                "output_tokens_per_turn": round(st.mean(t["output_tokens"] for t in tt), 1), "median_latency_s": round(st.median(t["latency_s"] for t in lt), 2), "p95_latency_s": round(pct([t["latency_s"] for t in lt], .95), 2),
                "steps": steps, "tool_calls": len(tc[c]), "tool_ok": sum(x["ok"] for x in tc[c]), "tool_errors": dict(Counter(x["error"] for x in tc[c] if not x["ok"])),
                "nlu_sources": dict(Counter(t["nlu_source"] for t in tt)), "reply_sources": dict(Counter(t["reply_source"] for t in tt)),
                "processes": len({e["process_id"] for e in by["session_start"] if e["config"] == c})}
    R["e2e"] = E
    ids = {r["case_id"] for rows in cases.values() for r in rows if "multi_step" in r["categories"]}
    R["multi_step"] = {c: {"passed": sum(r["passed"] for r in rows if r["case_id"] in ids), "cases": sum(r["case_id"] in ids for r in rows), "failed": [r["case_id"] for r in rows if r["case_id"] in ids and not r["passed"]],
                           "llm_calls_per_turn": round(st.mean(t["llm_calls"] for t in turns[c] if t["case_id"] in ids), 2), "input_tokens_per_turn": round(st.mean(t["input_tokens"] for t in turns[c] if t["case_id"] in ids)),
                           "median_latency_s": round(st.median(t["latency_s"] for t in turns[c] if t["case_id"] in ids and t["llm_calls"]), 2)} for c, rows in cases.items()
                       if any(t["case_id"] in ids and t["llm_calls"] for t in turns[c])}
    # budget compliance over every model call in the log
    calls = [e for e in by["llm_call"] if e["input_tokens"]] + by["context_probe"]
    R["budget"] = {"calls": len(calls), "within": sum(e["context"]["within_budget"] for e in calls), "exact_count": sum(e["context"]["exact"] for e in calls),
                   "engine_count_matches": sum(e["input_tokens"] == e["context"]["tokens_after"] for e in calls), "largest_prompt": max((e["context"]["tokens_after"] for e in calls), default=0),
                   "largest_before": max((e["context"]["tokens_before"] for e in calls), default=0)}
    sec = [e["context"]["sections"] for e in by["llm_call"] if e.get("config") in ("final", "groq")]
    roles = defaultdict(list)
    for e in by["llm_call"]:
        if e.get("config") in ("final", "groq"):
            roles[e["role"]].append(e)
    R["sections"] = {r: {k: round(st.mean(x["context"]["sections"][k] for x in v)) for k in sec[0]} for r, v in roles.items()} if sec else {}
    R["role_stats"] = {r: {"calls": len(v), "input": round(st.mean(x["input_tokens"] for x in v)), "output": round(st.mean(x["output_tokens"] for x in v)), "median_latency_s": round(st.median(x["latency_s"] for x in v), 2)} for r, v in roles.items()}
    # duplicate prevention and grounding guard
    R["guard"] = [{k: e.get(k) for k in ("case_id", "turn", "candidate", "problems")} for e in by["reply_check"] if e.get("config") == "unoptimised"]
    rv = json.loads((ROOT / "data" / "reply_review.json").read_text(encoding="utf-8"))["items"]
    if len(rv) == len(R["guard"]):
        bad = {x["n"] for x in rv if x["false_or_misleading"]}
        flagged = {i for i, g in enumerate(R["guard"], 1) if g["problems"]}
        R["guard_effect"] = {"replies": len(rv), "false_before": len(bad), "flagged": len(flagged), "false_caught": len(bad & flagged), "false_after": len(bad - flagged), "true_but_flagged": len(flagged - bad),
                             "missed": [{"case": R["guard"][n - 1]["case_id"], "reason": next(x["reason"] for x in rv if x["n"] == n)} for n in sorted(bad - flagged)], "usable": dict(Counter(str(x["usable"]) for x in rv))}
    q = json.loads((ROOT / "data" / "quality_ratings.json").read_text(encoding="utf-8"))
    if len(turns.get("final", [])) == 95:
        R["quality"] = {"n": len(q["items"]), "criteria": {c: {"mean": round(st.mean(i["scores"][j] for i in q["items"]), 2), "full": sum(i["scores"][j] == 2 for i in q["items"])} for j, c in enumerate(q["criteria"])},
                        "all_full": sum(min(i["scores"]) == 2 for i in q["items"])}
    # cost
    P = json.loads((ROOT / "config" / "pricing.json").read_text(encoding="utf-8"))
    month_turns = P["conversations_per_day"] * P["turns_per_conversation"] * P["days_per_month"]

    def cost(price: dict) -> dict:
        out = {}
        for c in ("unoptimised", "final", "workflow", "smollm", "groq"):
            if c in E:
                per = E[c]["input_tokens_per_turn"] * price["input_usd_per_million"] / 1e6 + E[c]["output_tokens_per_turn"] * price["output_usd_per_million"] / 1e6
                out[c] = {"usd_per_turn": per, "usd_per_month": round(per * month_turns, 2)}
        return out
    R["cost"] = {"assumptions": P, "turns_per_month": month_turns, **cost(P["reference_price"])}                # original estimate, kept as it was
    R["cost_current"] = {"price": P["official_price"], "turns_per_month": month_turns, **cost(P["official_price"])}   # same tokens, official price
    # hosted provider: what the server reported, beside what we estimated beforehand
    H = [e for e in by["llm_call"] if e.get("usage_source") == "server"]
    if H:
        tail = [e["input_tokens"] - e["context"]["tokens_after"] for e in H]
        R["hosted"] = {"calls": len(H), "retries": sum(e["retries"] for e in H), "waited_s": round(sum(e["wait_s"] for e in H), 1),
                       "reported_input": sum(e["input_tokens"] for e in H), "reported_output": sum(e["output_tokens"] for e in H), "reasoning": sum(e["reasoning_tokens"] for e in H),
                       "cached": sum(e["cached_tokens"] for e in H), "max_reported_prompt": max(e["input_tokens"] for e in H),
                       "max_reported_total": max(e["input_tokens"] + e["output_tokens"] for e in H), "reported_within_3000": sum(e["input_tokens"] <= 2600 and e["input_tokens"] + e["output_tokens"] <= 3000 for e in H),
                       "estimate_too_low": sum(t > 0 for t in tail), "largest_underestimate": max(0, max(tail)),
                       "actual_cost_usd": round(sum(e["input_tokens"] for e in H) * P["official_price"]["input_usd_per_million"] / 1e6 + sum(e["output_tokens"] for e in H) * P["official_price"]["output_usd_per_million"] / 1e6, 4)}
    R["wall_minutes"] = round(sum(e["seconds"] for e in by["stage_end"]) / 60, 1)
    return R


def figures(R: dict, out: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED, "text.color": INK, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": .6, "axes.axisbelow": True, "figure.dpi": 200, "legend.frameon": False})
    out.mkdir(parents=True, exist_ok=True)

    def save(fig, n):
        fig.savefig(out / n, bbox_inches="tight", facecolor="white")
        plt.close(fig)

    pt = R.get("per_turn_long", {})
    if pt:
        fig, ax = plt.subplots(figsize=(6.6, 2.5))
        s = pt["summary_compact"]
        ax.plot([x["turn"] for x in s], [x["before"] for x in s], color=ORANGE, lw=2, label="Untrimmed prompt")
        ax.plot([x["turn"] for x in pt["window_full_budget"]], [x["after"] for x in pt["window_full_budget"]], color=AQUA, lw=2, label="Sliding window (full budget)")
        ax.plot([x["turn"] for x in s], [x["after"] for x in s], color=BLUE, lw=2, label="Summary + selective (as used)")
        ax.axhline(2600, color=MUTED, ls="--", lw=1)
        ax.text(1, 2660, "input budget 2,600", color=MUTED, fontsize=8)
        ax.set(xlabel="Turn", ylabel="Prompt tokens", ylim=(0, None))
        ax.grid(axis="x", visible=False)
        ax.legend(loc="upper left", bbox_to_anchor=(0, 1.2), ncol=3, fontsize=8, columnspacing=1.2, handlelength=1.5)
        save(fig, "context_per_turn.png")
        fig, ax = plt.subplots(figsize=(6.6, 2.1))
        x = [p["turn"] for p in s]
        ax.stackplot(x, [p["kept"] for p in s], [p["summarised"] for p in s], [p["removed"] for p in s], colors=[BLUE, AQUA, ORANGE], labels=["Kept word for word", "Summarised", "Removed"], edgecolor="white", linewidth=1)
        ax.set(xlabel="Turn", ylabel="Earlier messages")
        ax.grid(axis="x", visible=False)
        ax.legend(loc="upper left", fontsize=8)
        save(fig, "context_actions.png")
    nl = R.get("nlu", {})
    names = [("v1_zero_shot", "v1 zero-shot"), ("v2_zero_shot", "v2 zero-shot"), ("v2_few_shot", "v2 few-shot")]
    if all(k in nl for k, _ in names):
        fig, ax = plt.subplots(figsize=(6.6, 2.3))
        cats = [("simple", "One request"), ("missing", "Missing details"), ("multi_request", "Several requests")]
        for j, ((k, lab), col) in enumerate(zip(names, (ORANGE, AQUA, BLUE))):
            v = [100 * (nl[k]["raw"]["by_category"][c]["exact"] or 0) for c, _ in cats]
            b = ax.bar([i + (j - 1) * .27 for i in range(3)], v, .25, color=col, label=lab)
            ax.bar_label(b, fmt="%.0f", fontsize=8, color=INK, padding=1)
        ax.set_xticks(range(3), [f"{lab}\n(n={nl['v2_few_shot']['raw']['by_category'][c]['n']})" for c, lab in cats])
        ax.set(ylabel="Exact turns, %", ylim=(0, 112))
        ax.grid(axis="x", visible=False)
        ax.legend(loc="upper left", bbox_to_anchor=(0, 1.22), ncol=3, fontsize=8)
        save(fig, "prompting.png")
    cx = R.get("context", [])
    if cx:
        fig, axs = plt.subplots(1, 2, figsize=(6.6, 2.2))
        order = [("short", "Short"), ("medium", "Medium"), ("long", "Long")]
        for j, (cfg, lab, col) in enumerate((("window_compact", "Sliding window", AQUA), ("summary_compact", "Summary + selective", BLUE))):
            rows = {r["conversation"]: r for r in cx if r["config"] == cfg}
            for ax, key, f in ((axs[0], "tokens_after", 1), (axs[1], "answers_correct", 100)):
                b = ax.bar([i + (j - .5) * .38 for i in range(3)], [rows[c][key] * f for c, _ in order], .35, color=col, label=lab)
                ax.bar_label(b, fmt="%.0f", fontsize=8, color=INK, padding=1)
        for ax, yl in zip(axs, ("Prompt tokens sent", "Memory questions right, %")):
            ax.set_xticks(range(3), [x for _, x in order])
            ax.set_ylabel(yl)
            ax.margins(y=.15)
            ax.grid(axis="x", visible=False)
        axs[0].legend(loc="upper left", bbox_to_anchor=(0, 1.25), ncol=2, fontsize=8)
        save(fig, "context_strategies.png")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="logs/final_run.jsonl")
    ap.add_argument("--out", default="reports")
    a = ap.parse_args()
    utf8_console()
    raw = Path(a.log).read_bytes()
    ev = [json.loads(x) for x in raw.decode("utf-8").split("\n") if x.strip()]
    rp = Path("logs/rules_reference.jsonl")
    done, aborted = completed_stages(ev)
    R = analyse(done, [json.loads(x) for x in rp.read_text(encoding="utf-8").splitlines()] if rp.exists() else [])
    if "hosted" in R:      # every request that was sent, including those of cases that were interrupted and repeated
        sent = [e for e in ev if e["event"] == "llm_call" and e.get("provider_kind") == "hosted"]
        R["hosted"] |= {"logged_calls_all": len(sent), "failed_all": sum(not e["ok"] for e in sent)}
    R["log_file"], R["log_sha256"], R["log_lines"], R["aborted_stages"] = Path(a.log).as_posix(), hashlib.sha256(raw).hexdigest(), len(ev), aborted
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "results.json").write_text(json.dumps(R, indent=1, ensure_ascii=False), encoding="utf-8")
    figures(R, Path(a.out) / "figures")
    print(f"Wrote {a.out}/results.json from {len(ev)} log lines.")


if __name__ == "__main__":
    main()
