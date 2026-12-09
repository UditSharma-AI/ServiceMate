"""Understanding experiments: prompt versions, zero/few-shot, models, temperature, recovery."""
from __future__ import annotations

import json
from dataclasses import replace

from agent.conversation import usage_fields
from agent.llm import LLMOutputError
from agent.logger import RunLogger
from agent.prompts import system_for
from agent.schemas import UNDERSTAND_SCHEMA, ConversationState, Intent
from agent.understanding import check_against_text, check_format, understand
from config.settings import GenSettings
from context.context_manager import ContextManager
from database.seed import AREAS
from evaluation.metrics import score_turn
from memory.privacy import Redactor

INSTRUCTION = "Return the JSON for the CUSTOMER MESSAGE only."


def mask(o):
    """Test sentences are fictional, but identifiers and personal facts are kept out of every log, this one included."""
    if isinstance(o, str):
        for pat, rep in Redactor.GENERIC:
            o = pat.sub(rep, o)
        return o
    if isinstance(o, dict):
        return {k: "[redacted]" if k == "fact_value" and v else mask(v) for k, v in o.items()}
    return [mask(x) for x in o] if isinstance(o, (list, tuple)) else o


def run_nlu(provider, items: list[dict], *, version: str, prompting: str, constrained: bool = True,
            gen: GenSettings = GenSettings(max_tokens=200), log: RunLogger | None = None, config: str = "", verbose=False) -> list[dict]:
    cm = ContextManager(provider.counter, provider.render)
    system = system_for("understand", version, prompting)
    rows = []
    for it in items:
        calls, raws = [], []

        def call(err):
            instr = INSTRUCTION if not err else f"Your last output was rejected: {err}\n{INSTRUCTION}"
            c = cm.build(system=system, instruction=instr, message=it["text"],
                         state=it.get("state") or "workflow: idle")
            # a deterministic retry would repeat the same mistake
            g = replace(gen, temperature=max(gen.temperature, 0.4)) if err else gen
            try:
                r = provider.complete("understand", c, g, UNDERSTAND_SCHEMA if constrained else None,
                                      meta={"text": it["text"], "areas": AREAS})
            except LLMOutputError as e:
                if getattr(e, "response", None):
                    calls.append((c, e.response, g))
                raws.append("")
                raise
            calls.append((c, r, g))
            raws.append(r.text)
            return r.text

        reqs, source, repairs, errors = understand(call, it["text"], AREAS)
        try:
            raw_reqs = check_format(raws[0])[0].requests
            strict = True
        except ValueError:
            raw_reqs, strict = [], False
        try:
            json.loads(raws[0])
            strict_json = strict
        except ValueError:
            strict_json = False
        dump = lambda rs: [r.model_dump(mode="json", exclude_none=True) for r in rs]  # noqa: E731
        row = {"config": config, "item_id": it.get("id"), "category": it.get("category"), "split": it.get("split"), "source": source, "repairs": repairs,
               "errors": errors, "valid_first": strict_json, "valid_after_repair": strict, "raw": score_turn(it["gold"], dump(raw_reqs)),
               "final": score_turn(it["gold"], dump(reqs)), "pred_raw": dump(raw_reqs), "pred": dump(reqs), "gold": it["gold"],
               "calls": len(calls), "input_tokens": sum(r.input_tokens for _, r, _ in calls),
               "output_tokens": sum(r.output_tokens for _, r, _ in calls), "latency_s": sum(r.latency_s for _, r, _ in calls)}
        rows.append(row)
        if log:
            for c, r, g in calls:
                log.write("llm_call", case_id=it.get("id"), config=config, role="understand", model=provider.model_id,
                          provider_kind=provider.kind, prompt_version=version, prompting=prompting, constrained=constrained,
                          gen=vars(g), input_tokens=r.input_tokens, output_tokens=r.output_tokens, latency_s=round(r.latency_s, 4),
                          finish_reason=r.finish_reason, output=mask(r.text), context=c.audit_dict(), ok=True, error=None, **usage_fields(r))
            log.write("nlu_result", **mask({**row, "case_id": row.pop("item_id"), "latency_s": round(row["latency_s"], 4)}))
            row["item_id"] = it.get("id")
        if verbose:
            print("OK " if row["raw"]["exact"] else "BAD", "OK " if row["final"]["exact"] else "BAD", it["text"][:60], "|", raws[0][:150].replace("\n", " "))
    return rows
