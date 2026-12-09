"""Loads prompt files from prompts/<version>/. Prompts are text files so they can be reviewed and versioned."""
from __future__ import annotations

import functools

from config.settings import ROOT

BASE = ROOT / "prompts"


@functools.lru_cache
def load(version: str, name: str) -> str:
    return (BASE / version / f"{name}.txt").read_text(encoding="utf-8").strip()


def system_for(role: str, version: str, prompting: str = "few_shot") -> str:
    """role: understand | act | reply. Few-shot examples apply to 'understand' and 'act'."""
    parts = [load(version, "system"), load(version, role)]
    ex = BASE / version / f"{role}_examples.txt"
    if prompting == "few_shot" and ex.exists():
        parts.append(ex.read_text(encoding="utf-8").strip())
    return "\n\n".join(parts)
