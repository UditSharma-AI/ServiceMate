"""Groq request allowance and usage. Sends nothing.

    python scripts/api_usage.py             this installation
    python scripts/api_usage.py --export    write usage/<share>.json, to be committed
    python scripts/api_usage.py --team      add up the committed summaries of all installations
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.usage import AllowanceError, UsageTracker, merge  # noqa: E402
from config.settings import utf8_console  # noqa: E402

if __name__ == "__main__":
    utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", action="store_true")
    ap.add_argument("--team", action="store_true")
    a = ap.parse_args()
    try:
        if a.team:
            print(json.dumps(merge(), indent=1))
        else:
            t = UsageTracker()
            print(json.dumps(t.summary(), indent=1))
            for r in t.rows():
                print(f"  #{r['n']:<3} {r['ts']} {r['purpose']:<11} {r['status']:<13} in {r['input_tokens'] or '-'} out {r['output_tokens'] or '-'} {r['latency_s'] or '-'} s {r['error'] or ''}")
            if a.export:
                print("Wrote", t.export())
    except AllowanceError as e:
        sys.exit(str(e))
