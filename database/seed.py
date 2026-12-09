"""Create and populate the synthetic database.

    python -m database.seed [--db data/servicemate.db] [--anchor YYYY-MM-DD] [--force]

Everything here is fictional: example.com addresses, 00000-prefixed phone numbers, invented areas.
Bills, readings and outages are dated relative to the anchor date, so the same seed reproduces
the same database for the same anchor.
"""
from __future__ import annotations

import argparse
import random
from datetime import date, timedelta
from pathlib import Path

from database.db import connect, hash_pin, init_db, transaction

AREAS = ["Lakeview", "Maple Heights", "Sunrise Colony", "Old Harbour", "Rosewood", "Tech Valley"]

# id, name, area, meter, tariff, status, last reading, [amounts newest first], newest bill status
PEOPLE = [
    ("C1001", "Asha Verma", "Lakeview", "Domestic", "ACTIVE", 15020, [1842.50, 1675.00, 2110.75, 1980.00], "UNPAID"),
    ("C1002", "Rohan Iyer", "Sunrise Colony", "Domestic", "ACTIVE", 8450, [964.00, 1012.25, 1105.50, 998.00], "PAID"),
    ("C1003", "Meera Nair", "Old Harbour", "Domestic", "ACTIVE", 22310, [3120.00, 2985.50, 3340.25, 3055.00], "UNPAID"),
    ("C1004", "Kabir Das", "Maple Heights", "Commercial", "ACTIVE", 40875, [8740.00, 8215.75, 9020.50, 8660.00], "PAID"),
    ("C1005", "Leela Rao", "Rosewood", "Domestic", "DISCONNECTED", 5210, [712.25, 690.00, 655.50, 701.00], "UNPAID"),
    ("C1006", "Imran Sheikh", "Tech Valley", "Domestic", "ACTIVE", 11990, [1430.00, 1388.75, 1512.00, 1470.50], "UNPAID"),
]
EXTRA = ["Nisha Kulkarni", "Arjun Bose", "Farah Khan", "Dev Menon", "Tara Joshi", "Vikram Pillai"]


def _month_start(d: date, back: int) -> date:
    m = d.year * 12 + d.month - 1 - back
    return date(m // 12, m % 12 + 1, 1)


def demo_pin(customer_id: str) -> str:
    """Synthetic demo PINs: 4 digits derived from the fictional ID (C1001 -> 1001)."""
    return customer_id[1:]


def seed(path: str | Path, anchor: date, rng_seed: int = 139) -> None:
    init_db(path)
    rng = random.Random(rng_seed)
    people = list(PEOPLE)
    for i, name in enumerate(EXTRA):
        base = rng.randint(900, 3500)
        people.append((f"C{1007 + i}", name, rng.choice(AREAS), "Domestic", "ACTIVE", rng.randint(3000, 45000),
                       [round(base * rng.uniform(0.85, 1.15), 2) for _ in range(4)], rng.choice(["PAID", "UNPAID"])))
    conn = connect(path)
    with transaction(conn):
        for i, a in enumerate(AREAS, 1):
            conn.execute("INSERT INTO areas VALUES (?,?)", (i, a))
        for n, (cid, name, area, tariff, status, last, amounts, bstat) in enumerate(people, 1):
            salt = f"salt-{cid}"
            meter = f"MTR-{70000 + n * 37}"
            conn.execute("INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                cid, name, f"00000-{10000 + n:05d}", f"{name.split()[0].lower()}.{cid.lower()}@example.com",
                f"Flat {n * 3}, Block {chr(64 + n)}, {area}", AREAS.index(area) + 1, meter, tariff, status,
                salt, hash_pin(demo_pin(cid), salt)))
            reading = last
            for back, amount in enumerate(amounts, 1):
                start = _month_start(anchor, back)
                end = _month_start(anchor, back - 1) - timedelta(days=1)
                units = int(amount // 7.5)
                conn.execute("INSERT INTO bills VALUES (?,?,?,?,?,?,?,?)", (
                    f"B{cid[1:]}-{start:%Y%m}", cid, start.isoformat(), end.isoformat(), units, amount,
                    (end + timedelta(days=25)).isoformat(), bstat if back == 1 else "PAID"))
                conn.execute("INSERT INTO meter_readings(customer_id,meter_no,reading,reading_date,source)"
                             " VALUES (?,?,?,?,'FIELD')", (cid, meter, reading, end.isoformat()))
                reading = max(0, reading - units)
        y = anchor - timedelta(days=1)
        t = anchor + timedelta(days=1)
        for row in [
            ("O-501", 1, "UNPLANNED", "ACTIVE", "Transformer fault", f"{anchor}T09:10", f"{anchor}T18:30"),
            ("O-502", 2, "PLANNED", "SCHEDULED", "Feeder maintenance", f"{t}T10:00", f"{t}T14:00"),
            ("O-503", 4, "UNPLANNED", "ACTIVE", "Underground cable damage", f"{anchor}T07:45", None),
            ("O-504", 5, "UNPLANNED", "RESOLVED", "Tree on line", f"{y}T12:00", f"{y}T16:20"),
        ]:
            conn.execute("INSERT INTO outages VALUES (?,?,?,?,?,?,?)", row)
    conn.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/servicemate.db")
    ap.add_argument("--anchor", default=date.today().isoformat())
    ap.add_argument("--force", action="store_true", help="replace an existing database")
    a = ap.parse_args()
    p = Path(a.db)
    if p.exists():
        if not a.force:
            raise SystemExit(f"{p} already exists. Use --force to replace it.")
        p.unlink()
    seed(p, date.fromisoformat(a.anchor))
    print(f"Created {p} with {len(PEOPLE) + len(EXTRA)} synthetic customers, anchor {a.anchor}.")


if __name__ == "__main__":
    main()
