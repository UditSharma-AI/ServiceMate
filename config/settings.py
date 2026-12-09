"""Central configuration. Values can be overridden with environment variables or a .env file."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8-sig").splitlines():      # -sig: Windows Notepad adds a byte-order mark
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


def utf8_console() -> None:
    """Windows consoles default to a legacy code page that cannot print the rupee sign. Called by command-line scripts."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


_load_dotenv()

# --- V31 special challenge: these numbers are fixed by the assignment ---
CONTEXT_LIMIT = 3000
RESPONSE_RESERVE = 400
INPUT_BUDGET = CONTEXT_LIMIT - RESPONSE_RESERVE  # 2600


@dataclass(frozen=True)
class GenSettings:
    temperature: float = 0.0
    top_p: float = 1.0
    max_tokens: int = RESPONSE_RESERVE
    seed: int = 139


@dataclass
class Settings:
    provider: str = os.getenv("SERVICEMATE_PROVIDER", "groq").strip().lower()       # key in agent.llm.PROVIDERS
    db_path: str = os.getenv("SERVICEMATE_DB", str(ROOT / "data" / "servicemate.db"))
    log_path: str = os.getenv("SERVICEMATE_LOG", str(ROOT / "logs" / "app.jsonl"))
    prompt_version: str = os.getenv("SERVICEMATE_PROMPT", "v2")
    prompting: str = os.getenv("SERVICEMATE_PROMPTING", "few_shot")  # zero_shot | few_shot
    constrained: bool = True          # grammar-constrained JSON where the provider supports it
    orchestrator: str = "react"       # react | workflow
    strategy: str = "summary_selective"  # sliding_window | summary_selective
    reply_mode: str = os.getenv("SERVICEMATE_REPLY", "template")     # template | llm
    early_finish: bool = True         # stop the loop in code once every request is settled
    grounding_guard: bool = True      # reject LLM replies containing unverified numbers
    max_steps: int = 6
    gen: dict = field(default_factory=lambda: {
        # Reasons and measurements: report section 2(d).
        "understand": GenSettings(temperature=0.0, max_tokens=200),
        "act": GenSettings(temperature=0.0, max_tokens=160),
        "reply": GenSettings(temperature=0.3, top_p=0.9, max_tokens=200),
    })
