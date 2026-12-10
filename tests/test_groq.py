"""Groq adapter and request allowance, tested against a local stand-in server. Nothing here reaches Groq or uses the team allowance."""
import json
import multiprocessing as mp
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

import agent.llm as llm
from agent.conversation import ConversationManager
from agent.llm import GROQ_BASE, GROQ_MODEL, GroqProvider, LLMError, LLMOutputError, MockProvider, get_provider, provider_problem, strict_schema
from agent.schemas import UNDERSTAND_SCHEMA, act_schema
from agent.usage import AllowanceError, UsageTracker, load_allowance, merge
from config.settings import GenSettings, Settings
from conftest import ANCHOR
from context.context_manager import ContextManager
from tools.registry import TOOLS

KEY = "gsk_" + "x" * 30


@pytest.fixture
def server():
    """Answers from a script of (status, headers, body); the last entry repeats."""
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            srv.seen.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            status, headers, body = srv.script.pop(0) if len(srv.script) > 1 else srv.script[0]
            if status == "hang":
                time.sleep(1.5)
                return
            data = json.dumps(body).encode()
            self.send_response(status)
            for k, v in {"content-type": "application/json", "content-length": str(len(data)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a): ...
    srv = HTTPServer(("127.0.0.1", 0), H)
    srv.seen, srv.script = [], []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()


def ok(text, pin=900, pout=60, reasoning=20, why="stop"):
    return 200, {}, {"id": "1", "object": "chat.completion", "created": 1, "model": GROQ_MODEL, "choices": [{"index": 0, "finish_reason": why, "message": {"role": "assistant", "content": text}}],
                     "usage": {"prompt_tokens": pin, "completion_tokens": pout, "total_tokens": pin + pout, "completion_tokens_details": {"reasoning_tokens": reasoning}}}


def err(status, message="x", code="c", failed_generation=None, **headers):
    e = {"message": message, "type": "t", "code": code}
    if failed_generation is not None:
        e["failed_generation"] = failed_generation
    return status, headers, {"error": e}


def allowance(tmp, limit=50, **shares):
    f = tmp / "allow.json"
    f.write_text(json.dumps({"team_limit": limit, "shares": shares or {"a": 50}}), encoding="utf-8")
    return f


def tracker(tmp, share=50, name="a"):
    return UsageTracker(name, tmp / "usage.db", allowance(tmp, a=share), tmp / "exports")


def groq(tmp, server, share=50, **k):
    return GroqProvider(KEY, base_url=f"http://127.0.0.1:{server.server_port}/openai/v1", tracker=tracker(tmp, share), **{"timeout": 5, "max_wait": 0, **k})


def ctx(p, message="hello"):
    return ContextManager(p.counter, p.render).build(system="Rules.", message=message)


# ---------------------------------------------------------------- request format
def test_request_uses_documented_groq_parameters(tmp_path, server):
    server.script = [ok('{"requests":[{"intent":"bill_enquiry"}]}')]
    p = groq(tmp_path, server)
    r = p.complete("understand", ctx(p), GenSettings(max_tokens=200), UNDERSTAND_SCHEMA)
    b = server.seen[0]
    assert b["model"] == "openai/gpt-oss-20b" and b["max_completion_tokens"] == 400 and "max_tokens" not in b
    assert b["reasoning_effort"] == "low" and b["include_reasoning"] is False and b["response_format"]["json_schema"]["strict"] is True
    assert (r.input_tokens, r.output_tokens, r.reasoning_tokens, r.usage_source) == (900, 60, 20, "server")


def test_strict_schema_makes_optional_fields_nullable():
    for s in (UNDERSTAND_SCHEMA, act_schema(list(TOOLS))):
        def walk(x):
            if isinstance(x.get("properties"), dict):
                assert x["required"] == list(x["properties"]) and x["additionalProperties"] is False
                for v in x["properties"].values():
                    walk(v)
            if "items" in x:
                walk(x["items"])
        walk(strict_schema(s))
    item = strict_schema(UNDERSTAND_SCHEMA)["properties"]["requests"]["items"]["properties"]
    assert item["month"]["type"] == ["string", "null"] and None in item["fact_key"]["enum"] and item["intent"]["type"] == "string"


def test_address_and_model_are_fixed(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    assert GROQ_BASE == "https://api.groq.com/openai/v1" and GROQ_MODEL == "openai/gpt-oss-20b"
    assert set(llm.PROVIDERS) == {"groq", "qwen", "smollm", "mock"}


# ---------------------------------------------------------------- failures
@pytest.mark.parametrize("reply,words,status", [
    (err(401), "API key", "AUTH_FAILED"), (err(403), "403", "FORBIDDEN"), (err(404), "does not offer", "NOT_FOUND"), (err(400, "bad field"), "bad field", "BAD_REQUEST"),
    (err(429, "Rate limit reached for org_abc123", **{"retry-after": "37"}), "37 seconds", "RATE_LIMITED"), (err(429, **{"retry-after": "7200"}), "120 minutes", "RATE_LIMITED")])
def test_errors_are_clear_and_not_retried(tmp_path, server, reply, words, status):
    server.script = [reply]
    p = groq(tmp_path, server, max_wait=100)
    with pytest.raises(LLMError, match=words) as e:
        p.complete("reply", ctx(p), GenSettings())
    assert len(server.seen) == 1 and p.tracker.used == 1 and p.tracker.rows()[0]["status"] == status
    assert "org_abc123" not in str(e.value) and KEY not in str(e.value) + json.dumps(p.tracker.rows())


def test_server_error_is_repeated_once_and_both_requests_count(tmp_path, server):
    server.script = [err(503), ok("fine")]
    p = groq(tmp_path, server, max_wait=5)
    r = p.complete("reply", ctx(p), GenSettings())
    assert r.text == "fine" and r.retries == 1 and len(server.seen) == 2 == p.tracker.used
    server.script = [err(503)]
    with pytest.raises(LLMError, match="server error"):
        p.complete("reply", ctx(p), GenSettings())
    assert len(server.seen) == 4 == p.tracker.used


def test_timeout_and_no_network(tmp_path, server):
    server.script = [("hang", {}, {})]
    p = groq(tmp_path, server, timeout=0.3)
    with pytest.raises(LLMError, match="in time"):
        p.complete("reply", ctx(p), GenSettings())
    assert p.tracker.used == 1
    q = GroqProvider(KEY, base_url="http://127.0.0.1:9/openai/v1", tracker=p.tracker, timeout=1, max_wait=5)
    with pytest.raises(LLMError, match="could not be reached"):
        q.complete("reply", ctx(q), GenSettings())
    assert q.tracker.used == 1 and q.tracker.rows()[-1]["status"] == "NOT_SENT"      # nothing left the computer


@pytest.mark.parametrize("reply,words,status", [(ok("", why="length"), "cut off", "INCOMPLETE"), (ok('{"requests":[{"int', why="length"), "cut off", "INCOMPLETE"), (ok("  "), "no text", "EMPTY"),
                                                (err(400, "Generated JSON does not match the expected schema", "json_validate_failed"), "did not match", "BAD_OUTPUT"),
                                                (err(400, "Failed to validate JSON", "json_validate_failed", ""), "did not match", "BAD_OUTPUT"),
                                                (err(400, "Failed to validate JSON", "json_validate_failed", "max completion tokens reached before generating a valid document"), "400-token reserve", "BAD_OUTPUT")])
def test_incomplete_answers_are_never_used(tmp_path, server, reply, words, status):
    server.script = [reply]
    p = groq(tmp_path, server)
    with pytest.raises(LLMOutputError, match=words):
        p.complete("understand", ctx(p), GenSettings(), UNDERSTAND_SCHEMA)
    assert p.tracker.rows()[0]["status"] == status


# ---------------------------------------------------------------- V31
def test_v31_is_checked_before_and_after_the_call(tmp_path, server):
    server.script = [ok("x", pin=2601)]
    p = groq(tmp_path, server)
    with pytest.raises(LLMError, match="2601 prompt tokens"):
        p.complete("reply", ctx(p), GenSettings())
    c = ctx(p, "word " * 20000)
    assert c.tokens_after <= 2600 and not c.exact and c.audit_dict()["counting"].startswith("estimate")
    assert c.tokens_after == p.counter.count(c.prompt) + p.counter.overhead and p.counter.overhead > 160


@pytest.mark.parametrize("make", [lambda t, s: groq(t, s), lambda t, s: MockProvider()])
def test_no_call_without_the_context_manager(tmp_path, server, make):
    p = make(tmp_path, server)
    with pytest.raises(LLMError, match="ContextManager"):
        p.complete("reply", "a raw prompt", GenSettings())
    big = ctx(p)
    big.tokens_after = 2601
    with pytest.raises(LLMError, match="over the input budget"):
        p.complete("reply", big, GenSettings())
    assert not server.seen


# ---------------------------------------------------------------- allowance
def test_allowance_stops_requests_and_survives_restart(tmp_path, server):
    server.script = [ok("fine")]
    for _ in range(3):      # a new provider each time, as after restarting the app
        p = groq(tmp_path, server, share=3)
        p.complete("reply", ctx(p), GenSettings())
    p = groq(tmp_path, server, share=3)
    assert p.tracker.remaining == 0
    with pytest.raises(LLMError, match="used up"):
        p.complete("reply", ctx(p), GenSettings())
    assert len(server.seen) == 3


def _take(db, allow, exports, q):
    t, n = UsageTracker("a", db, allow, exports), 0
    for _ in range(30):
        try:
            t.book("m", "x", 1)
            n += 1
        except AllowanceError:
            pass
    q.put(n)


def test_parallel_processes_cannot_exceed_the_share(tmp_path):
    tracker(tmp_path, 50)
    c = mp.get_context("spawn")
    q = c.Queue()
    ps = [c.Process(target=_take, args=(tmp_path / "usage.db", tmp_path / "allow.json", tmp_path / "exports", q)) for _ in range(4)]
    [p.start() for p in ps]
    taken = [q.get(timeout=60) for _ in ps]
    [p.join() for p in ps]
    assert sum(taken) == 50      # 120 attempts


def test_shares_cannot_add_up_to_more_than_the_team_limit(tmp_path):
    for bad in ({"a": 30, "b": 21}, {"a": -1}, {"a": 1.5}, {"a": True}):
        with pytest.raises(AllowanceError):
            load_allowance(allowance(tmp_path, **bad))
    with pytest.raises(AllowanceError):
        load_allowance(allowance(tmp_path, limit=51, a=1))
    a = load_allowance()        # the committed file
    assert a["team_limit"] == 50 and sum(a["shares"].values()) <= 50


def test_every_installation_needs_its_own_name(tmp_path, monkeypatch):
    monkeypatch.delenv("SERVICEMATE_INSTALLATION", raising=False)
    with pytest.raises(AllowanceError, match="SERVICEMATE_INSTALLATION"):
        UsageTracker(None, tmp_path / "u.db", allowance(tmp_path, a=5, b=5), tmp_path)
    UsageTracker("a", tmp_path / "u.db", allowance(tmp_path, a=5, b=5), tmp_path)
    with pytest.raises(AllowanceError, match="belongs to 'a'"):     # switching names must not give a second share
        UsageTracker("b", tmp_path / "u.db", allowance(tmp_path, a=5, b=5), tmp_path)


def test_deleting_the_usage_file_does_not_reset_an_exported_count(tmp_path):
    t = tracker(tmp_path, 5)
    for _ in range(4):
        t.settle(t.book("m", "x", 1), "OK", input_tokens=100, output_tokens=10, latency_s=0.5)
    t.export()
    team = merge(tmp_path / "exports")
    assert team["used"] == 4 and team["total_tokens"] == 440
    (tmp_path / "usage.db").unlink()
    again = tracker(tmp_path, 5)
    assert again.used == 4 and again.remaining == 1
    with pytest.raises(AllowanceError, match="another usage file"):
        again.export()


def test_per_minute_limit_is_avoided_without_spending_a_request(tmp_path, server):
    server.script = [ok("fine", pin=2500, pout=390)]
    p = groq(tmp_path, server)
    for _ in range(2):
        p.complete("reply", ctx(p), GenSettings())
    p.tracker.settle(p.tracker.book("m", "x", 1), "OK", input_tokens=2500, output_tokens=100)
    with pytest.raises(LLMError, match="No request was sent"):
        p.complete("reply", ctx(p), GenSettings())
    assert len(server.seen) == 2 and 50 < p.tracker.seconds_until_room(600, 8000) <= 60


def test_cost_summary(tmp_path):
    t = tracker(tmp_path)
    t.settle(t.book("m", "x", 1), "OK", input_tokens=1_000_000, output_tokens=1_000_000, latency_s=1.0)
    t.settle(t.book("m", "x", 1), "RATE_LIMITED")
    s = t.summary()
    assert s["estimated_usd_at_list_price"] == pytest.approx(0.17 + 0.36) and s["charged_usd_on_free_plan"] == 0 and s["errors"] == {"RATE_LIMITED": 1} and s["requests_without_reported_usage"] == 1


# ---------------------------------------------------------------- configuration and whole conversations
def test_missing_key_wrong_provider_and_missing_llama_are_explained(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "")
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        get_provider("groq")
    monkeypatch.setenv("GROQ_API_KEY", "your-key-here")
    assert "GROQ_API_KEY" in provider_problem("groq")
    with pytest.raises(LLMError, match="Unknown provider"):
        get_provider("gemini")
    monkeypatch.setattr(llm.importlib.util, "find_spec", lambda n: None)
    assert "requirements-local.txt" in provider_problem("qwen") and "groq" in provider_problem("qwen")


def chat(tmp_path, db, p):
    return ConversationManager(p, Settings(provider="groq", db_path=str(db), log_path=str(tmp_path / "l.jsonl"), prompt_version="v2", prompting="few_shot", reply_mode="template"), "C1001", ANCHOR)


def nulls(**k):
    return {x: k.get(x) for x in ("intent", "month", "area", "reading", "customer_id", "fact_key", "fact_value")}


def test_whole_meter_submission_through_the_groq_adapter(tmp_path, db, server):
    act = lambda a, **k: ok(json.dumps({"thought": "next", "action": a, "args": {x: k.get(x) for x in ("month", "area", "reading", "key", "value")}}))  # noqa: E731
    server.script = [ok(json.dumps({"requests": [nulls(intent="meter_reading", reading=15240)]})), act("get_previous_meter_reading"), act("submit_meter_reading", reading=15240)]
    m = chat(tmp_path, db, groq(tmp_path, server))
    assert "Nothing has been changed yet" in m.handle("My meter reading is 15240").reply
    assert m.conn.execute("SELECT COUNT(*) FROM meter_submissions").fetchone()[0] == 0
    assert "MR-202611-" in m.handle("yes").reply and len(server.seen) == 3 == m.p.tracker.used      # "yes" costs no request
    log = [json.loads(x) for x in (tmp_path / "l.jsonl").read_text(encoding="utf-8").splitlines()]
    call = next(e for e in log if e["event"] == "llm_call")
    assert call["usage_source"] == "server" and call["provider_kind"] == "hosted" and call["context"]["exact"] is False and call["context"]["reserve"] == 400
    assert KEY not in (tmp_path / "l.jsonl").read_text(encoding="utf-8")
    m.conn.close()


def test_provider_failure_is_shown_not_answered_from_rules(tmp_path, db, server):
    server.script = [err(429, **{"retry-after": "60"})]
    m = chat(tmp_path, db, groq(tmp_path, server))
    with pytest.raises(LLMError, match="free-plan limit"):
        m.handle("What is my bill?")
    assert m.history() == [] and m.state.turn_no == 0 and m.state.workflow == "idle"
    server.script = [ok(json.dumps({"requests": [nulls(intent="greeting")]}))]
    assert "Hello" in m.handle("hello").reply       # usable again once the limit has passed
    m.conn.close()


def test_failure_in_the_middle_of_a_task_can_be_continued(tmp_path, db, server):
    server.script = [ok(json.dumps({"requests": [nulls(intent="bill_enquiry")]})), err(429)]
    m = chat(tmp_path, db, groq(tmp_path, server))
    with pytest.raises(LLMError):
        m.handle("What is my bill?")
    assert m.state.workflow == "acting"
    server.script = [ok(json.dumps({"thought": "x", "action": "check_electricity_bill", "args": {}}))]
    assert "1,842.50" in m.resume().reply
    m.conn.close()


def test_mock_never_touches_the_allowance(tmp_path, db, monkeypatch):
    f = tmp_path / "never.db"
    monkeypatch.setenv("SERVICEMATE_USAGE_DB", str(f))
    m = chat(tmp_path, db, get_provider("mock"))
    m.handle("What is my bill?")
    m.conn.close()
    assert not f.exists()


def test_source_has_no_key_and_only_one_place_calls_a_hosted_model():
    root = Path(__file__).resolve().parent.parent
    py = [f for f in root.rglob("*.py") if not {"venv", ".venv"} & set(f.parts) and f.parent.name != "tests"]
    assert [f.name for f in py if "chat.completions.create" in f.read_text(encoding="utf-8")] == ["llm.py"]
    assert not [f for f in py if "gsk_x" in f.read_text(encoding="utf-8")]


def test_rejected_output_is_checked_by_us_instead_of_paying_for_a_second_request(tmp_path, db, server, monkeypatch):
    """Groq sometimes rejects strict JSON and returns it as failed_generation. Our own validation decides; one request instead of two."""
    monkeypatch.setattr(llm, "TOKENS_PER_MINUTE", 10**9)     # pacing is tested elsewhere
    raw = json.dumps({"requests": [nulls(intent="bill_enquiry")]})
    server.script = [err(400, "Generated JSON does not match the expected schema", "json_validate_failed", raw), ok(json.dumps({"thought": "x", "action": "check_electricity_bill", "args": {}}))]
    m = chat(tmp_path, db, groq(tmp_path, server))
    r = m.handle("What is my bill?")
    assert "1,842.50" in r.reply and len(server.seen) == 2 == m.p.tracker.used
    assert [x["status"] for x in m.p.tracker.rows()] == ["SCHEMA_REJECTED", "OK"]
    server.script = [err(400, "x", "json_validate_failed", '{"requests": "nonsense"}'), ok(raw)]      # unusable: the normal recovery ladder asks once more
    assert m.handle("What is my bill?").understanding.source == "reprompt"
    m.conn.close()
