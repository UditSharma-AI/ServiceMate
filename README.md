# ServiceMate

An electricity customer service agent that reads and changes a real database, remembers customers between visits, and never sends a model more than 3,000 tokens.

BITS Pilani WILP, M.Tech AI and ML, AIMLCZG521 Conversational AI, Group Assignment 1. **Group 139 → variant V31** (variant table, Section 5.3 of the instructions): electricity customer service with the *small context window* challenge. Repository: https://github.com/UditSharma-AI/ServiceMate

| Name | BITS ID | Agreed share |
|---|---|---|
| Udit Sharma | 2025AB05319 | 25% |
| Ankur Ashit Sarkar | 2025AA05809 | 25% |
| Ritu Saxena | 2025AB05142 | 25% |
| Soumya Jha | 2025AA05216 | 25% |

Contribution shares are as agreed by the team; responsibilities and commits per member are in [CONTRIBUTIONS.md](CONTRIBUTIONS.md).

**Problem.** Customers contact an electricity supplier mostly to ask what they owe, whether there is an outage, and to give a meter reading. A chatbot for this must not invent amounts, change billing data without consent, show another customer's account or claim a change that did not happen, and in V31 every model prompt, including 400 tokens reserved for the reply, must fit in 3,000 tokens.

**Technologies.** Python 3.11 to 3.14, Streamlit, SQLite, Pydantic, our own ReAct loop (no agent framework), GPT-OSS 20B on Groq (production), Qwen3-0.6B and SmolLM2-135M through llama.cpp (experiments), pytest.

| Customer asks | ServiceMate does |
|---|---|
| "Please check my electricity bill" | Reads the bill from SQLite: amount, period, status, due date |
| "There is no electricity in my area" | Looks up the registered area, then the outage record. Says so when no restoration time is recorded |
| "My meter reading is 15240" | Gets the previous reading, checks the rules, asks for a yes, saves once, returns a reference |
| "Remember that I prefer SMS" / "Forget my name" | Asks first, then saves, replaces or deletes the memory everywhere it is stored |

## Demo video

