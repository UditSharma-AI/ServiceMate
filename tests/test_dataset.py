import json
from pathlib import Path

D = json.loads((Path(__file__).parent.parent / "data" / "test_cases.json").read_text(encoding="utf-8"))["cases"]


def test_coverage_required_by_assignment():
    cats = {c for x in D for c in x["categories"]}
    assert len(D) >= 30 and len({x["id"] for x in D}) == len(D)
    assert {"missing", "multi_request", "out_of_scope", "multi_step", "rule", "duplicate", "tool_error", "interrupted", "returning", "changed_fact", "forget", "event", "long_context"} <= cats
    for x in D:
        if "returning" in x["categories"]:
            assert len({s["date"] for s in x["sessions"]}) >= 3
        if "multi_step" in x["categories"] and "meter" in x["categories"]:
            assert "submissions" in x["end"], x["id"]


def test_dev_and_test_sets_do_not_overlap():
    dev = {i["text"].lower() for i in json.loads((Path(__file__).parent.parent / "data" / "nlu_dev.json").read_text(encoding="utf-8"))["items"]}
    assert not dev & {t["user"].lower() for c in D for s in c["sessions"] for t in s["turns"]}
