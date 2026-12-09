"""Keyword parser alone on the same understanding items. A reference point: what would we get without any language model?
    python -m evaluation.rules_reference"""
from agent.logger import RunLogger
from agent.understanding import check_against_text, rule_understand
from database.seed import AREAS
from evaluation.metrics import score_turn
from evaluation.run_all import hard_items, nlu_items

if __name__ == "__main__":
    log = RunLogger("logs/rules_reference.jsonl", run_id="rules")
    for it in nlu_items() + hard_items():
        reqs, _ = check_against_text(rule_understand(it["text"], AREAS), it["text"], AREAS)
        sc = score_turn(it["gold"], [r.model_dump(mode="json", exclude_none=True) for r in reqs])
        log.write("nlu_result", config="rules_only", case_id=it["id"], category=it["category"], split=it["split"], final=sc)
