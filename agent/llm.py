"""LLM adapters. All of them take a prompt that ContextManager has already fitted to the budget.

 GroqProvider     - the production model: GPT-OSS 20B on Groq's free plan, limited by agent/usage.py
 LlamaCppProvider - optional local models for the historical experiments (llama.cpp on CPU, exact token counts)
 MockProvider     - rule-based stand-in for automated tests. Logged as kind=mock; never used for results.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from agent.usage import AllowanceError, UsageTracker
from config.settings import CONTEXT_LIMIT, RESPONSE_RESERVE, ROOT, GenSettings
from context.context_manager import ContextResult
from context.tokens import ConservativeCounter, LlamaCounter, TiktokenCounter, TokenCounter


class LLMError(RuntimeError):
    """The model cannot be used: not installed, not configured, unreachable, or out of quota. Shown to the user, never hidden."""


class LLMOutputError(ValueError):
    """The model answered, but unusably. Handled by the same recovery ladder as invalid JSON."""


def require_context(ctx) -> None:
    """No call without V31: every adapter refuses a prompt that ContextManager did not build and fit."""
    if not isinstance(ctx, ContextResult):
        raise LLMError("Refusing to call the model: the prompt was not built by ContextManager.")
    if ctx.tokens_after + ctx.reserve > ctx.limit:
        raise LLMError(f"Refusing to send {ctx.tokens_after} tokens: over the input budget of {ctx.limit - ctx.reserve}.")


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    latency_s: float            # the successful request only
    finish_reason: str
    usage_source: str = "engine"   # engine | server | estimate
    reasoning_tokens: int = 0   # part of output_tokens
    cached_tokens: int = 0      # part of input_tokens
    retries: int = 0
    wait_s: float = 0.0         # time spent waiting for rate limits, not part of latency_s


def chatml(system: str, user: str, suffix: str = "") -> str:
    return (f"<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n"
            f"<|im_start|>assistant\n{suffix}")


NO_LLAMA = ("Local models need the optional package llama-cpp-python. Install it with: pip install -r requirements-local.txt "
            "(see docs/SETUP_WINDOWS.md or docs/SETUP_PRAYOGSHALA.md). The main application does not need it: set SERVICEMATE_PROVIDER=groq or mock in .env.")


class LlamaCppProvider:
    kind = "local"
    supports_grammar = True

    def __init__(self, name: str, file: str, sha256: str, suffix: str, quant: str, source: str, threads: int | None = None):
        try:
            from llama_cpp import Llama, __version__
        except ImportError as e:
            raise LLMError(NO_LLAMA) from e
        path = Path(os.getenv("SERVICEMATE_MODELS", ROOT / "models")) / file
        if not path.exists():
            raise LLMError(f"Model file {file} is not in {path.parent}. Run: python scripts/download_models.py")
        self._Llama, self.path, self.suffix = Llama, path, suffix
        self.threads = threads or int(os.getenv("SERVICEMATE_THREADS", os.cpu_count() or 2))
        self.model_id, self.sha256 = name, sha256
        self.info = {"model": name, "kind": self.kind, "file": file, "sha256": sha256, "quantization": quant, "source": source,
                     "framework": f"llama-cpp-python {__version__}", "n_ctx": CONTEXT_LIMIT, "threads": self.threads,
                     "batch_size": 512, "concurrency": 1}
        self._slots: dict[str, object] = {}
        self.counter: TokenCounter = LlamaCounter(self._slot("understand"), name)
        self._grammars: dict[str, object] = {}

    def verify(self) -> bool:
        h = hashlib.sha256()
        with open(self.path, "rb") as f:
            while b := f.read(1 << 22):
                h.update(b)
        return h.hexdigest() == self.sha256

    def _slot(self, role: str):
        """One KV cache per role, so the fixed prompt prefix of each role is evaluated once, as a server slot would.
        The context is created at the assignment limit, so llama.cpp itself is a second line of defence."""
        if role not in self._slots:
            self._slots[role] = self._Llama(str(self.path), n_ctx=CONTEXT_LIMIT, n_batch=512, n_threads=self.threads,
                                            n_threads_batch=self.threads, verbose=False)
        return self._slots[role]

    def reset_cache(self) -> None:
        for s in self._slots.values():
            s.reset()

    def render(self, system: str, user: str) -> str:
        return chatml(system, user, self.suffix)

    def complete(self, role: str, ctx, gen: GenSettings, schema: dict | None = None, meta: dict | None = None) -> LLMResponse:
        from llama_cpp import LlamaGrammar
        require_context(ctx)
        grammar = None
        if schema:
            key = json.dumps(schema, sort_keys=True)
            grammar = self._grammars.setdefault(key, LlamaGrammar.from_json_schema(key, verbose=False))
        llm = self._slot(role)
        ids = llm.tokenize(ctx.prompt.encode("utf-8"), add_bos=False, special=True)
        if len(ids) + min(gen.max_tokens, RESPONSE_RESERVE) > CONTEXT_LIMIT:
            raise LLMError(f"Refusing to send {len(ids)} tokens.")
        t0 = time.perf_counter()
        try:
            out = llm.create_completion(ids, max_tokens=min(gen.max_tokens, RESPONSE_RESERVE), temperature=gen.temperature,
                                        top_p=gen.top_p, seed=gen.seed, stop=["<|im_end|>", "<|im_start|>"], grammar=grammar)
        except Exception as e:  # llama.cpp raises plain RuntimeError/ValueError
            raise LLMError(str(e)) from e
        c = out["choices"][0]
        return LLMResponse(c["text"], out["usage"]["prompt_tokens"], out["usage"]["completion_tokens"],
                           time.perf_counter() - t0, c["finish_reason"])


def strict_schema(schema: dict) -> dict:
    """Rewrite one of our schemas for strict structured output: every field required, optional ones nullable.
    Length limits are dropped because the hosted docs do not list them as supported; Pydantic still enforces them."""
    t = schema.get("type")
    if t == "object":
        props = {}
        for k, v in schema.get("properties", {}).items():
            v = strict_schema(v)
            if k not in schema.get("required", []):
                v = {**v, "type": [v["type"], "null"]}
                if "enum" in v:
                    v["enum"] = [*v["enum"], None]
            props[k] = v
        return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    if t == "array":
        return {"type": "array", "items": strict_schema(schema["items"])}
    return {k: v for k, v in schema.items() if k in ("type", "enum")}


GROQ_BASE = "https://api.groq.com/openai/v1"
GROQ_MODEL = "openai/gpt-oss-20b"
TOKENS_PER_MINUTE = 8000     # free plan, console.groq.com/docs/rate-limits, checked 2026-12-09


class GroqProvider:
    """GPT-OSS 20B through Groq's OpenAI-compatible endpoint. Address and model are fixed, so no setting can route a request to a
    paid or different provider, and there is no fallback.

    - Every request is booked in the team allowance before it is sent. The SDK's own retries are switched off.
    - GPT-OSS reasons before it answers and the reasoning is part of the output, so each call may use the whole 400-token
      reserve, at low effort. An answer that stops at the limit is incomplete and is never used.
    - Prompts are counted before the call with a safety margin, and checked again against the usage Groq reports.
    """
    kind = "hosted"
    TEMPLATE_MARGIN = 160   # server-side chat template and preamble, which we cannot see
    supports_grammar = True

    def __init__(self, api_key: str | None = None, *, base_url: str = GROQ_BASE, tracker: UsageTracker | None = None, timeout: float = 60.0, max_wait: float | None = None):
        key = api_key or os.getenv("GROQ_API_KEY", "")
        if problem := groq_problem(key):
            raise LLMError(problem)
        from openai import OpenAI
        try:
            self.tracker = tracker or UsageTracker()
        except AllowanceError as e:
            raise LLMError(str(e)) from e
        self.model_id, self.host = GROQ_MODEL, urlparse(base_url).netloc
        self._c = OpenAI(api_key=key, base_url=base_url, timeout=timeout, max_retries=0)
        self.max_wait = max_wait if max_wait is not None else float(os.getenv("SERVICEMATE_GROQ_MAX_WAIT", "20"))
        try:
            self.counter: TokenCounter = TiktokenCounter(GROQ_MODEL)
        except Exception:   # the tokenizer file could not be downloaded
            self.counter = ConservativeCounter()
        self.counter.overhead = self.TEMPLATE_MARGIN + self._schema_margin()
        self.info = {"model": GROQ_MODEL, "kind": self.kind, "endpoint": base_url, "framework": "OpenAI-compatible HTTP", "concurrency": 1, "json_mode": "strict schema",
                     "reasoning_effort": "low", "token_counter": self.counter.name, "token_margin": self.counter.overhead, "plan": "free"}

    def _schema_margin(self) -> int:
        from agent.schemas import UNDERSTAND_SCHEMA, act_schema
        from tools.registry import TOOLS
        return max(self.counter.count(json.dumps(strict_schema(x))) for x in (UNDERSTAND_SCHEMA, act_schema(list(TOOLS))))

    def verify(self) -> bool | None:
        return None      # hosted weights cannot be checked

    def reset_cache(self) -> None: ...

    def render(self, system: str, user: str) -> str:
        return f"{system}\n{user}"   # used for counting only; the server applies its own template, covered by the margin

    @staticmethod
    def _request(ctx, gen: GenSettings, schema: dict | None) -> dict:
        kw: dict = {"model": GROQ_MODEL, "temperature": gen.temperature, "top_p": gen.top_p, "seed": gen.seed, "max_completion_tokens": RESPONSE_RESERVE,
                    "reasoning_effort": "low", "extra_body": {"include_reasoning": False},
                    "messages": [{"role": "system", "content": ctx.system}, {"role": "user", "content": ctx.user}]}
        if schema:
            kw["response_format"] = {"type": "json_schema", "json_schema": {"name": "servicemate", "strict": True, "schema": strict_schema(schema)}}
        return kw

    def complete(self, role, ctx, gen: GenSettings, schema=None, meta=None) -> LLMResponse:
        import openai
        require_context(ctx)
        kw, waited, retries = self._request(ctx, gen, schema), 0.0, 0
        while True:
            # Stay under the per-minute limit instead of running into it: a refused request would still use up the allowance.
            wait = self.tracker.seconds_until_room(ctx.tokens_after + RESPONSE_RESERVE, TOKENS_PER_MINUTE)
            if waited + wait > self.max_wait:
                raise LLMError(f"The free plan allows {TOKENS_PER_MINUTE:,} tokens a minute. Please try again in about {_human(wait)}. No request was sent.")
            if wait:
                time.sleep(wait)
                waited += wait
            try:
                n = self.tracker.book(GROQ_MODEL, role, ctx.tokens_after)
            except AllowanceError as e:
                raise LLMError(str(e)) from e
            t0 = time.perf_counter()
            status, message, cause, again = "ERROR", "", None, False
            try:
                r = self._c.chat.completions.create(**kw)
                break
            except openai.RateLimitError as e:          # never repeated automatically: it would cost another request
                status, cause = "RATE_LIMITED", e
                message = f"Groq's free-plan limit is reached. Please try again in about {_human(_retry_after(e, 60))}. {_brief(e)}"
            except openai.AuthenticationError as e:
                status, cause, message = "AUTH_FAILED", e, "Groq rejected the API key. Check GROQ_API_KEY in .env."
            except openai.PermissionDeniedError as e:
                status, cause, message = "FORBIDDEN", e, f"Groq refused access (HTTP 403). The key may lack access to {GROQ_MODEL}, or this network blocks the service."
            except openai.NotFoundError as e:
                status, cause, message = "NOT_FOUND", e, f"Groq does not offer the model {GROQ_MODEL} to this account. Check console.groq.com/docs/models."
            except openai.BadRequestError as e:
                text = f"{e} {e.body}".lower()
                if schema and ("json_validate_failed" in text or "does not match the expected schema" in text or "failed to generate json" in text):
                    gen_text = _failed_generation(e)
                    if gen_text.lstrip().startswith("{"):
                        # Groq returns the rejected output with the error. Our own Pydantic and business checks decide whether it
                        # is usable, which saves a second request (seen on Windows, 9 Dec 2026: the first understanding call failed here).
                        self.tracker.settle(n, "SCHEMA_REJECTED", latency_s=round(time.perf_counter() - t0, 3), error="schema; rejected output passed to our checks")
                        return LLMResponse(gen_text, ctx.tokens_after, self.counter.count(gen_text), time.perf_counter() - t0, "failed_generation", "estimate")
                    why = "its reasoning used the whole 400-token reserve" if "max completion tokens" in gen_text.lower() else "the output did not match the JSON schema"
                    self.tracker.settle(n, "BAD_OUTPUT", latency_s=round(time.perf_counter() - t0, 3), error=f"schema: {gen_text[:80] or 'no output returned'}")
                    raise LLMOutputError(f"No usable answer: {why}.") from e
                status, cause, message = "BAD_REQUEST", e, f"Groq rejected the request: {_brief(e)}"
            except openai.APITimeoutError as e:         # may have been processed, so it is not repeated either
                status, cause, message = "TIMEOUT", e, "Groq did not answer in time. Please try again."
            except (openai.APIConnectionError, openai.InternalServerError) as e:
                what = "could not be reached. Check the internet connection" if isinstance(e, openai.APIConnectionError) else "had a server error"
                unsent = type(e.__cause__).__name__ in ("ConnectError", "ConnectTimeout", "ProxyError")       # no connection, so nothing was sent
                status, cause, message, again = "NOT_SENT" if unsent else "UNREACHABLE", e, f"Groq {what}, then try again.", retries == 0
            except openai.APIError as e:
                cause, message = e, f"Groq: {_brief(e)}"
            self.tracker.settle(n, status, latency_s=round(time.perf_counter() - t0, 3), error=_brief(cause))
            if not again:
                raise LLMError(message) from cause
            retries += 1            # one repeat for a broken connection or server error; it is booked like any other request
            time.sleep(1)
            waited += 1
        latency = time.perf_counter() - t0
        choice, u = r.choices[0] if r.choices else None, r.usage
        text, why = (choice.message.content or "", choice.finish_reason or "") if choice else ("", "")
        out = LLMResponse(text, u.prompt_tokens if u else ctx.tokens_after, u.completion_tokens if u else self.counter.count(text), latency, why, "server" if u else "estimate",
                          _detail(u, "completion_tokens_details", "reasoning_tokens"), _detail(u, "prompt_tokens_details", "cached_tokens"), retries, round(waited, 3))
        usage = {"input_tokens": out.input_tokens, "output_tokens": out.output_tokens, "reasoning_tokens": out.reasoning_tokens, "cached_tokens": out.cached_tokens} if u else {}
        usage["latency_s"] = round(latency, 3)

        def reject(status: str, err: Exception):
            self.tracker.settle(n, status, error=str(err)[:200], **usage)
            err.response = out      # the caller logs it, so the tokens and the reason are on record
            raise err

        if u and u.prompt_tokens + ctx.reserve > ctx.limit:
            reject("OVER_BUDGET", LLMError(f"Groq counted {u.prompt_tokens} prompt tokens, over the V31 input budget of {ctx.limit - ctx.reserve}. The reply was discarded."))
        if why == "length":
            reject("INCOMPLETE", LLMOutputError("The answer was cut off at the 400-token limit."))
        if not text.strip():
            reject("EMPTY", LLMOutputError("The model returned no text."))
        self.tracker.settle(n, "OK", **usage)
        return out


def _failed_generation(e) -> str:
    """The output Groq rejected, if the error carries it ('failed_generation'; often empty)."""
    body = getattr(e, "body", None)
    if isinstance(body, dict) and "error" in body and isinstance(body["error"], dict):
        body = body["error"]
    v = body.get("failed_generation") if isinstance(body, dict) else None
    return v if isinstance(v, str) else ""


def _detail(usage, group: str, name: str) -> int:
    return int(getattr(getattr(usage, group, None), name, 0) or 0)


def _brief(e) -> str:
    """Provider message without headers or bodies, so a key can never end up in a log or on screen."""
    body = getattr(e, "body", None)
    msg = body.get("message") if isinstance(body, dict) else None
    return re.sub(r"\b(gsk|org|req)_\w+", r"\1_[hidden]", str(msg or type(e).__name__))[:200]


def _retry_after(e, default: float) -> float:
    try:
        return max(0.5, float(e.response.headers.get("retry-after")))
    except (AttributeError, TypeError, ValueError):
        return default


def _human(seconds: float) -> str:
    return f"{seconds:.0f} seconds" if seconds < 120 else f"{seconds / 60:.0f} minutes"


def groq_problem(key: str | None) -> str | None:
    if not key or key.startswith(("your-", "your_")):
        return "GROQ_API_KEY is not set. Copy .env.example to .env and put your free Groq key there (console.groq.com/keys)."
    return None


class MockProvider:
    """Answers from the rule-based parser and planner. For tests and UI development only."""
    kind = "mock"
    supports_grammar = True

    def __init__(self):
        self.model_id, self.counter = "mock-rules", ConservativeCounter()
        self.info = {"model": self.model_id, "kind": "mock"}
        self.script: list[str] = []   # tests can queue raw outputs, e.g. broken JSON

    def verify(self) -> bool:
        return True

    def reset_cache(self) -> None: ...

    def render(self, system, user):
        return chatml(system, user)

    def complete(self, role, ctx, gen, schema=None, meta=None) -> LLMResponse:
        require_context(ctx)
        if self.script:
            text = self.script.pop(0)
        elif role == "understand":
            from agent.understanding import rule_understand
            text = json.dumps({"requests": [r.model_dump(mode="json", exclude_none=True) for r in rule_understand(meta["text"], meta["areas"])]})
        elif role == "act":
            from agent.react import plan_next
            text = json.dumps(plan_next(meta["requests"], meta["steps"]).model_dump())
        else:
            text = meta.get("fallback", "")
        return LLMResponse(text, ctx.tokens_after, self.counter.count(text), 0.0, "stop", "estimate")


LOCAL_FILES = {"qwen": "Qwen3-0.6B-Q4_K_M.gguf", "smollm": "SmolLM2-135M-Instruct.Q4_1.gguf"}
PROVIDERS = {
    "groq": GroqProvider,
    "qwen": lambda: LlamaCppProvider(
        "Qwen3-0.6B-Q4_K_M", "Qwen3-0.6B-Q4_K_M.gguf", "ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a",
        "<think>\n\n</think>\n\n", "Q4_K_M (4-bit)", "huggingface.co/unsloth/Qwen3-0.6B-GGUF"),
    "smollm": lambda: LlamaCppProvider(
        "SmolLM2-135M-Instruct-Q4_1", "SmolLM2-135M-Instruct.Q4_1.gguf",
        "b179c9523d0e6a0f98a330c7562b682750a6f8c8c15e5bc70ea373728110db53",
        "", "Q4_1 (4-bit)", "pypi.org/project/llm-smollm2 0.1.2 (HuggingFaceTB/SmolLM2-135M-Instruct)"),
    "mock": MockProvider,
}


def provider_problem(name: str) -> str | None:
    """Why a provider cannot be used here, or None. Loads nothing and calls nothing."""
    if name not in PROVIDERS:
        return f"Unknown provider '{name}'. Set SERVICEMATE_PROVIDER to one of: {', '.join(PROVIDERS)}."
    if name in LOCAL_FILES:
        if importlib.util.find_spec("llama_cpp") is None:
            return NO_LLAMA
        if not (Path(os.getenv("SERVICEMATE_MODELS", ROOT / "models")) / LOCAL_FILES[name]).exists():
            return f"The model file {LOCAL_FILES[name]} is missing. Run: python scripts/download_models.py"
    if name == "groq":
        if p := groq_problem(os.getenv("GROQ_API_KEY")):
            return p
        try:
            t = UsageTracker()
        except AllowanceError as e:
            return str(e)
        return None if t.remaining else f"All {t.limit} Groq requests of the share '{t.name}' are used."
    return None


def get_provider(name: str):
    """Build exactly the provider that was asked for. There is no fallback to another one."""
    if name not in PROVIDERS:
        raise LLMError(provider_problem(name))
    return PROVIDERS[name]()
