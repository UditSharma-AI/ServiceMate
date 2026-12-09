"""Prompt development on the dev set only:  python scripts/dev_nlu.py qwen v2 few_shot"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.llm import get_provider  # noqa: E402
from evaluation.metrics import f1, rate  # noqa: E402
from evaluation.nlu import run_nlu  # noqa: E402

p = get_provider(sys.argv[1])
items = json.loads(Path("data/nlu_dev.json").read_text(encoding="utf-8"))["items"]
for spec in sys.argv[2:]:
    v, s = spec.split(":")
    r = run_nlu(p, items, version=v, prompting=s, verbose=True)
    print(f"== {spec}: raw intent {rate(x['raw']['intent_ok'] for x in r):.2f} exact {rate(x['raw']['exact'] for x in r):.2f} "
          f"F1 {f1([x['raw'] for x in r])} | pipeline exact {rate(x['final']['exact'] for x in r):.2f} "
          f"| {sum(x['latency_s'] for x in r) / len(r):.1f}s, {sum(x['input_tokens'] for x in r) / len(r):.0f} tok in\n")
