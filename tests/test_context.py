"""V31 tests. They use the conservative counter so they run without a model; tests/test_real_model.py
repeats the budget check with the real tokenizer."""
import random

import pytest

from context.context_manager import Caps, ContextBudgetExceeded, ContextManager, Msg
from context.tokens import ConservativeCounter
from memory.long_term import MemoryItem


def render(s, u):
    return f"<|im_start|>system\n{s}<|im_end|>\n<|im_start|>user\n{u}<|im_end|>\n<|im_start|>assistant\n"


def cm(strategy="summary_selective", **k):
    return ContextManager(ConservativeCounter(), render, strategy, **k)


def convo(n, seed=1):
    rng = random.Random(seed)
    words = "meter bill outage area month power usage please check account reading street wire light cost".split()
    out = [Msg(1, "user", "My meter shows 15240 today, please keep that in mind."), Msg(1, "assistant", "Noted.")]
    for t in range(2, n + 1):
        out.append(Msg(t, "user", " ".join(rng.choices(words, k=25)) + "."))
        out.append(Msg(t, "assistant", " ".join(rng.choices(words, k=35)) + "."))
    return out


@pytest.mark.parametrize("strategy", ["sliding_window", "summary_selective"])
@pytest.mark.parametrize("turns", [2, 15, 80])
def test_never_exceeds_limit(strategy, turns):
    r = cm(strategy, caps=Caps(history=2000, summary=600)).build(
        system="Rules. " * 60, tools="- t{} " * 40, state="waiting_for: confirmation", history=convo(turns), message="What reading did I give?")
    assert r.tokens_after + 400 <= 3000
    assert r.tokens_after == ConservativeCounter().count(r.prompt)
    assert r.tokens_before >= r.tokens_after


def test_pinned_survive_and_every_message_is_accounted_for():
    h = convo(80)
    r = cm().build(system="RULE-X", tools="TOOL-X", state="PENDING submit 15240", history=h, message="yes do it")
    for s in ("RULE-X", "TOOL-X", "PENDING submit 15240", "yes do it"):
        assert s in r.prompt
    ids = [a.id for a in r.audit if a.section == "history"]
    assert len(ids) == len(h) == len(set(ids))


def test_selective_keeps_old_fact_that_window_loses():
    h = convo(80)
    q = "Which meter reading number did I tell you at the start?"
    assert "15240" in cm().build(system="s", history=h, message=q).prompt
    assert "15240" not in cm("sliding_window").build(system="s", history=h, message=q).prompt


def test_huge_message_is_truncated_but_figures_survive():
    big = "blah words here. " * 900 + "My reading is 15240. " + "more filler text. " * 900 + "Please submit it."
    r = cm().build(system="RULE-X", message=big)
    assert r.tokens_after <= 2600 and "15240" in r.prompt and "Please submit it." in r.prompt and "RULE-X" in r.prompt
    assert any(a.action == "truncated" for a in r.audit)


def test_unbroken_text_is_handled():
    r = cm().build(system="s", message="word " * 20000)
    assert r.tokens_after <= 2600


def test_refuses_instead_of_overflowing():
    with pytest.raises(ContextBudgetExceeded):
        cm().build(system="rule " * 4000, message="hi")


def test_chitchat_and_repeats_removed_with_reasons():
    h = [Msg(1, "user", "thanks"), Msg(2, "user", "The pole is at gate 4."), Msg(3, "user", "The pole is at gate 4.")] + convo(6)
    r = cm().build(system="s", history=h, message="zzz")
    why = {a.reason for a in r.audit if a.action == "removed"}
    assert "small talk, no information" in why and "repeats earlier content" in why


def test_memory_and_observation_caps():
    mem = [MemoryItem("fact", i, "note", "fact " * 30, 1 - i / 100, "2026-11-01") for i in range(50)]
    r = cm().build(system="s", memories=mem, observations=["obs " * 600, "latest observation"], message="m")
    assert "latest observation" in r.prompt and r.tokens_after <= 2600
    assert any(a.section == "memory" and a.action == "removed" for a in r.audit)


def test_fuzz():
    rng = random.Random(7)
    for i in range(60):
        h = convo(rng.randint(1, 60), i)
        c = cm(rng.choice(["sliding_window", "summary_selective"]), caps=Caps(history=rng.randint(0, 4000), summary=rng.randint(0, 2000), message=rng.randint(50, 1200)))
        r = c.build(system="r " * rng.randint(1, 500), state="s " * rng.randint(0, 80), history=h, message="q é ₹ 漢字 " * rng.randint(1, 700))
        assert r.tokens_after + r.reserve <= r.limit
