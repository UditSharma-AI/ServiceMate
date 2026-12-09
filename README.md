# ServiceMate

An electricity customer service agent that reads and changes a real database, remembers customers between visits, and never sends a model more than 3,000 tokens.

BITS Pilani, M.Tech AI and ML, AIMLCZG521 Conversational AI, Group Assignment 1. Group 139, variant **V31**: electricity customer service with the *small context window* challenge.

| Customer asks | ServiceMate does |
|---|---|
| "Please check my electricity bill" | Reads the bill from SQLite: amount, period, status, due date |
| "There is no electricity in my area" | Looks up the registered area, then the outage record. Says so when no restoration time is recorded |
| "My meter reading is 15240" | Gets the previous reading, checks the rules, asks for a yes, saves once, returns a reference |
| "Remember that I prefer SMS" / "Forget my name" | Asks first, then saves, replaces or deletes the memory everywhere it is stored |

## Start here

Step-by-step guides: **[Windows / PyCharm](docs/SETUP_WINDOWS.md)** and **[BITS Prayogshala](docs/SETUP_PRAYOGSHALA.md)**. In short, with Python 3.11 to 3.14:

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt       Windows
.venv/bin/python -m pip install -r requirements.txt               Linux
```

Copy `.env.example` to `.env` and fill in `GROQ_API_KEY` and `SERVICEMATE_INSTALLATION`. Then, with the Python of that environment:

```
python scripts/check_env.py                                   what is ready on this computer (sends nothing)
python -m streamlit run app.py                                customer app, http://localhost:8501
python -m streamlit run dashboard.py --server.port 8502       developer dashboard, a separate app
python scripts/chat.py --customer C1001 --pin 1001 --trace    terminal, with steps and token counts
```

Sign in as any customer from C1001 to C1012; the PIN is the four digits of the ID. The database is created on first start. `python -m database.seed --force` makes a fresh one.

## The model

The application uses **one** model: GPT-OSS 20B (`openai/gpt-oss-20b`) on **Groq's free plan**. Address and model are fixed in `agent/llm.py`. There is no fallback: if Groq cannot answer, the app says why and changes nothing.

| `SERVICEMATE_PROVIDER` | What it is | Key | Offline | Needs `llama-cpp-python` |
|---|---|---|---|---|
| `groq` (default) | GPT-OSS 20B, production | yes | no | no |
| `mock` | keyword rules for tests and interface work. Not a language model | no | yes | no |
| `qwen` | Qwen3-0.6B, historical experiments | no | yes | yes, see `requirements-local.txt` |
| `smollm` | SmolLM2-135M, historical experiments | no | yes | yes |

**Why a hosted model.** The first version ran Qwen3-0.6B locally. That needed `llama-cpp-python`, which PyPI offers only as source code, so every Windows computer needed a C++ compiler. With Groq the same code installs from ready-made packages on Windows and Linux. What this costs: an internet connection, request limits, customer messages leaving the computer (here all customers are fictional), and token counts that are estimates before each call. **GPT-OSS 20B has not been shown to be more accurate in this project.** The measured results so far are those of Qwen and SmolLM2; see "Experiments".

### 50 requests for the whole team

The team allows itself at most 50 requests to Groq, retries included. One customer message costs 1 to 3 requests; "yes", "no" and a plain number cost none.

Each request is booked in `data/api_usage.db` before it is sent, so restarts, crashes and parallel windows cannot lose one. But a counter on one laptop cannot see the other laptops. So the limit is enforced in one of two ways:

- **Separate computers (default).** `config/groq_allowance.json` divides the 50 into named shares: `evaluation` 30 (about 23 for the experiment, the rest for interruptions) and `member_1` to `member_4` 5 each. Every computer uses a different name and stops at its own share. Because the shares may not add up to more than 50 (the code refuses the file otherwise), the total cannot either. Prayogshala counts as one more computer.
- **One shared installation.** If everyone uses the same running app, set the shares to `{"central": 50}` and use `SERVICEMATE_INSTALLATION=central` there.

To move unused requests, lower one share and raise another **in the same commit**, and only after the giver has run `python scripts/api_usage.py --export`. `--team` adds up the exported files in `usage/`. What code cannot stop is a person who deletes the usage file before exporting it, uses the same share name on two computers, or calls Groq with the key outside this project. Agree on this in the team.

### Free plan, limits and cost

Groq's documentation, read on 9 December 2026, lists 30 requests and 8,000 tokens a minute and 1,000 requests and 200,000 tokens a day for this model. **These limits can change and depend on the account**; yours are at https://console.groq.com/settings/limits. The app waits up to 20 seconds to stay under the per-minute limit. If Groq still answers "too many requests" (HTTP 429), the app shows when to try again and does not repeat the request by itself.

The free plan charges nothing. Do not add payment details. The app cannot see which plan a key belongs to, so this is the team's responsibility. `scripts/api_usage.py` and the dashboard list every request with tokens as reported by Groq, time, errors, and what the same tokens would cost at list price (`config/pricing.json`). The request limit and the price are separate things: 50 requests at list price would cost about one US cent.

## Tests

```
python -m pytest                                  no key, no model and no Groq requests needed
python -m evaluation.run_all --suite mock         all 53 cases through the whole pipeline with rules; some fail, as expected
python scripts/ui_check.py                        drives both apps in a browser (pip install playwright, playwright install chromium)
```

## Experiments

```
python -m evaluation.run_all --list               stages, and which can run on this computer
python -m evaluation.run_all --suite groq --log logs/groq_run.jsonl      GPT-OSS 20B on 9 fixed cases, about 23 requests
python -m evaluation.analyze --log logs/groq_run.jsonl --out reports/groq
python -m evaluation.run_all                      historical local experiments again, about 1.5 hours, needs requirements-local.txt
python -m evaluation.analyze                      logs/final_run.jsonl -> reports/results.json
python -m reports.generate_report                 -> reports/report.pdf
```

Unavailable models are skipped with a message and never replaced by another one. Each run has its own log.

| Evidence | Status |
|---|---|
| `logs/final_run.jsonl`: Qwen3-0.6B 51 of 53, SmolLM2-135M 16 of 53, all prompt, memory and V31 experiments | historical, unedited, never written to again. SHA-256 `c16cacdd...4563`, full value in the report |
| `logs/regression_local_2026-12-09.jsonl`: the same local test after the changes for Groq | shows that the agent still behaves the same |
| `logs/groq_run.jsonl`: GPT-OSS 20B | **does not exist yet.** Needs the team's key |

All 53 cases would need about 160 Groq requests. `data/groq_subset.json` therefore fixes 9 of them, chosen before any GPT-OSS result existed, and compares them with the stored Qwen and SmolLM2 results for the same cases.

## How it fits together

```
app.py / scripts/chat.py
   └─ agent/conversation.py   ConversationManager: confirm, fill a gap, or understand → act → reply
        ├─ context/context_manager.py   V31: fits every prompt into 2,600 + 400 tokens and audits what was cut
        ├─ agent/understanding.py       model output → JSON check → business check → repair, reprompt or rules
        ├─ agent/react.py               think → act → observe loop with guards; also the fixed-workflow baseline
        ├─ agent/replies.py             verified templates; grounding guard for model-written replies
        ├─ agent/llm.py                 Groq (production), llama.cpp (optional), mock
        │    └─ agent/usage.py          request allowance and usage records
        ├─ tools/                       9 tools, typed inputs, ownership checks, two-phase writes
        └─ memory/, database/           long-term memory, log redaction, SQLite schema and synthetic data
```

A change cannot happen without a yes: write tools only return a preview, the preview becomes a row in `pending_actions`, and only `_resolve_pending()` commits it, after a deterministic parser has read an unhedged yes. The model has no way to call it.

**V31 with a hosted model.** Groq's tokenizer template is not visible, so prompts are counted with a safety margin before the call and the count is labelled an estimate. After the call the number reported by Groq is checked too. A reply to a prompt over 2,600 tokens is discarded, and an answer cut off at 400 tokens is never used. Exact counting was demonstrated with the local models.

## Other files

- `docs/COMPLIANCE.md`: every requirement, where it is implemented, and its status. `docs/TEST_PLAN.md`: test coverage. `docs/DEMO_GUIDE.md`: commands for the video.
- `docs/CHANGES.md`: what changed from the first version, and what did not.
- `CONTRIBUTIONS.md`: to be completed by the four team members.
- `scripts/package_submission.py`: builds `<BITS_ID>_V31_MP1.zip` from the `assignment-1` tag.

All customers, addresses, meters and areas are fictional. The code was written with substantial AI assistance; see the disclosure in the report and in `CONTRIBUTIONS.md`.
