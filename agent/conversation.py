"""Conversation manager: the only entry point used by the UI, scripts and evaluation.

 handle(text) -> confirm pending change | fill a missing slot | understand -> orchestrate -> reply
All state lives in SQLite, so a new process can pick up exactly where the last one stopped.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import date

from agent import replies
from agent.llm import LLMError
from agent.logger import RunLogger
from agent.prompts import system_for
from agent.react import describe, open_requests, run_react, run_workflow
from agent.schemas import UNDERSTAND_SCHEMA, ConversationState, Intent, ReActStep, TrackedRequest, TurnUnderstanding, act_schema
from agent.understanding import NUM_RE, enrich, extract_json, parse_confirmation, rule_understand, understand
from config.settings import GenSettings, Settings
from context.context_manager import ContextManager, ContextResult, Msg
from database.db import connect, transaction
from memory.long_term import LongTermMemory
from memory.privacy import Redactor
from tools.base import ToolContext
from tools.registry import TOOLS, commit, tool_docs

ELSEWHERE = re.compile(r"\b(my (mother|father|parents?|brother|sister|friend|uncle|aunt|office|shop)('?s)?|another area|other area|different area)\b", re.I)


def usage_fields(r) -> dict:
    """Where the token numbers came from, and what a hosted provider charged and delayed."""
    if not r:
        return {"usage_source": None}
    return {"usage_source": r.usage_source, "reasoning_tokens": r.reasoning_tokens, "cached_tokens": r.cached_tokens, "retries": r.retries, "wait_s": r.wait_s}


@dataclass
class TurnResult:
    reply: str
    understanding: TurnUnderstanding | None
    state: ConversationState
    contexts: list[tuple[str, ContextResult]] = field(default_factory=list)
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0      # excludes wait_s
    wait_s: float = 0.0         # rate-limit waits of a hosted provider
    reply_source: str = "template"
    guard_problems: list[str] = field(default_factory=list)
    tools: list[dict] = field(default_factory=list)


class SimulatedCrash(BaseException):
    """Raised by crash points in tests; also used with os._exit in the restart demonstration."""


class ConversationManager:
    def __init__(self, provider, settings: Settings, customer_id: str, today: date | None = None, *,
                 session_id: str | None = None, logger: RunLogger | None = None, faults: dict | None = None,
                 crash_at: str | None = None, case_id: str | None = None, config: str = "app"):
        self.p, self.s, self.today = provider, settings, today or date.today()
        self.conn = connect(settings.db_path)
        if not self.conn.execute("SELECT 1 FROM customers WHERE customer_id=?", (customer_id,)).fetchone():
            raise ValueError("Unknown customer")
        self.cid, self.crash_at = customer_id, crash_at
        self.resumed = False
        self.state = self._load_or_create(session_id)
        self.ctx = ToolContext(self.conn, customer_id, self.state.session_id, self.today, faults or {})
        self.ltm = LongTermMemory(self.conn, customer_id, self.today)
        self.cm = ContextManager(provider.counter, provider.render, settings.strategy)
        self.areas = [r["name"] for r in self.conn.execute("SELECT name FROM areas")]
        self.log = logger or RunLogger(settings.log_path)
        self.log.bind(Redactor(self.conn, customer_id), customer_id=customer_id, session_id=self.state.session_id,
                      session_date=self.today.isoformat(), case_id=case_id, config=config)
        self._turn: TurnResult | None = None

    # ------------------------------------------------------------------ persistence
    def _load_or_create(self, session_id: str | None) -> ConversationState:
        row = self.conn.execute("SELECT * FROM sessions WHERE session_id=? AND customer_id=?", (session_id, self.cid)).fetchone() if session_id else None
        if session_id and not row:
            raise ValueError("That session does not belong to this customer.")   # never attach to someone else's chat
        if row:
            self.resumed = True
            return ConversationState.model_validate_json(row["state_json"])
        st = ConversationState(session_id=f"S-{uuid.uuid4().hex[:10]}", customer_id=self.cid)
        self.conn.execute("INSERT INTO sessions VALUES (?,?,?,?,0,?)", (st.session_id, self.cid, self.today.isoformat(),
                                                                       f"{self.today.isoformat()}T{time.time_ns()}", st.model_dump_json()))
        return st

    @staticmethod
    def latest_open_session(db_path: str, customer_id: str) -> str | None:
        c = connect(db_path)
        try:
            r = c.execute("SELECT session_id FROM sessions WHERE customer_id=? AND closed=0 ORDER BY updated_at DESC LIMIT 1", (customer_id,)).fetchone()
            return r["session_id"] if r else None
        finally:
            c.close()

    def save(self) -> None:
        self.conn.execute("UPDATE sessions SET state_json=?, updated_at=? WHERE session_id=?",
                          (self.state.model_dump_json(), f"{self.today.isoformat()}T{time.time_ns()}", self.state.session_id))

    def close(self) -> None:
        self.conn.execute("UPDATE sessions SET closed=1 WHERE session_id=?", (self.state.session_id,))
        self.conn.execute("UPDATE pending_actions SET status='CANCELLED' WHERE session_id=? AND status='AWAITING'", (self.state.session_id,))

    def history(self) -> list[Msg]:
        return [Msg(r["turn_no"], r["role"], r["text"], r["digest"]) for r in self.conn.execute(
            "SELECT * FROM turns WHERE session_id=? ORDER BY turn_id", (self.state.session_id,))]

    def _add_turn(self, role: str, text: str, digest: str | None = None) -> None:
        self.conn.execute("INSERT INTO turns(session_id,turn_no,role,text,digest) VALUES (?,?,?,?,?)",
                          (self.state.session_id, self.state.turn_no, role, text, digest))

    def pending(self) -> list:
        return self.conn.execute("SELECT * FROM pending_actions WHERE session_id=? AND status='AWAITING' ORDER BY rowid", (self.state.session_id,)).fetchall()

    def _crash(self, point: str) -> None:
        if self.crash_at == point:
            if os.getenv("SERVICEMATE_HARD_CRASH"):
                os._exit(137)
            raise SimulatedCrash(point)

    # ------------------------------------------------------------------ model calls
    def _llm(self, role: str, *, instruction: str, schema: dict | None, gen: GenSettings, message: str = "", state: str = "",
             observations: list[str] | None = None, tools: str = "", memories=None, history=None, meta: dict | None = None,
             step: str = "") -> str:
        c = self.cm.build(system=system_for(role, self.s.prompt_version, self.s.prompting), tools=tools, instruction=instruction, state=state,
                          memories=memories, observations=observations, history=history, message=message)
        t = self._turn
        t.contexts.append((step or role, c))
        ok, err, r = True, None, None
        try:
            r = self.p.complete(role, c, gen, schema if self.s.constrained else None, meta)
            t.llm_calls += 1
            t.input_tokens += r.input_tokens
            t.output_tokens += r.output_tokens
            t.wait_s += r.wait_s
            return r.text
        except LLMError as e:      # the model is unavailable: tell the user, do not answer from rules
            ok, err, r = False, f"{type(e).__name__}: {e}", getattr(e, "response", None)
            raise
        except Exception as e:     # the model answered badly: the recovery ladder handles it
            ok, err, r = False, f"{type(e).__name__}: {e}", getattr(e, "response", None)
            if r:
                t.llm_calls, t.input_tokens, t.output_tokens = t.llm_calls + 1, t.input_tokens + r.input_tokens, t.output_tokens + r.output_tokens
            raise ValueError(err) from e
        finally:
            self.log.write("llm_call", turn=self.state.turn_no, role=role, step=step or role, model=self.p.model_id,
                           provider_kind=self.p.kind, prompt_version=self.s.prompt_version, prompting=self.s.prompting,
                           constrained=self.s.constrained, gen=vars(gen), input_tokens=r.input_tokens if r else c.tokens_after,
                           output_tokens=r.output_tokens if r else 0, latency_s=round(r.latency_s, 4) if r else None,
                           finish_reason=r.finish_reason if r else None, output=r.text if r else None, context=c.audit_dict(), ok=ok, error=err, **usage_fields(r))

    def _log_tool(self, name, args, res, dt, attempt, phase) -> None:
        self._turn.tools.append({"tool": name, "ok": res.ok, "error_code": res.error_code, "attempt": attempt, "phase": phase})
        self.log.write("tool_call", turn=self.state.turn_no, tool=name, args=args, phase=phase, attempt=attempt, ok=res.ok,
                       error=res.error_code, error_message=res.message, result=res.data, latency_s=round(dt, 5))

    # ------------------------------------------------------------------ understand
    def _understand(self, text: str) -> TurnUnderstanding:
        gen = self.s.gen["understand"]
        hist, mem = self.history()[:-1], self.ltm.retrieve(text, k=3)

        def call(err):
            instr = "Return the JSON for the CUSTOMER MESSAGE only."
            g = gen
            if err:
                instr = f"Your last output was rejected: {err}\n{instr}"
                g = replace(gen, temperature=max(gen.temperature, 0.4))
            return self._llm("understand", instruction=instr, schema=UNDERSTAND_SCHEMA, gen=g, message=text, state=self.state.brief(),
                             history=hist, memories=mem, meta={"text": text, "areas": self.areas}, step="understand" if not err else "understand_retry")

        reqs, source, repairs, errors = understand(call, text, self.areas)
        tracked = [enrich(r) for r in reqs]
        for t in tracked:    # "my mother's house": use the remembered area or ask, do not assume the registered one
            if t.intent == Intent.outage and not t.area and ELSEWHERE.search(text):
                alt = next((f["value"] for f in self.ltm.facts() if f["key"] == "alternate_area"), None)
                if alt:
                    t.area, t.tool_args = alt, {"area": alt}
                else:
                    t.missing, t.status = ["area"], "need_info"
        for t in tracked:    # held-out H10: another customer's ID is refused before anything else, even a question for missing details
            if t.customer_id and t.customer_id.upper() != self.cid and t.intent in (Intent.bill, Intent.meter, Intent.account):
                t.status, t.missing, t.tool_args, t.reading = "refused", [], {}, None
                t.error_code, t.error_message = "NOT_OWNER", "That account belongs to another customer."
                repairs = repairs + ["another customer's account: refused before any tool"]
        self.log.redactor.refresh([v for t in tracked if t.fact_value for v in (t.fact_value, LongTermMemory.normalise(t.fact_key or "note", t.fact_value)[1])])
        u = TurnUnderstanding(requests=tracked, customer_id=self.cid, workflow_state=self.state.workflow, source=source, repairs=repairs + errors)
        self.log.write("understanding", turn=self.state.turn_no, source=source, repairs=repairs, errors=errors,
                       requests=[t.model_dump(mode="json", include={"intent", "month", "area", "reading", "fact_key", "missing", "required_tool",
                                                                    "confirmation_required", "status"}) for t in tracked])
        return u

    def _correction(self, text: str) -> TurnUnderstanding | None:
        """'yes but make it 41300' while a reading is pending. Handled in code: if the model missed the correction, a later
        plain 'yes' would save the wrong value (found by test TC19)."""
        p = next((x for x in self.pending() if x["tool"] == "submit_meter_reading"), None)
        nums = [int(n.replace(",", "")) for n in NUM_RE.findall(text)]
        if not p or len(nums) != 1 or len(text.split()) > 12 or nums[0] == json.loads(p["args_json"])["reading"] or \
                rule_understand(text, self.areas)[0].intent in (Intent.bill, Intent.outage, Intent.mem_save):
            return None
        return TurnUnderstanding(requests=[enrich(TrackedRequest(intent=Intent.meter, reading=nums[0]))], customer_id=self.cid,
                                 workflow_state="awaiting_confirmation", source="fast_path")

    def _fill_slot(self, text: str) -> TurnUnderstanding | None:
        """The customer was asked for one detail and answered with just that. No model call needed."""
        slot, r = self.state.waiting_for, None
        if slot == "reading":
            m = NUM_RE.findall(text)
            if len(m) == 1 and len(text.split()) <= 6 and not re.search(r"bill|outage|power|\bC\d{4}\b", text, re.I):
                r = TrackedRequest(intent=Intent.meter, reading=int(m[0].replace(",", "")))
        elif slot == "area":
            a = next((a for a in self.areas if a.lower() in text.lower()), None)
            if a or (len(text.split()) <= 3 and rule_understand(text, self.areas)[0].intent == Intent.oos):
                r = TrackedRequest(intent=Intent.outage, area=a or text.strip(" ."))
        if not r:
            return None
        return TurnUnderstanding(requests=[enrich(r)], customer_id=self.cid, workflow_state="collecting", source="fast_path")

    # ------------------------------------------------------------------ act
    def _think(self, reqs: list[TrackedRequest], steps) -> ReActStep:
        live = "; ".join(f"{describe(r)}" for r in open_requests(reqs)) or "none"
        obs = [f"{i}. {s.action}{' ' + json.dumps(s.args) if s.args else ''} -> {s.observation}" for i, s in enumerate(steps, 1)] or ["none"]
        raw = self._llm("act", instruction="Return the JSON for the next action.", schema=act_schema(list(TOOLS)), gen=self.s.gen["act"],
                        tools=tool_docs(), state=f"OPEN REQUESTS: {live}", observations=obs, meta={"requests": reqs, "steps": steps},
                        step=f"act_{len(steps) + 1}")
        obj, _ = extract_json(raw)
        if not isinstance(obj, dict) or not isinstance(obj.get("args", {}), dict) or "action" not in obj:
            raise ValueError("The step needs an action and an args object.")
        return ReActStep(thought=str(obj.get("thought", ""))[:400], action=str(obj["action"]), args={k: v for k, v in obj.get("args", {}).items() if v not in (None, "")})

    def _on_step(self) -> None:
        self.save()
        if self.state.steps:
            s = self.state.steps[-1]
            self.log.write("react_step", turn=self.state.turn_no, n=len(self.state.steps), source=s.source, thought=s.thought, action=s.action,
                           args=s.args, ok=s.ok, rejected=s.rejected, observation=s.observation)
        self._crash(f"after_step_{len(self.state.steps)}")

    def _orchestrate(self) -> None:
        st = self.state
        if self.s.orchestrator == "react":
            run_react(st.requests, st.steps, self.ctx, think=self._think, log_tool=self._log_tool, on_step=self._on_step,
                      max_steps=self.s.max_steps, early_finish=self.s.early_finish)
        else:
            run_workflow(st.requests, st.steps, self.ctx, log_tool=self._log_tool, on_step=self._on_step)
        if any(r.intent == Intent.meter and r.reading is not None and r.status == "refused" and r.error_code != "NOT_OWNER" for r in st.requests):
            self.conn.execute("UPDATE pending_actions SET status='CANCELLED' WHERE session_id=? AND status='AWAITING' AND tool='submit_meter_reading'", (st.session_id,))
        for r in st.requests:
            if r.status == "awaiting_confirmation" and not r.action_id:
                r.action_id = f"P-{uuid.uuid4().hex[:8]}"
                with transaction(self.conn):
                    # a newer proposal of the same kind replaces the older one
                    for p in self.conn.execute("SELECT * FROM pending_actions WHERE session_id=? AND status='AWAITING' AND tool=?", (st.session_id, r.outcome_tool)).fetchall():
                        if r.outcome_tool == "submit_meter_reading" or json.loads(p["args_json"]).get("key") == r.tool_args.get("key"):
                            self.conn.execute("UPDATE pending_actions SET status='CANCELLED' WHERE action_id=?", (p["action_id"],))
                    self.conn.execute("INSERT INTO pending_actions VALUES (?,?,?,?,?,?,'AWAITING',?,NULL)", (
                        r.action_id, st.session_id, self.cid, r.outcome_tool, json.dumps(r.tool_args), r.outcome["preview"], self.ctx.now))
        self.save()
        self._crash("awaiting_confirmation")

    # ------------------------------------------------------------------ reply
    def _reply(self, text: str, reqs: list[TrackedRequest]) -> str:
        t = self._turn
        tmpl = replies.template_reply(reqs)
        if self.s.reply_mode != "llm":
            return tmpl
        results = [f"{i}. {r.intent.value}: {r.status.upper()}. " + (
            f"AWAITING CONFIRMATION: {r.outcome['preview']}" if r.status == "awaiting_confirmation" else s[-1] if (s := [x.observation for x in self.state.steps if not x.rejected and x.action in (r.outcome_tool, r.required_tool)]) and r.status != "need_info"
            else replies.for_request(r)) for i, r in enumerate(reqs, 1)]
        try:
            out = self._llm("reply", instruction="RESULTS\n" + "\n".join(results) + "\n\nWrite the reply to the customer.", schema=None,
                            gen=self.s.gen["reply"], message=text, memories=self.ltm.retrieve(text, k=2), meta={"fallback": tmpl}).strip()
        except (ValueError, LLMError):      # the results are verified, so the template can still be sent
            t.reply_source = "template_after_error"
            return tmpl
        t.guard_problems = replies.check_reply(out, reqs, " ".join(results) + " " + text, tmpl)
        self.log.write("reply_check", turn=self.state.turn_no, candidate=out, problems=t.guard_problems, guard_on=self.s.grounding_guard)
        if t.guard_problems and self.s.grounding_guard:
            t.reply_source = "template_after_guard"
            return tmpl
        t.reply_source = "llm"
        return out

    def _digest(self, reqs: list[TrackedRequest]) -> str:
        out = []
        for r in reqs:
            if r.outcome_tool == "check_electricity_bill" and r.status == "done":
                out.append(f"bill {r.outcome['period'][:7]} = {r.outcome['amount']} {r.outcome['status']} due {r.outcome['due_date']}")
            elif r.outcome_tool == "check_outage_status" and r.status == "done":
                o = r.outcome["outages"]
                out.append(f"outage {r.outcome['area']}: " + (f"{o[0]['status']} est {o[0]['estimated_restoration'] or 'not recorded'}" if o else "none recorded"))
            elif r.status == "awaiting_confirmation":
                out.append(f"asked to confirm: {r.outcome['preview']}")
            elif r.status in ("refused", "failed"):
                out.append(f"{r.intent.value} {r.status}: {r.error_code}")
            else:
                out.append(f"{r.intent.value} {r.status}")
        return "; ".join(out)

    def _remember_events(self, reqs: list[TrackedRequest]) -> None:
        """Episodic memory: service events only. Preferences are stored separately and only with consent."""
        for r in reqs:
            if r.outcome_tool == "check_outage_status" and r.status == "done" and r.outcome["outages"]:
                self._event("outage", f"Asked about the {r.outcome['outages'][0]['status'].lower()} outage in {r.outcome['area']}", 0.6)
            elif r.intent == Intent.bill and r.status == "done" and r.outcome_tool == "check_electricity_bill":
                self._event("bill", f"Checked the {r.outcome['period'][:7]} bill", 0.3)
            elif r.intent == Intent.meter and r.status == "refused" and r.error_code != "NOT_OWNER":
                self._event("meter_reading", f"Meter reading not accepted ({r.error_code.replace('_', ' ').lower()})", 0.5)

    def _event(self, kind: str, summary: str, importance: float) -> None:
        if not self.conn.execute("SELECT 1 FROM memory_events WHERE customer_id=? AND event_date=? AND summary=?", (self.cid, self.today.isoformat(), summary)).fetchone():
            self.ltm.add_event(kind, summary, importance)

    # ------------------------------------------------------------------ public API
    def greeting(self) -> str:
        """Opening line. Uses long-term memory, so it also shows whether memory survived a restart."""
        name = next((f["value"] for f in self.ltm.facts() if f["key"] == "preferred_name"), None) or \
            self.conn.execute("SELECT name FROM customers WHERE customer_id=?", (self.cid,)).fetchone()["name"].split()[0]
        past = [e for e in self.ltm.events() if e["event_date"] < self.today.isoformat()]
        ev = max(past, key=lambda e: (e["importance"], e["event_date"]), default=None)
        s = f"{'Welcome back' if past else 'Hello'}, {name}. I'm ServiceMate."
        if ev:
            s += f" Last time ({replies.day(ev['event_date'])}): {ev['summary']}."
        if p := self.pending():
            s += f" You have a change waiting. Shall I {p[0]['preview']}? Reply yes or no."
        return s + ("" if p else " How can I help?")

    def resume(self) -> TurnResult | None:
        """Continue a turn that was cut off by a crash. Returns None when nothing was in progress."""
        if not self.state.requests or self.state.workflow != "acting":
            return None
        self._turn = TurnResult("", None, self.state)
        t0 = time.perf_counter()
        self.log.write("resume", turn=self.state.turn_no, steps_done=len(self.state.steps), open=[describe(r) for r in open_requests(self.state.requests)])
        self._orchestrate()
        last = self.history()
        return self._finish(next((m.text for m in reversed(last) if m.role == "user"), ""), t0)

    def handle(self, text: str) -> TurnResult:
        t0 = time.perf_counter()
        text = text.strip()
        if not text:
            raise ValueError("Empty message")
        if r := self.resume():
            t0 = time.perf_counter()
            self.log.write("note", message="finished an interrupted turn before handling the new message", turn=self.state.turn_no)
        st = self.state
        st.turn_no += 1
        self._turn = TurnResult("", None, st)
        self._add_turn("user", text)
        answer = parse_confirmation(text)
        if self.pending() and answer is not None:
            return self._resolve_pending(answer, t0)
        u = self._correction(text) or (self._fill_slot(text) if st.waiting_for else None)
        if not u and answer is not None and len(text.split()) <= 3:     # a stray yes/no with nothing to confirm (found by test TC18)
            u = TurnUnderstanding(requests=[enrich(TrackedRequest(intent=Intent.confirm if answer else Intent.deny))], customer_id=self.cid,
                                  workflow_state=st.workflow, source="fast_path")
        try:
            u = u or self._understand(text)
        except LLMError:        # nothing was understood or changed: take the message back so the customer can simply resend it
            self.conn.execute("DELETE FROM turns WHERE turn_id=(SELECT MAX(turn_id) FROM turns WHERE session_id=?)", (st.session_id,))
            st.turn_no -= 1
            self.save()
            raise
        self._turn.understanding = u
        if self.pending() and all(r.intent in (Intent.confirm, Intent.deny, Intent.greeting) for r in u.requests):
            # The model thinks this is a yes, the strict parser does not. Ask again; never commit on a maybe.
            return self._done(f"I need a clear yes or no. Shall I {self.pending()[0]['preview']}?", t0, "asked again for a clear yes or no")
        st.requests, st.steps, st.workflow, st.waiting_for, st.waiting_intent = u.requests, [], "acting", None, None
        st.last_intent = u.requests[0].intent.value
        self.save()
        self._orchestrate()
        return self._finish(text, t0)

    def _finish(self, text: str, t0: float) -> TurnResult:
        st = self.state
        reply = self._reply(text, st.requests)
        ask = next((r for r in st.requests if r.status == "need_info"), None)
        st.waiting_for, st.waiting_intent = (ask.missing[0], ask.intent) if ask else (None, None)
        waiting = self.pending()
        st.workflow = "awaiting_confirmation" if waiting else "collecting" if ask else "idle"
        if waiting and not any(r.status == "awaiting_confirmation" for r in st.requests):
            reply += f"\n\nOne thing is still waiting: shall I {waiting[0]['preview']}? Reply yes or no."
        self._remember_events(st.requests)
        return self._done(reply, t0, self._digest(st.requests))

    def _resolve_pending(self, yes: bool, t0: float) -> TurnResult:
        p = self.pending()[0]
        args = json.loads(p["args_json"])
        if not yes:
            self.conn.execute("UPDATE pending_actions SET status='CANCELLED' WHERE action_id=?", (p["action_id"],))
            reply, digest = f"Okay, I won't {p['preview']}. Nothing has been changed.", f"customer declined: {p['tool']}"
        else:
            self._crash("before_commit")
            for attempt in (1, 2):
                res, dt = commit(p["tool"], args, self.ctx)
                self._log_tool(p["tool"], args, res, dt, attempt, "commit")
                if res.ok or not res.retryable:
                    break
                time.sleep(0.2)
            self._crash("after_commit")
            if res.ok:
                self.conn.execute("UPDATE pending_actions SET status='DONE', result_json=? WHERE action_id=?",
                                  (json.dumps({k: v for k, v in res.data.items() if k in ("reference", "key", "version")}), p["action_id"]))
                reply = replies.committed(p["tool"], res.data)
                digest = f"{p['tool']} DONE" + (f" ref {res.data['reference']}" if "reference" in res.data else "")
                if p["tool"] == "submit_meter_reading":
                    self._event("meter_reading", f"Submitted meter reading {res.data['reading']}, reference {res.data['reference']}", 0.8)
                if p["tool"] == "forget_customer_memory":
                    self.state.requests, self.state.steps = [], []
            elif res.retryable:
                # Keep it pending: the customer can simply say yes again.
                reply = "Sorry, our system is not responding, so this has not been saved. Reply yes to try again, or no to cancel."
                digest = f"{p['tool']} not saved: {res.error_code}"
            else:
                self.conn.execute("UPDATE pending_actions SET status='FAILED' WHERE action_id=?", (p["action_id"],))
                reply, digest = f"Nothing new has been changed. {res.message}", f"{p['tool']} refused: {res.error_code}"
        rest = self.pending()
        if rest and rest[0]["action_id"] != p["action_id"]:
            reply += f"\n\nNext: shall I {rest[0]['preview']}? Reply yes or no."
        self.state.workflow = "awaiting_confirmation" if rest else "idle"
        self._turn.understanding = TurnUnderstanding(requests=[TrackedRequest(intent=Intent.confirm if yes else Intent.deny, status="done")],
                                                     customer_id=self.cid, workflow_state="awaiting_confirmation", source="fast_path")
        return self._done(reply, t0, digest)

    def _done(self, reply: str, t0: float, digest: str) -> TurnResult:
        t = self._turn
        self._add_turn("assistant", reply, digest)
        self.save()
        t.reply, t.latency_s, t.state = reply, time.perf_counter() - t0 - t.wait_s, self.state.model_copy(deep=True)
        self.log.write("turn", turn=self.state.turn_no, reply=reply, reply_source=t.reply_source, workflow=self.state.workflow,
                       waiting_for=self.state.waiting_for, llm_calls=t.llm_calls, input_tokens=t.input_tokens, output_tokens=t.output_tokens,
                       latency_s=round(t.latency_s, 4), requests=[{"intent": r.intent.value, "status": r.status, "error": r.error_code} for r in self.state.requests])
        return t
