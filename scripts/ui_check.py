"""Drives both apps in a real browser and checks them. Uses the mock provider, so it costs no Groq requests.
    pip install playwright && playwright install chromium
    python scripts/ui_check.py                    screenshots go to a temporary folder
    SERVICEMATE_UI_PROVIDER=qwen SERVICEMATE_UI_SAVE=1 python scripts/ui_check.py     local model, replace assets/screenshots
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from database.db import connect  # noqa: E402
from evaluation.e2e import long_paste  # noqa: E402

tmp = tempfile.mkdtemp()
OUT = ROOT / "assets" / "screenshots" if os.getenv("SERVICEMATE_UI_SAVE") else Path(tmp) / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
ENV = {**os.environ, "SERVICEMATE_DB": f"{tmp}/ui.db", "SERVICEMATE_LOG": f"{tmp}/ui.jsonl", "SERVICEMATE_PROVIDER": os.getenv("SERVICEMATE_UI_PROVIDER", "mock"), "SERVICEMATE_REPLY": "template"}


def serve(file, port):
    with socket.socket() as k:
        if k.connect_ex(("localhost", port)) == 0:
            raise SystemExit(f"Port {port} is already in use. Stop the other server first.")
    p = subprocess.Popen([sys.executable, "-m", "streamlit", "run", file, "--server.port", str(port), "--server.headless", "true"], cwd=ROOT, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://localhost:{port}/_stcore/health", timeout=1)
            return p
        except Exception:
            time.sleep(0.5)
    raise SystemExit("server did not start")


def settle(pg):
    pg.wait_for_timeout(700)
    pg.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]') && !document.querySelector('[data-testid=\"stSpinner\"]')", timeout=180_000)
    pg.wait_for_timeout(900)


def login(pg, cid="1001"):
    pg.goto("http://localhost:8601")
    pg.get_by_label("PIN").fill(cid)
    pg.get_by_role("button", name="Sign in").click()
    pg.get_by_text("I'm ServiceMate").wait_for(timeout=120_000)
    settle(pg)


def send(pg, text, wait):
    n = pg.locator('[data-testid="stChatMessage"]').count()
    box = pg.get_by_placeholder("Type your message")
    box.fill(text)
    box.press("Enter")
    pg.wait_for_function(f"() => document.querySelectorAll('[data-testid=\"stChatMessage\"]').length >= {n + 2}", timeout=180_000)
    settle(pg)
    assert wait in pg.locator('[data-testid="stChatMessage"]').last.inner_text(), pg.locator('[data-testid="stChatMessage"]').last.inner_text()


def subs():
    c = connect(ENV["SERVICEMATE_DB"])
    n = c.execute("SELECT COUNT(*) FROM meter_submissions").fetchone()[0]
    c.close()
    return n


def shot(pg, name):
    pg.screenshot(path=str(OUT / f"{name}.png"))
    print("saved", name, flush=True)


with sync_playwright() as pw:
    exe = os.getenv("CHROMIUM_PATH")
    br = pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch()   # before the server, so a missing browser leaves nothing running
    srv = serve("app.py", 8601)
    try:
        pg = br.new_page(viewport={"width": 1280, "height": 860})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto("http://localhost:8601")
        pg.get_by_label("PIN").fill("9999")
        pg.get_by_role("button", name="Sign in").click()
        pg.get_by_text("doesn't match").wait_for()
        shot(pg, "01_sign_in_wrong_pin")
        login(pg)
        shot(pg, "02_home")
        pg.get_by_role("button", name="Please check my electricity bill").click()
        pg.get_by_text("₹1,842.50").first.wait_for(timeout=180_000)
        settle(pg)
        c = connect(ENV["SERVICEMATE_DB"])
        prev = c.execute("SELECT MAX(reading) FROM meter_readings WHERE customer_id='C1001'").fetchone()[0]
        c.close()
        send(pg, f"My meter reading is {prev + 130}", "Nothing has been changed yet")
        assert subs() == 0
        shot(pg, "03_confirm_before_change")
        pg.get_by_role("button", name="Yes, confirm").click()
        pg.get_by_text("Your reference is").wait_for(timeout=60_000)
        settle(pg)
        assert subs() == 1
        shot(pg, "04_saved_with_reference")
        send(pg, "Please remember that I prefer WhatsApp", "WhatsApp")
        send(pg, "yes", "saved your contact channel")
        srv.kill()                      # the whole program stops
        srv.wait()
        srv = serve("app.py", 8601)     # and starts again
        login(pg)
        assert pg.get_by_text("Your reference is").count()
        send(pg, "What do you remember about me?", "WhatsApp")
        pg.get_by_text("Show my saved details").click()
        settle(pg)
        shot(pg, "05_memory_after_restart")
        pg.get_by_role("button", name="New chat").click()
        settle(pg)
        box = pg.get_by_placeholder("Type your message")
        big = long_paste().replace("submit my meter reading 15280", "tell me my bill amount")
        box.fill(big)
        box.press("Enter")
        pg.locator('[data-testid="stChatMessage"]', has_text="₹1,842.50").first.wait_for(timeout=180_000)
        settle(pg)
        pg.get_by_text("What was kept and cut").click()
        settle(pg)
        pg.get_by_text("What was kept and cut").scroll_into_view_if_needed()
        pg.mouse.wheel(0, 3000)
        pg.wait_for_timeout(500)
        shot(pg, "06_context_audit")
        srv.kill()
        srv = serve("dashboard.py", 8602)
        pg.goto("http://localhost:8602")
        pg.get_by_text("Largest prompt").wait_for(timeout=120_000)
        settle(pg)
        shot(pg, "07_dashboard")
        for t in ("Latency and tokens", "Tools and memory", "Results", "Call inspector"):
            pg.get_by_role("tab", name=t).click()
            settle(pg)
            assert not pg.locator('[data-testid="stException"]').count(), t
        pg.get_by_role("tab", name="Results").click()
        settle(pg)
        shot(pg, "08_dashboard_results")
        assert not errs, errs
        print("UI check passed, screenshots in", OUT)
    except Exception:
        pg.screenshot(path=f"{tmp}/ui_fail.png")
        raise
    finally:
        srv.kill()
        br.close()