**ConvAI Assignment Group 139 - Prerequisite Assignment Demo Video Recording (11 December 2026)**: [open on Microsoft Stream](https://wilpbitspilaniacin0-my.sharepoint.com/:v:/g/personal/2025ab05319_wilp_bits-pilani_ac_in/IQCqELLVlw4USZZSaccPrDolATRZxueqxGVYonDaaiTLq2k?e=NpNnGL)

The link is also on the first page of the report and in [DEMO_VIDEO_LINK.txt](DEMO_VIDEO_LINK.txt). The MP4 itself is not part of the repository.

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

Sign in as any customer from C1001 to C1012; the PIN is the four digits of the ID (all customers are synthetic). The database is created on first start. `python -m database.seed --force` makes a fresh one.

Sample questions: "Please check my electricity bill", "Is there an outage in my area?", "My meter reading is 15240" then "yes", "Please remember that I prefer SMS", "What do you remember about me?", "Forget my contact channel". The sidebar shows the context used for each reply against the 2,600 + 400 token budget, and "What was kept and cut for the last reply".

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
python -m evaluation.run_all --stages e2e_regression --log logs/<new>.jsonl   development cases R01-R07 (needs the Qwen model)
python -m evaluation.test_table --log logs/final_run.jsonl                     one row per test case, from any run log
python -m reports.word.export_docx                -> reports/ServiceMate_Final_Project_Report.docx and reports/report.pdf
```

Unavailable models are skipped with a message and never replaced by another one. Each run has its own log.

| Evidence | Status |
|---|---|
| `logs/final_run.jsonl`: Qwen3-0.6B 51 of 53, SmolLM2-135M 16 of 53, all prompt, memory and V31 experiments | historical, unedited, never written to again. SHA-256 `c16cacdd...4563`, full value in the report |
| `logs/regression_local_2026-12-09.jsonl`: the same local test after the changes for Groq | shows that the agent still behaves the same |
| `logs/rerun_local_2026-12-10.jsonl`: after the SMS, H10 and H11 fixes: development cases R01–R07, all 53 cases again, understanding experiments again with masking | new results, kept apart from the run of record |
| `logs/windows_session_2026-12-09.jsonl`: the application on Windows (Python 3.14), first with mock rules, then one bill enquiry answered by GPT-OSS 20B through Groq | a smoke test, not an evaluation: 3 Groq requests, correct answer |
| `logs/groq_run.jsonl`: GPT-OSS 20B on the nine fixed cases (11 Dec 2026, Windows laptop) | 8 of 9 passed; `reports/groq/results.json` and `reports/groq/case_table.json` are derived from it |

All 53 cases would need about 160 Groq requests. `data/groq_subset.json` therefore fixes 9 of them, chosen before any GPT-OSS result existed, and compares them with the stored Qwen and SmolLM2 results for the same cases.

## Results

| What | Result | Source |
|---|---|---|
| End-to-end test cases, Qwen3-0.6B, final run of record (7 Dec 2026) | 51 of 53 passed (41 of 41 main, 10 of 12 held-out; H10, H11 failed) | `docs/TEST_RESULTS.md` |
| After the fixes of 10 Dec 2026 (SMS, H10, H11), Qwen3-0.6B | development cases R01–R07: 7 of 7; re-run of all 53 cases: 53 of 53. Not a held-out result: those cases had been seen | `logs/rerun_local_2026-12-10.jsonl`, `reports/rerun_2026-12-10.json` |
| BITS Prayogshala (GPU lab, 10 Dec 2026, Prayogshala copy with Qwen3) | scenarios 0–7 as expected; 64 tests passed, 65 after the SMS fix; 9 screenshots | `assets/evidence_prayogshala/`, `assets/screenshots_prayogshala/`, `docs/EVIDENCE_INDEX.md` |
| End-to-end test cases, SmolLM2-135M | 16 of 53 | same log |
| ReAct against a fixed workflow, 24 multi-step cases | 24 against 21 | same log |
| V31 budget | 2,017 of 2,017 logged prompts within 2,600 input tokens; largest 2,112 | same log |
| GPT-OSS 20B on Groq (smoke test) | one bill enquiry on Windows, correct; first JSON answer rejected by Groq, second accepted; Groq counted 1,258 and 1,146 prompt tokens where we had estimated 1,393 and 1,317 | `logs/windows_session_2026-12-09.jsonl` |
| GPT-OSS 20B on Groq, nine fixed cases (11 Dec 2026) | 8 of 9 passed (88.9%); H10 failed: read as out of scope, so the reply was a general refusal without the own-account wording (no data shown). Same cases with Qwen3-0.6B: 7 of 9 with the code of 7 Dec, 9 of 9 with the fixed code | `logs/groq_run.jsonl`, `reports/groq/` |
| Automated tests, final code | 106 passed with the local model file present (105 passed, 1 skipped without it) | `python -m pytest` |

## Known limitations

- GPT-OSS 20B, the production model, was evaluated on nine cases (8 of 9); the 53-case figures are from Qwen3-0.6B and SmolLM2-135M.
- Response quality was scored by one AI evaluator (`data/quality_ratings.json`); no human rating was done.
- Two held-out cases failed in the run of record (H10: another customer's account; H11: "show everything you've kept about me"). Both are fixed and pass in the re-run, but the held-out result of record stays 10 of 12: a fixed case is no longer unseen.
- A saved language preference (for example Marathi) is stored and recalled, but replies are in English only; the reply says so.
- Requests with several parts are understood exactly 71% of the time by Qwen3-0.6B.
- Test sentences were written by the team; English only; retrieval is keyword based.
- The 50-request limit holds only if every computer uses its own share name.
- The BITS Prayogshala evidence was produced with the local Qwen3 version; the Groq version has not been run there.

## Project structure

```
app.py, dashboard.py          customer app and developer dashboard (Streamlit)
agent/                        conversation manager, understanding, ReAct loop, replies, model adapters, usage limit
context/                      V31 context manager and token counters
tools/, database/, memory/    9 tools, SQLite schema and synthetic data, long-term memory and redaction
prompts/v1, prompts/v2        system prompts and examples
evaluation/                   experiments and analysis
data/                         53 test cases, development and extra sentences, memory queries, reviews
logs/                         unedited run logs
reports/                      results.json, figures, generated report
docs/                         setup guides, test plan and results, compliance, evidence index, demo guide, changes
assets/                       Prayogshala screenshots and console evidence; earlier development-computer evidence
tests/                        automated tests
scripts/                      terminal chat, environment check, usage, model download, packaging
```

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

- `docs/COMPLIANCE.md`: every requirement, where it is implemented, and its status. `docs/TEST_PLAN.md`: test coverage.
- `docs/CHANGES.md`: what changed from the first version, and what did not.
- `CONTRIBUTIONS.md`: contribution matrix, kept in step with `config/team.json`.
- `docs/EVIDENCE_INDEX.md`: every screenshot and console file with what it proves.
- `scripts/package_submission.py`: builds `<BITS_ID>_V31_MP1.zip` from the `assignment-1` tag.

## Report

```
python -m reports.word.export_docx                reports/ServiceMate_Final_Project_Report.docx (editable) and reports/report.pdf (the submitted report; needs LibreOffice)
python -m reports.generate_report                 quick preview without Word or LibreOffice: reports/preview/report_preview.pdf (not submitted)
```

Both read the same numbers from `reports/results.json`, `reports/rerun_2026-12-10.json` and the logs, and the team details from `config/team.json`. The Word export needs Node.js and `npm install docx` in `reports/word/`.

## AI assistance

AI coding tools were used for code generation, debugging, evaluation support and documentation drafts, working from the team's design. The team ran and tested the system and takes responsibility for the submitted work.

All customers, addresses, meters and areas are fictional.
