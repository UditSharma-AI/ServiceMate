"""Terminal client. Each run is a fresh program start, so it doubles as the restart and memory demonstration.

  python scripts/chat.py --customer C1001 --pin 1001 --date 2026-11-20 "What is my bill?" "yes"
  python scripts/chat.py --customer C1001 --pin 1001            (interactive)
  --resume continues the customer's last open session;  --crash-at POINT kills the process there (demo)
"""
import argparse
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.conversation import ConversationManager  # noqa: E402
from agent.llm import LLMError, get_provider  # noqa: E402
from config.settings import Settings, utf8_console  # noqa: E402
from database.db import authenticate, connect  # noqa: E402
from database.seed import seed  # noqa: E402


def main() -> None:
    utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("messages", nargs="*")
    ap.add_argument("--customer", required=True)
    ap.add_argument("--pin", required=True)
    ap.add_argument("--date", default=date.today().isoformat())
    ap.add_argument("--provider")
    ap.add_argument("--db")
    ap.add_argument("--reply", choices=["template", "llm"])
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--crash-at")
    ap.add_argument("--fault", action="append", default=[], help="tool=n, fail the next n calls (-1 always)")
    ap.add_argument("--trace", action="store_true", help="show steps, tokens and what was cut")
    a = ap.parse_args()
    s = Settings()
    s.provider, s.db_path, s.reply_mode = a.provider or s.provider, a.db or s.db_path, a.reply or s.reply_mode
    if not Path(s.db_path).exists():
        seed(s.db_path, date.fromisoformat(a.date))
    c = connect(s.db_path)
    if not authenticate(c, a.customer, a.pin):
        raise SystemExit("Wrong customer ID or PIN.")
    c.close()
    sid = ConversationManager.latest_open_session(s.db_path, a.customer) if a.resume else None
    if a.crash_at:
        os.environ["SERVICEMATE_HARD_CRASH"] = "1"
    m = ConversationManager(get_provider(s.provider), s, a.customer, date.fromisoformat(a.date), session_id=sid, crash_at=a.crash_at,
                            faults={k: int(v) for k, v in (f.split("=") for f in a.fault)})
    print(f"[process {os.getpid()} | session {m.state.session_id}{' resumed' if m.resumed else ''} | {a.date} | {m.p.model_id}]", flush=True)
    if r := m.resume():
        print("[finished the request that was interrupted]\nServiceMate:", r.reply, flush=True)
    else:
        print("ServiceMate:", m.greeting(), flush=True)

    def turn(text):
        r = m.handle(text)
        if a.trace:
            if r.understanding:
                print("  understand:", r.understanding.source, [(q.intent.value, q.tool_args, q.missing) for q in r.understanding.requests])
            for i, st in enumerate(r.state.steps if r.llm_calls else [], 1):
                print(f"  step {i} [{st.source}] think: {st.thought}\n    act: {st.action} {st.args}\n    observe: {st.observation[:200]}")
            for name, cx in r.contexts:
                cut = [f"{x.id}:{x.action}" for x in cx.audit if x.action != "kept"]
                print(f"  context {name}: {cx.tokens_before} -> {cx.tokens_after} tokens (+{cx.reserve} reply <= {cx.limit}) cut: {cut or 'nothing'}")
            print(f"  {r.llm_calls} model calls, {r.input_tokens} in / {r.output_tokens} out, {r.latency_s:.1f}s, reply: {r.reply_source} {r.guard_problems or ''}")
        print("ServiceMate:", r.reply, flush=True)

    if a.messages:
        for t in a.messages:
            print("Customer:", t, flush=True)
            turn(t)
    else:
        while (t := input("Customer: ").strip()) not in ("", "quit", "exit"):
            turn(t)


if __name__ == "__main__":
    try:
        main()
    except LLMError as e:
        sys.exit(f"The language model is not available. {e}")
