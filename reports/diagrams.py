"""Architecture and workflow diagrams, labelled with real file and function names."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

INK, MUTED = "#191919", "#666666"
UI, CORE, MODEL, DATA, V31 = "#eef2f6", "#dceafb", "#fff0e6", "#e2f6f1", "#fdf3d8"


def box(ax, x, y, w, h, title, lines, fill, bold_edge=False):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.08", fc=fill, ec="#1b64be" if bold_edge else "#9aa5b1", lw=1.8 if bold_edge else 0.9))
    ax.text(x + w / 2, y + h - 0.2, title, ha="center", va="center", fontsize=8.3, weight="bold", color=INK)
    for i, s in enumerate(lines):
        ax.text(x + w / 2, y + h - 0.47 - i * 0.235, s, ha="center", va="center", fontsize=6.7, color=INK if not s.startswith("(") else MUTED)


def arrow(ax, a, b, label="", dx=0.0, dy=0.1, both=False, ls="-"):
    ax.annotate("", xy=b, xytext=a, arrowprops=dict(arrowstyle="<|-|>" if both else "-|>", color="#4b5563", lw=1.1, ls=ls, shrinkA=1, shrinkB=1))
    if label:
        ax.text((a[0] + b[0]) / 2 + dx, (a[1] + b[1]) / 2 + dy, label, fontsize=6.5, color=MUTED, ha="center", va="center", backgroundcolor="white", zorder=5,
                bbox=dict(fc="white", ec="none", pad=0.6))


def architecture(out: Path) -> None:
    fig, ax = plt.subplots(figsize=(9.0, 5.6))
    ax.set(xlim=(0, 10), ylim=(-0.15, 6.5))
    ax.axis("off")
    box(ax, 0.1, 5.55, 2.9, 0.85, "User interface", ["app.py (customer)", "scripts/chat.py (terminal)"], UI)
    box(ax, 7.0, 5.55, 2.9, 0.85, "Developer view", ["dashboard.py", "reads logs/*.jsonl"], UI)
    box(ax, 3.35, 4.2, 3.3, 1.2, "Conversation manager", ["agent/conversation.py", "handle()  resume()  _resolve_pending()", "parse_confirmation(): strict yes / no"], CORE)
    box(ax, 0.1, 3.0, 2.9, 1.35, "Understanding", ["agent/understanding.py", "check_format()  check_against_text()", "repair, reprompt, rule_understand()", "agent/schemas.py (Pydantic)"], CORE)
    box(ax, 3.35, 2.1, 3.3, 1.35, "ReAct loop", ["agent/react.py", "run_react()  guard()  settle()", "plan_next(): planner fallback", "run_workflow(): baseline"], CORE)
    box(ax, 7.0, 3.0, 2.9, 1.35, "Replies", ["agent/replies.py", "template_reply()  committed()", "check_reply(): grounding guard"], CORE)
    box(ax, 0.1, 1.05, 2.9, 1.35, "V31 context manager", ["context/context_manager.py", "build(): 2,600 in + 400 reply", "audit of every item cut", "context/tokens.py"], V31, True)
    box(ax, 0.1, -0.12, 2.9, 0.86, "Language model: agent/llm.py", ["Groq: GPT-OSS 20B, agent/usage.py", "experiments: Qwen3, SmolLM2"], MODEL)
    box(ax, 7.0, 1.4, 2.9, 1.1, "Tools", ["tools/registry.py: execute()  commit()", "tools/electricity.py", "typed input, ownership, preview first"], CORE)
    ax.add_patch(FancyBboxPatch((3.35, 0.02), 6.55, 1.05, boxstyle="round,pad=0,rounding_size=0.08", fc=DATA, ec="#9aa5b1", lw=0.9))
    ax.text(6.62, 0.94, "SQLite: database/schema.sql", ha="center", va="center", fontsize=8.3, weight="bold", color=INK)
    for x, t, s in ((4.5, "Service data", "customers, bills, outages,\nmeter_readings,\nmeter_submissions"), (6.65, "Conversation state", "sessions, turns,\npending_actions"),
                    (8.7, "Long-term memory", "memory/long_term.py: facts,\nevents, index")):
        ax.text(x, 0.64, t, ha="center", fontsize=6.9, weight="bold", color=INK)
        ax.text(x, 0.13, s, ha="center", fontsize=6.0, color=INK, linespacing=1.2)
    arrow(ax, (3.0, 5.9), (3.9, 5.42), both=True)
    arrow(ax, (3.35, 4.62), (2.6, 4.37), "1 understand", dx=-0.45, dy=0.14)
    arrow(ax, (5.0, 4.18), (5.0, 3.48), "2 plan, act, observe", dx=0)
    arrow(ax, (6.65, 4.62), (7.4, 4.37), "3 respond", dx=0.4, dy=0.13)
    arrow(ax, (1.55, 2.98), (1.55, 2.43), both=True)
    arrow(ax, (3.35, 2.5), (3.0, 2.0), both=True)
    arrow(ax, (1.55, 1.03), (1.55, 0.76), both=True)
    arrow(ax, (6.65, 2.5), (7.0, 2.1), both=True)
    arrow(ax, (8.45, 1.38), (8.45, 1.1), both=True)
    ax.annotate("", xy=(9.97, 2.0), xytext=(6.65, 5.1), arrowprops=dict(arrowstyle="-|>", color="#dc3c3d", lw=1.2, connectionstyle="angle,angleA=0,angleB=90,rad=4"))
    ax.text(8.35, 4.93, "commit(): only after an explicit yes", fontsize=6.8, color="#b02a2b", ha="center", bbox=dict(fc="white", ec="none", pad=0.4))
    fig.savefig(out / "architecture.png", dpi=220, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def meter_workflow(out: Path) -> None:
    fig, ax = plt.subplots(figsize=(9.6, 1.5))
    ax.set(xlim=(0, 10.3), ylim=(0.5, 2.2))
    ax.axis("off")
    st = [("Customer", ["“My reading", "is 15240”"], UI), ("Understand", ["meter_reading", "reading=15240"], CORE), ("Act 1", ["get_previous_", "meter_reading"], CORE), ("Act 2", ["submit_meter_", "reading (preview)"], CORE),
          ("Wait", ["pending_actions", "= AWAITING"], V31), ("Explicit yes", ["rules re-checked,", "one transaction"], CORE), ("Verified", ["row read back,", "reference shown"], DATA)]
    for i, (t, l, f) in enumerate(st):
        box(ax, 0.05 + i * 1.47, 1.1, 1.24, 0.98, t, l, f)
        if i:
            arrow(ax, (0.05 + i * 1.47 - 0.25, 1.59), (0.05 + i * 1.47, 1.59))
    ax.text(4.2, 0.78, "a rule fails: refuse and explain, nothing is written", fontsize=6.9, color=MUTED, ha="center")
    ax.text(7.9, 0.78, "“no”, or a changed number: withdraw", fontsize=6.9, color=MUTED, ha="center")
    fig.savefig(out / "meter_workflow.png", dpi=220, bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    o = Path("reports/figures")
    o.mkdir(parents=True, exist_ok=True)
    architecture(o)
    meter_workflow(o)
