"""What this computer offers, and which ServiceMate providers can run on it. Use it on Windows and on Prayogshala.

    python scripts/check_env.py                       facts only, no request is sent to Groq
    python scripts/check_env.py --save windows        also write docs/environments/windows.json (no key, no user name)
    python scripts/check_env.py --call                one real test call with the configured provider (Groq: uses 1 request)
"""
import argparse
import ctypes
import importlib.metadata as md
import importlib.util
import json
import os
import platform
import shutil
import socket
import ssl
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def ram_gb() -> float | None:
    try:
        if sys.platform == "win32":
            class M(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("total", "avail", "tp", "ap", "tv", "av", "ae")]
            m = M()
            m.length = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return round(m.total / 2**30, 1)
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        for f in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):     # container limit
            if Path(f).exists() and (v := Path(f).read_text(encoding="utf-8").strip()).isdigit():
                total = min(total, int(v))
        return round(total / 2**30, 1)
    except (OSError, ValueError, AttributeError):
        return None


def reach(host: str) -> str:
    """Open a TLS connection only. No request is made, so this costs nothing."""
    try:
        with socket.create_connection((host, 443), timeout=6) as s, ssl.create_default_context().wrap_socket(s, server_hostname=host):
            return "reachable"
    except OSError as e:
        return f"not reachable directly ({type(e).__name__})" + ("; a proxy is configured, so it may still work" if os.getenv("HTTPS_PROXY") or os.getenv("https_proxy") else "")


def ver(p: str) -> str | None:
    try:
        return md.version(p)
    except md.PackageNotFoundError:
        return None


def facts() -> dict:
    from evaluation.run_all import cpu_name
    in_jupyter = bool(os.getenv("JUPYTERHUB_USER") or os.getenv("JPY_PARENT_PID") or os.getenv("JUPYTER_SERVER_URL"))
    return {"checked": datetime.now().isoformat(timespec="seconds"), "python": platform.python_version(), "python_ok": (3, 11) <= sys.version_info[:2] <= (3, 14), "system": platform.platform(),
            "cpu": cpu_name(), "cores": os.cpu_count(), "ram_gb": ram_gb(), "gpu_tool_found": bool(shutil.which("nvidia-smi")), "free_disk_gb": round(shutil.disk_usage(ROOT).free / 2**30, 1),
            "inside_jupyter": in_jupyter, "jupyter_server_proxy": ver("jupyter-server-proxy"), "git": bool(shutil.which("git")), "project_folder_writable": os.access(ROOT, os.W_OK),
            "network": {h: reach(h) for h in ("api.groq.com", "pypi.org")},
            "packages": {p: ver(p) for p in ("streamlit", "pydantic", "openai", "tiktoken", "pandas", "plotly", "matplotlib", "reportlab", "pytest", "llama-cpp-python")}}


def main() -> None:
    if importlib.util.find_spec("pydantic") is None:
        sys.exit(f"Python {platform.python_version()}. The packages are not installed yet. Run: python -m pip install -r requirements.txt")
    from agent.llm import PROVIDERS, get_provider, provider_problem
    from config.settings import CONTEXT_LIMIT, Settings, utf8_console
    utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--save", metavar="NAME")
    ap.add_argument("--call", action="store_true")
    a = ap.parse_args()
    f = facts()
    f["providers"] = {n: provider_problem(n) or "ready" for n in PROVIDERS}
    f["selected_provider"] = Settings().provider
    f["context_limit"] = CONTEXT_LIMIT
    if a.call:
        from config.settings import GenSettings
        from context.context_manager import ContextManager
        p = get_provider(f["selected_provider"])
        c = ContextManager(p.counter, p.render).build(system="You are a connection test.", message="Reply with the single word: ready")
        r = p.complete("reply", c, GenSettings(max_tokens=20), meta={"fallback": "ready"})
        f["test_call"] = {"model": p.model_id, "kind": p.kind, "answer": r.text.strip()[:60], "input_tokens": r.input_tokens, "output_tokens": r.output_tokens, "estimated_input": c.tokens_after,
                          "usage_source": r.usage_source, "latency_s": round(r.latency_s, 2), "finish_reason": r.finish_reason}
        if p.kind == "hosted":
            f["requests_left"] = p.tracker.remaining
    print(json.dumps(f, indent=1, ensure_ascii=False))
    if a.save:
        out = ROOT / "docs" / "environments" / f"{''.join(x for x in a.save if x.isalnum() or x in '-_')}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(f, indent=1, ensure_ascii=False), encoding="utf-8")
        print("Saved", out.relative_to(ROOT))


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:       # LLMError: show the reason, not a traceback
        sys.exit(f"{type(e).__name__}: {e}")
