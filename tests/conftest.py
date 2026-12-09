import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database.db import connect  # noqa: E402
from database.seed import seed  # noqa: E402
from tools.base import ToolContext  # noqa: E402

ANCHOR = date(2026, 11, 20)


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "t.db"
    seed(p, ANCHOR)
    return p


@pytest.fixture
def ctx(db):
    conn = connect(db)
    yield ToolContext(conn=conn, customer_id="C1001", session_id="S-test", today=ANCHOR)
    conn.close()
