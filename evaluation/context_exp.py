"""V31 experiments: what survives trimming, and can the model still answer from it?"""
from __future__ import annotations

import random

from agent.logger import RunLogger
from config.settings import GenSettings
from context.context_manager import Caps, ContextManager, Msg

SYSTEM = ("You are ServiceMate, an electricity customer service assistant. Answer the customer's question using only the chat shown. "
          "Give the exact number, date or name in one short sentence. If the chat does not contain it, say: I don't have that.")

# (customer sentence, probe question, expected answer)
PLANTED = [
    ("My meter display showed 15240 this morning.", "What number did I say my meter display showed?", "15240"),
    ("The electric pole outside our gate has number 417 painted on it.", "What number is painted on the electric pole?", "417"),
    ("The technician promised to come on 24 November.", "When is your engineer due at my house?", "24 november"),
    ("My earlier complaint number was 88123.", "What was my earlier complaint number?", "88123"),
    ("Please note my mother lives in Rosewood.", "Which locality is my mum in?", "rosewood"),
]
TOPICS = ["how the slab tariff works", "why voltage drops in the evening", "whether solar panels reduce the monthly charge", "how to read a digital display",
          "what the blinking light means", "when staff visit our lane", "how to switch to paperless statements", "what a security deposit is for",
          "how load sanction is decided", "why an old fan uses more energy"]
SIZES = {"short": (3, 2), "medium": (24, 4), "long": (110, 5)}   # exchanges, planted facts


def conversation(name: str) -> tuple[list[Msg], list[tuple[str, str, str]]]:
    n, k = SIZES[name]
    rng = random.Random(f"v31-{name}")
    out, facts = [], PLANTED[:k]
    extra = "I have been wondering about this since we changed a few appliances and the family keeps asking me at dinner".split()
    ans = "in general it depends on the sanctioned load the season and the number of appliances that run together during peak evening hours".split()
    for t in range(1, n + 1):
        u = f"Can you explain {rng.choice(TOPICS)}? " + " ".join(rng.sample(extra, 9)) + "."
        if t <= k:
            u = facts[t - 1][0] + " " + u
        out += [Msg(t, "user", u), Msg(t, "assistant", f"About that, {' '.join(rng.sample(ans, 14))}. This is general information for exchange {t}.")]
        if t % 6 == 0:
            out[-2].text = "Okay, thank you"
    return out, facts


BIG = Caps(history=1500, summary=600, selective_messages=6)
CONFIGS = {"window_compact": ("sliding_window", Caps()), "summary_compact": ("summary_selective", Caps()),
           "window_full_budget": ("sliding_window", BIG), "summary_full_budget": ("summary_selective", BIG)}


def run_context(provider, log: RunLogger, repeats: int = 1) -> None:
    for conv in SIZES:
        hist, facts = conversation(conv)
        # per-turn audit: what would be sent, and what is cut, at every turn of the conversation
        for cfg, (strategy, caps) in CONFIGS.items():
            cm = ContextManager(provider.counter, provider.render, strategy, caps=caps)
            for t in range(1, hist[-1].turn + 1):
                past = [m for m in hist if m.turn < t]
                msg = next(m.text for m in hist if m.turn == t and m.role == "user")
                r = cm.build(system=SYSTEM, history=past, message=msg)
                log.write("context_audit", experiment="per_turn", conversation=conv, config=cfg, turn=t, context=r.audit_dict())
        for rep in range(repeats):
            for cfg, (strategy, caps) in CONFIGS.items():
                cm = ContextManager(provider.counter, provider.render, strategy, caps=caps)
                for i, (sentence, question, answer) in enumerate(facts):
                    r = cm.build(system=SYSTEM, history=hist, message=question)
                    provider.reset_cache()      # cold start, so latency reflects prompt size
                    g = GenSettings(temperature=0.0, max_tokens=60)
                    o = provider.complete("reply", r, g, None, {"fallback": ""})
                    kept = answer in r.prompt.lower().split("customer message")[0]
                    log.write("context_probe", conversation=conv, config=cfg, strategy=strategy, repeat=rep, probe=i, model=provider.model_id, provider_kind=provider.kind,
                              gen=vars(g), fact_in_prompt=kept, answer_correct=answer in o.text.lower().replace(",", ""), abstained="don't have" in o.text.lower(),
                              output=o.text, expected=answer, input_tokens=o.input_tokens, output_tokens=o.output_tokens, latency_s=round(o.latency_s, 4),
                              ok=True, context=r.audit_dict())
            print("context", conv, "done", flush=True)


def run_window_sweep(provider, log: RunLogger) -> None:
    """Short-term memory settings on the first-session (medium) conversation. Retention only, no model call."""
    hist, facts = conversation("medium")
    for strategy, sizes in (("sliding_window", (2, 4, 8, 16, 28)), ("summary_selective", (0, 2, 4, 8))):
        for w in sizes:
            caps = Caps(history=1500, summary=600, recent_messages=w) if strategy == "summary_selective" else Caps(history=2100, summary=0)
            cm = ContextManager(provider.counter, provider.render, strategy, caps=caps)
            h = hist[-w:] if strategy == "sliding_window" else hist
            for i, (_, question, answer) in enumerate(facts):
                r = cm.build(system=SYSTEM, history=h, message=question)
                log.write("window_sweep", strategy=strategy, window=w, probe=i, fact_in_prompt=answer in r.prompt.lower().split("customer message")[0], tokens=r.tokens_after)
