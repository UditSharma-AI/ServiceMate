"""Scoring functions shared by all experiments."""
from __future__ import annotations

ENT = ("month", "area", "reading", "customer_id", "fact_key", "fact_value")


def norm(v) -> str:
    return " ".join(str(v).lower().replace(",", "").split())


def same(field: str, a, b) -> bool:
    a, b = norm(a), norm(b)
    if field == "fact_value":       # "SMS updates" vs "SMS": at most one extra word
        return (a in b or b in a) and abs(len(a.split()) - len(b.split())) <= 1
    if field == "month":            # "September" vs "sep 2026"
        return a[:3] == b[:3] and (a[-2:] == b[-2:] if a[-2:].isdigit() and b[-2:].isdigit() else True)
    return a == b


def score_turn(gold: list[dict], pred: list[dict]) -> dict:
    """intent_ok: same multiset of intents. tp/fp/fn: entity values on requests paired by intent."""
    gi, pi = sorted(g["intent"] for g in gold), sorted(p["intent"] for p in pred)
    tp = fp = fn = 0
    left = list(pred)
    for g in gold:
        p = next((x for x in left if x["intent"] == g["intent"]), None)
        if p:
            left.remove(p)
        for f in ENT:
            gv, pv = g.get(f), (p or {}).get(f)
            if gv is not None and pv is not None:
                if same(f, gv, pv):
                    tp += 1
                else:
                    fp += 1
                    fn += 1
            elif gv is not None:
                fn += 1
            elif pv is not None:
                fp += 1
    for p in left:
        fp += sum(p.get(f) is not None for f in ENT)
    return {"intent_ok": gi == pi, "tp": tp, "fp": fp, "fn": fn, "exact": gi == pi and fp == 0 and fn == 0}


def f1(rows: list[dict]) -> float | None:
    tp, fp, fn = (sum(r[k] for r in rows) for k in ("tp", "fp", "fn"))
    return 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None


def rate(xs) -> float | None:
    xs = [bool(x) for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion. Small samples deserve visible uncertainty."""
    if not n:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5
    return (max(0.0, (c - h) / d), min(1.0, (c + h) / d))
