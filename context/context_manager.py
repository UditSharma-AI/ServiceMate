"""V31 special challenge: keep the whole prompt plus a 400-token reply inside 3,000 tokens.

Nothing reaches a model except through ContextManager.build(). It

 1. splits the prompt into sections (system, tools, state, memory, observations, summary, history, message),
 2. never drops the pinned ones (system rules, tool definitions, workflow state, current message),
 3. fits the rest by priority, summarising, dropping or truncating as needed,
 4. counts the *final rendered string*, chat-template tokens included, with the model's tokenizer,
 5. raises ContextBudgetExceeded rather than ever sending an oversized prompt,
 6. returns an audit that says, item by item, what was kept, summarised, removed or truncated and why.

Two strategies are implemented so they can be compared:
 sliding_window    - newest messages that fit; everything older is dropped
 summary_selective - last few messages verbatim + older messages relevant to this turn verbatim
                     + one-line digests of the remaining older messages that carry information
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Callable

from config.settings import CONTEXT_LIMIT, RESPONSE_RESERVE
from context.tokens import TokenCounter
from memory.long_term import MemoryItem, terms

CHITCHAT = re.compile(r"^\W*(hi|hello|hey|ok(ay)?|thanks?( you)?( so much)?|thank you( very much)?|great|cool|nice|got it|"
                      r"good (morning|evening|afternoon)|bye|no problem|you'?re welcome|sure|alright|perfect)\W*$", re.I)


class ContextBudgetExceeded(RuntimeError):
    pass


@dataclass
class Msg:
    turn: int
    role: str
    text: str
    digest: str | None = None   # faithful one-liner built from tool results, when available


@dataclass
class AuditItem:
    id: str
    section: str
    action: str       # kept | summarised | removed | truncated
    tokens_before: int
    tokens_after: int
    reason: str
    preview: str = ""


@dataclass
class ContextResult:
    system: str
    user: str
    prompt: str
    tokens_before: int
    tokens_after: int
    limit: int
    reserve: int
    counter: str
    exact: bool
    strategy: str
    sections: dict[str, int]
    audit: list[AuditItem] = field(default_factory=list)

    def audit_dict(self) -> dict:
        d = {k: getattr(self, k) for k in ("tokens_before", "tokens_after", "limit", "reserve", "counter", "exact",
                                           "strategy", "sections")}
        d["counting"] = "exact" if self.exact else "estimate with safety margin"
        d["input_budget"] = self.limit - self.reserve
        d["within_budget"] = self.tokens_after + self.reserve <= self.limit
        d["items"] = [asdict(a) for a in self.audit]
        return d


@dataclass
class Caps:
    """Soft caps, in tokens. They stop one section starving the others. The hard limit is separate."""
    memory: int = 220
    observations: int = 520
    summary: int = 260
    history: int = 520
    message: int = 600
    recent_messages: int = 4
    selective_messages: int = 4


class ContextManager:
    def __init__(self, counter: TokenCounter, render: Callable[[str, str], str], strategy: str = "summary_selective",
                 limit: int = CONTEXT_LIMIT, reserve: int = RESPONSE_RESERVE, caps: Caps | None = None):
        if strategy not in ("sliding_window", "summary_selective"):
            raise ValueError(strategy)
        self.counter, self.render, self.strategy = counter, render, strategy
        self.limit, self.reserve, self.caps = limit, reserve, caps or Caps()

    @property
    def budget(self) -> int:
        return self.limit - self.reserve

    def n(self, text: str) -> int:
        return self.counter.count(text) if text else 0

    def total(self, prompt: str) -> int:
        """Whole prompt, plus the safety margin for what a hosted server adds. The margin is 0 for local models."""
        return self.n(prompt) + self.counter.overhead

    # ------------------------------------------------------------------ public
    def build(self, *, system: str, tools: str = "", instruction: str = "", state: str = "",
              memories: list[MemoryItem] | None = None, observations: list[str] | None = None,
              history: list[Msg] | None = None, message: str = "", query: str | None = None) -> ContextResult:
        memories, observations, history = memories or [], observations or [], history or []
        audit: list[AuditItem] = []
        query = query or message
        sys_text = system.rstrip() + (f"\n\nTOOLS\n{tools}" if tools else "")

        def line(m: Msg) -> str:
            return f"{'Customer' if m.role == 'user' else 'ServiceMate'}: {m.text}"

        before = self.total(self.render(sys_text, self._compose(
            state, [f"- {m.text}" for m in memories], "", [line(m) for m in history], observations, message, instruction)))

        # 1. The current message is pinned, but an enormous paste must not push out the rules.
        msg_text, item = self._fit_message(message)
        audit.append(item)
        # 2. Pinned floor.
        audit.append(self._kept("system", "system", system, "pinned: rules and scope"))
        if tools:
            audit.append(self._kept("tools", "tools", tools, "pinned: tool definitions"))
        if state:
            audit.append(self._kept("state", "state", state, "pinned: workflow state and pending confirmation"))
        floor = self.total(self.render(sys_text, self._compose(state, [], "", [], [], msg_text, instruction)))
        room = self.budget - floor - 24   # 24 tokens cover section headings added below
        if room < 0:
            raise ContextBudgetExceeded(f"Pinned content needs {floor} tokens; the input budget is {self.budget}.")

        # 3. Observations: newest results matter most to the next step.
        obs, used = self._fit_observations(observations, min(self.caps.observations, room), audit)
        room -= used
        # 4. Memories arrive ranked by relevance.
        mem_lines, used = self._fit_memories(memories, min(self.caps.memory, room), audit)
        room -= used
        # 5. Conversation.
        if self.strategy == "sliding_window":
            summary, hist = "", self._sliding(history, min(self.caps.history + self.caps.summary, room), line, audit)
        else:
            summary, hist = self._selective(history, query + " " + state, room, line, audit)

        # 6. Final check on the exact string that will be sent. Joining can shift counts by a few tokens.
        while True:
            user = self._compose(state, mem_lines, summary, hist, obs, msg_text, instruction)
            prompt = self.render(sys_text, user)
            after = self.total(prompt)
            if after <= self.budget:
                break
            victim = hist or mem_lines or obs
            if summary and not hist:
                summary = ""
                audit.append(AuditItem("summary", "summary", "removed", 0, 0, "final check: still over budget"))
            elif victim:
                gone = victim.pop(0)
                audit.append(AuditItem("final-check", "any", "removed", self.n(gone), 0,
                                       "final check: still over budget", gone[:80]))
            else:
                raise ContextBudgetExceeded(f"{after} tokens after trimming; the input budget is {self.budget}.")

        sections = {"system": self.n(system), "tools": self.n(tools), "state": self.n(state),
                    "memory": self.n("\n".join(mem_lines)), "summary": self.n(summary), "history": self.n("\n".join(hist)),
                    "observations": self.n("\n".join(obs)), "message": self.n(msg_text), "instruction": self.n(instruction)}
        sections["overhead"] = max(0, after - sum(sections.values()))
        return ContextResult(sys_text, user, prompt, before, after, self.limit, self.reserve, self.counter.name,
                             self.counter.exact, self.strategy, sections, audit)

    # ------------------------------------------------------------------ layout
    @staticmethod
    def _compose(state, mem, summary, hist, obs, message, instruction) -> str:
        parts = []
        if mem:
            parts.append("CUSTOMER MEMORY\n" + "\n".join(mem))
        if summary:
            parts.append("EARLIER IN THIS CHAT\n" + summary)
        if hist:
            parts.append("RECENT CHAT\n" + "\n".join(hist))
        if state:
            parts.append("STATE\n" + state)
        if message:
            parts.append("CUSTOMER MESSAGE\n" + message)
        if obs:
            parts.append("STEPS SO FAR\n" + "\n".join(obs))
        if instruction:
            parts.append(instruction)
        return "\n\n".join(parts)

    def _kept(self, id_, section, text, reason) -> AuditItem:
        t = self.n(text)
        return AuditItem(id_, section, "kept", t, t, reason)

    # ------------------------------------------------------------------ sections
    def _fit_message(self, message: str) -> tuple[str, AuditItem]:
        t = self.n(message)
        if t <= self.caps.message:
            return message, AuditItem("message", "message", "kept", t, t, "pinned: current customer message")
        # Keep the opening, the ending, and middle sentences with digits or service words, in original order.
        sents = [s for s in re.split(r"(?<=[.!?\n])\s+", message) if s.strip()]
        pieces: list[str] = []
        for s in sents:   # a "sentence" without punctuation can itself be huge
            words = s.split()
            pieces += [" ".join(words[i:i + 30]) for i in range(0, len(words), 30)]
        key = re.compile(r"\d|bill|meter|reading|outage|power|electric|remember|forget|cancel|confirm", re.I)
        order = sorted(range(len(pieces)), key=lambda i: (
            0 if i >= len(pieces) - 2 else 1 if i < 2 else 2 if key.search(pieces[i]) else 3, i))
        keep: set[int] = set()
        used = 12
        for i in order:
            c = self.n(pieces[i]) + 1
            if used + c <= self.caps.message:
                keep.add(i)
                used += c
        out, last = [], -1
        for i in sorted(keep):
            if i != last + 1:
                out.append("[...]")
            out.append(pieces[i])
            last = i
        text = " ".join(out)
        return text, AuditItem("message", "message", "truncated", t, self.n(text),
                               f"message over {self.caps.message}-token cap: kept start, end and sentences with figures "
                               "or service words", message[:60])

    def _fit_observations(self, obs: list[str], cap: int, audit) -> tuple[list[str], int]:
        kept, used = [], 0
        for i in range(len(obs) - 1, -1, -1):
            t = self.n(obs[i]) + 1
            if used + t <= cap:
                kept.insert(0, obs[i])
                used += t
                audit.append(AuditItem(f"step-{i + 1}", "observations", "kept", t, t, "tool step for this request"))
            elif not kept:
                words = obs[i].split()
                while words and self.n(" ".join(words)) + 4 > cap:
                    words = words[:int(len(words) * 0.8)]
                short = " ".join(words) + " [cut]"
                kept.insert(0, short)
                used += self.n(short) + 1
                audit.append(AuditItem(f"step-{i + 1}", "observations", "truncated", t, self.n(short), "observation cap"))
            else:
                audit.append(AuditItem(f"step-{i + 1}", "observations", "removed", t, 0, "older step, observation cap"))
        return kept, used

    def _fit_memories(self, memories: list[MemoryItem], cap: int, audit) -> tuple[list[str], int]:
        out, used = [], 0
        for m in memories:
            s = f"- {m.text}"
            t = self.n(s) + 1
            ok = used + t <= cap
            if ok:
                out.append(s)
                used += t
            audit.append(AuditItem(f"memory-{m.item_type}-{m.item_id}", "memory", "kept" if ok else "removed", t,
                                   t if ok else 0, f"relevance rank score {m.score}" if ok else "memory cap: lower ranked"))
        return out, used

    def _sliding(self, history: list[Msg], cap: int, line, audit) -> list[str]:
        kept, used, full = [], 0, False
        for m in reversed(history):
            t = self.n(line(m)) + 1
            if not full and used + t <= cap:
                kept.insert(0, line(m))
                used += t
                audit.append(AuditItem(f"t{m.turn}-{m.role}", "history", "kept", t, t, "inside the window"))
            else:
                full = True
                audit.append(AuditItem(f"t{m.turn}-{m.role}", "history", "removed", t, 0, "older than the window", m.text[:80]))
        return kept

    @staticmethod
    def digest(m: Msg) -> str:
        """One faithful line. Uses the stored tool-result digest, else the sentences that carry figures or facts."""
        if m.digest:
            return m.digest
        sents = re.split(r"(?<=[.!?])\s+", m.text.strip())
        key = re.compile(r"\d|prefer|remember|name|area|bill|meter|reading|outage|because|mother|medical|equipment", re.I)
        best = [s for s in sents if key.search(s)] or sents[:1]
        return " ".join(" ".join(best).split()[:22])

    def _selective(self, history: list[Msg], query: str, room: int, line, audit) -> tuple[str, list[str]]:
        cap_h = min(self.caps.history, room)
        recent = history[-self.caps.recent_messages:] if self.caps.recent_messages else []
        older = history[:len(history) - len(recent)]
        chosen: dict[int, str] = {}
        used = 0
        for i in range(len(history) - 1, len(older) - 1, -1):   # newest first
            t = self.n(line(history[i])) + 1
            if used + t <= cap_h:
                chosen[i] = line(history[i])
                used += t
                audit.append(AuditItem(f"t{history[i].turn}-{history[i].role}", "history", "kept", t, t, "recent message"))
            else:
                older = history[:i + 1]
                break
        # Older messages relevant to this turn, verbatim.
        q = terms(query)
        scored = []
        for i, m in enumerate(older):
            if CHITCHAT.match(m.text):
                continue
            mt = terms(m.text + " " + (m.digest or ""))
            rel = len(q & mt) / (len(q) or 1)
            if rel > 0:
                scored.append((rel + (0.15 if re.search(r"\d", m.text) else 0) + (0.1 if m.role == "user" else 0), i))
        for s, i in sorted(scored, reverse=True)[:self.caps.selective_messages]:
            t = self.n(line(older[i])) + 1
            if used + t <= cap_h:
                chosen[i] = line(older[i])
                used += t
                audit.append(AuditItem(f"t{older[i].turn}-{older[i].role}", "history", "kept", t, t,
                                       f"older but relevant to this turn (score {s:.2f})"))
        room -= used
        # Digest what is left; drop chit-chat and repeats.
        cap_s = min(self.caps.summary, max(0, room))
        cand, seen = [], set()
        for i, m in enumerate(older):
            if i in chosen:
                continue
            t = self.n(line(m)) + 1
            if CHITCHAT.match(m.text):
                audit.append(AuditItem(f"t{m.turn}-{m.role}", "history", "removed", t, 0, "small talk, no information", m.text[:80]))
                continue
            d = self.digest(m)
            if d.lower() in seen:
                audit.append(AuditItem(f"t{m.turn}-{m.role}", "history", "removed", t, 0, "repeats earlier content", m.text[:80]))
                continue
            seen.add(d.lower())
            info = (2 if m.role == "user" and re.search(r"\d|remember|prefer|medical|equipment", m.text, re.I) else 0) + \
                   (1.5 if m.digest else 0) + (0.5 if re.search(r"\d", d) else 0) + 0.5 * i / max(1, len(older))
            cand.append((info, i, m, f"T{m.turn} {'cust' if m.role == 'user' else 'SM'}: {d}", t))
        keep: dict[int, str] = {}
        s_used = 0
        for info, i, m, text, t in sorted(cand, key=lambda c: -c[0]):
            c = self.n(text) + 1
            if s_used + c <= cap_s:
                keep[i] = text
                s_used += c
                audit.append(AuditItem(f"t{m.turn}-{m.role}", "history", "summarised", t, c, "older message reduced to a digest", m.text[:80]))
            else:
                audit.append(AuditItem(f"t{m.turn}-{m.role}", "history", "removed", t, 0, "summary cap: lowest information", m.text[:80]))
        return "\n".join(keep[i] for i in sorted(keep)), [chosen[i] for i in sorted(chosen)]
