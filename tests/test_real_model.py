"""Runs only when the GGUF file is present (python scripts/download_models.py)."""
import pytest

from config.settings import ROOT, GenSettings

if not (ROOT / "models" / "Qwen3-0.6B-Q4_K_M.gguf").exists():
    pytest.skip("model not downloaded", allow_module_level=True)

from agent.llm import get_provider  # noqa: E402
from context.context_manager import ContextManager  # noqa: E402
from evaluation.context_exp import SYSTEM, conversation  # noqa: E402
from evaluation.e2e import long_paste  # noqa: E402


def test_our_count_equals_what_the_engine_evaluates():
    p = get_provider("qwen")
    hist, facts = conversation("long")
    for strategy in ("sliding_window", "summary_selective"):
        c = ContextManager(p.counter, p.render, strategy).build(system=SYSTEM, history=hist, message=facts[0][1])
        assert c.exact and c.tokens_before > 2600 >= c.tokens_after
        r = p.complete("reply", c, GenSettings(max_tokens=4))
        assert r.input_tokens == c.tokens_after and r.input_tokens + 400 <= 3000
    c = ContextManager(p.counter, p.render).build(system=SYSTEM, message=long_paste())
    assert c.tokens_before > 9000 and c.tokens_after <= 2600 and "15280" in c.prompt
