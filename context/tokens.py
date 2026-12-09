"""Token counters. `exact` says whether a count may be used to claim budget compliance."""
from __future__ import annotations

import math
from typing import Protocol


class TokenCounter(Protocol):
    name: str
    exact: bool
    overhead: int   # tokens a server adds that are not in our text; 0 when the count is exact

    def count(self, text: str) -> int: ...


class LlamaCounter:
    """The model's own tokenizer, read from the GGUF file. Counts equal what llama.cpp evaluates."""
    exact = True
    overhead = 0

    def __init__(self, llama, name: str):
        self._l, self.name = llama, f"gguf:{name}"

    def count(self, text: str) -> int:
        return len(self._l.tokenize(text.encode("utf-8"), add_bos=False, special=True))


class TiktokenCounter:
    """tiktoken for OpenAI-family models, GPT-OSS included. It counts our text with the model family's encoding, but the
    server adds its own chat template, so the result is an estimate. The provider sets `overhead` as a safety margin."""
    exact = False
    overhead = 0

    def __init__(self, model: str):
        import tiktoken
        try:
            self._e = tiktoken.encoding_for_model(model.split("/")[-1])
        except KeyError:
            self._e = tiktoken.get_encoding("o200k_base")
        self._e.encode("warm-up")
        self.name = f"tiktoken-estimate:{self._e.name}"

    def count(self, text: str) -> int:
        return len(self._e.encode(text, disallowed_special=()))


class ConservativeCounter:
    """Fallback when no tokenizer is available. Deliberately over-counts: the larger of
    UTF-8 bytes / 2.5 and 1.6 tokens per whitespace word, plus 5%. Always labelled an estimate."""
    exact = False
    overhead = 0
    name = "conservative-estimate"

    def count(self, text: str) -> int:
        if not text:
            return 0
        return math.ceil(1.05 * max(len(text.encode("utf-8")) / 2.5, 1.6 * len(text.split())))
