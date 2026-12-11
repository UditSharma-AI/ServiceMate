# Test plan

## Data sets

| File | Size | Use |
|---|---|---|
| `data/nlu_dev.json` | 17 sentences | Writing prompts and examples. Never reported |
| `data/test_cases.json`, split `main` (TC01 to TC41) | 41 cases, 80 turns | Fixed test set |
| `data/test_cases.json`, split `holdout` (H01 to H12) | 12 cases, 17 turns | Written after the last code fix, run once |
| `data/nlu_hard.json` | 24 sentences (12 missing detail, 12 several asks) | Understanding only. Written after the freeze, run once |
| `data/memory_queries.json` | 16 stored items, 12 questions | Retrieval ranking |
| `evaluation/context_exp.py` | 3 conversations, 11 probes | Context strategies |

**What changed after first contact with the test set.** The mock run exposed TC19 and the pilot run exposed TC11 and TC18. Three code fixes followed and no prompt was changed. The main split is therefore slightly optimistic, which is why the held-out split exists.

## Coverage required by the assignment

| Requirement | Cases |
|---|---|
| Missing details | TC11, TC13, TC23, H06 |
| More than one ask | TC20 to TC23, H08 |
| Out of scope | TC24, TC25, H09 |
| Multi-step, each with an expected end state | all cases tagged `multi_step`; meter cases state the expected rows |
| Refused by a business rule | TC10, TC15 to TC17, TC26, TC27, H07, H10 |
| Duplicates | TC18, TC19, TC35 |
| Tool errors | TC30 to TC33, H12 |
| Interrupted work, process really killed | TC34, TC35 |
| Returning customer, three sessions on three dates, each a new process | TC36 (changed fact), TC37 (forget), TC38 (past event) |
| Consent refused | TC39 |
| Context budget | TC40 (message of about 9,000 words), TC41 (45 earlier exchanges) |

**Why this mix.** Meter readings have the most cases because they are the only customer transaction that changes billing data: each rule, each way of saying yes or no, each failure point and each duplicate route has its own case. Bills and outages are read-only, so they mainly test understanding and honesty about missing data. Small per-category counts mean percentages per category are indicative only; the report gives counts.

## How a case passes

All four must hold: every reply contains the required strings, no reply contains a forbidden string, the greeting recalls (or no longer recalls) the right facts, and the final database matches the expected state. `forgotten_everywhere` searches a full SQL dump and the raw database file.

## What runs where

| Test | Model | Groq requests | Status |
|---|---|---|---|
| `python -m pytest`: 95 tests, 31 of them for the Groq adapter and the allowance, against a local stand-in server | none | 0 | passes without `llama-cpp-python` (94 and 1 skipped) and with it (95) |
| All 53 cases, historical | Qwen3-0.6B, SmolLM2-135M | 0 | `logs/final_run.jsonl` |
| All 53 cases, repeated after the Groq changes | Qwen3-0.6B, SmolLM2-135M | 0 | `logs/regression_local_2026-12-09.jsonl`; all 267 model outputs identical |
| All 53 cases through the pipeline | mock rules | 0 | checks code, not a model |
| 9 fixed cases, `data/groq_subset.json` | GPT-OSS 20B | 24 used | run on 11 Dec 2026: 8 of 9 passed (`logs/groq_run.jsonl`) |

The nine cases were fixed before any GPT-OSS result existed. Expected outcomes are the original ones. H10 and H11, which Qwen failed, are among them; if GPT-OSS passes them that is a property of the model, because nothing was tuned to them. The 53 cases were **not** all run with GPT-OSS and must not be reported that way.
