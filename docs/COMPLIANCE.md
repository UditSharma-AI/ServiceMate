# Compliance matrix, Group 139, V31

Checked against the BITS document *Conversational AI, Group Assignment 1, Student Instructions*.
**PASS**: implemented and verified with evidence. **PENDING**: needs action, access or evidence from the students. **FAIL**: tested and broken.
Last checked 2026-12-09. Unless a row says otherwise, measured results are from Qwen3-0.6B (historical run).

## Tasks

| Requirement | Where | Evidence | Status |
|---|---|---|---|
| 1(a) Service description | report 1(a) | | PASS |
| 1(b) Architecture with real names, alternatives | `reports/diagrams.py`, report 1(b) | Names match the code | PASS |
| 1(c) Pattern per request, one without an agent | report 1(c) | Section 3(c) results | PASS |
| 1(d) Lifecycle with real output and tokens | `lifecycle()` in `reports/generate_report.py` | Read from log cases TC12 and TC01 | PASS |
| 2(a) System prompt in a file, improved with numbers | `prompts/v1`, `prompts/v2` | Exact turns 2% to 39% | PASS |
| 2(b) Structured output, two approaches, hard cases separate | `agent/schemas.py`, `evaluation/nlu.py` | 90 test sentences; report table 3 and figure 2 | PASS |
| 2(c) Format and business checks, recovery measured | `agent/understanding.py` | Report table 4; `test_bad_json_recovery_ladder` | PASS |
| 2(d) Generation settings | `evaluation/settings_exp.py` | Report 2(d). The reply-wording evidence is weak (8 to 24 replies) | PASS |
| 3(a) Validated tools, ownership, confirmation, no duplicates | `tools/`, `_resolve_pending()` | `tests/test_tools.py`, TC12 to TC19, TC26, TC27 | PASS |
| 3(b) Own ReAct loop, stopping rules, adapts to errors | `agent/react.py` | TC04, TC30, H12 | PASS |
| 3(c) Baseline comparison | `run_workflow()` | 24 multi-step cases: 24 against 21 | PASS |
| 3(d) Failures, restart from saved state | `resume()` | TC30 to TC35, process really killed | PASS |
| 4(a) State outside the model | `ConversationState`, `sessions` table | Report table 8 | PASS |
| 4(b) Two short-term strategies | `context/context_manager.py` | Window sweep, report 4(b) | PASS |
| 4(c) Long-term memory, alternative tested, fresh starts, change, forget | `memory/long_term.py` | TC36 to TC38; retrieval table | PASS |
| 4(d) Privacy: ask, truthful recall, separation | `memory/`, `tools/registry.py` | TC39, `test_customers_are_isolated` | PASS |
| 4(d) Personal details kept out of the log | `memory/privacy.py` | Agent entries scanned clean. **Exception:** understanding-only experiments and failed test results in `logs/final_run.jsonl` contain fictional test labels such as C1003. The code is fixed; a new run would be clean | PENDING (re-run) |
| 4(e) Token budget, strategy against an alternative | `Caps`, `evaluation/context_exp.py` | Report tables 10 and 11 | PASS |
| 5(a) Two LLMs compared, one recommended | `agent/llm.py` | Historical: Qwen3-0.6B 51/53, SmolLM2-135M 16/53; repeated on 2026-12-09 with identical outputs | PASS |
| 5(a) Production model GPT-OSS 20B measured | `--suite groq`, `data/groq_subset.json` | Adapter and workflow tested against a stand-in server only. No request has reached Groq | PENDING |
| 5(b) Optimisation measured | `early_finish`, templates | 40% fewer input tokens, half the time | PASS |
| 5(c) Monthly cost, assumptions stated | `config/pricing.json` | Report 5(c): official Groq price read on 2026-12-09, earlier estimate kept and labelled. Uses Qwen's tokens until GPT-OSS is measured | PASS |
| 6 V31 in code, edge case, expected against actual, forced decision | `context/context_manager.py` | 2,017 of 2,017 calls within budget; TC40, TC41, `tests/test_context.py` | PASS |
| 6 Own improvement with effect | `check_reply()` | False replies 17 to 7 of 72 | PASS |
| 7 Report at most 10 pages plus appendices | `reports/report.pdf` | Build fails if longer | PASS |
| 7(a) Response quality | `data/quality_ratings.json` | 30 replies rated by an AI assistant | PENDING (human raters recommended; sheet supplied) |
| 7(b) Failures with proof, lessons | report 7(b), Appendix D | | PASS |
| 7(c) Evidence: confirmation, recovery, memory after restart | `assets/`, Appendix B | All three shown | PASS |
| Screenshots from BITS Prayogshala | | | PENDING |
| 8 Demo video, individual contributions | `docs/DEMO_GUIDE.md` is a script only | | PENDING |

## V31 details

| Rule | Check | Status |
|---|---|---|
| Prompt + 400 reply tokens at most 3,000 | Every call in the log has `within_budget: true` | PASS |
| Exact tokenizer | Our count equals the engine's on all 2,017 calls (local models) | PASS |
| Hosted model | Estimate with safety margin before the call, Groq's own count checked after it, reply discarded if over. Tested with a stand-in server; real counts need a real run | PENDING |
| No model call without the context manager | Every adapter refuses other prompts: `test_no_call_without_the_context_manager` | PASS |
| What is cut is shown each turn | `context.items` on every `llm_call`; shown in the app | PASS |
| Never exceeds silently | `ContextBudgetExceeded`; fuzz test with 60 random conversations | PASS |

## Submission

| Requirement | Status |
|---|---|
| At least 30 test cases with all required categories (53 cases) | PASS |
| Unedited log; report numbers come from it | PASS |
| README commands work from a clean install | PASS on Linux, Python 3.11 to 3.14, without `llama-cpp-python`. Windows: see below |
| `.env.example`, no keys in the repository | PASS |
| Variant calculation with all four BITS IDs on page 1 | PENDING. The document mentions it but gives no formula |
| GitHub repository, faculty access, `assignment-1` tag | PENDING |
| Contribution matrix with real commits and timestamps | PENDING |
| ZIP named `<BITS_ID>_V31_MP1.zip` | PENDING. `scripts/package_submission.py` builds it |
| Submission deadline | The document says the window closed on 28/11/2026, 11:59 PM. Confirm an extension with the course team |

## Groq, free plan and portability

| Check | Evidence | Status |
|---|---|---|
| Normal installation without `llama-cpp-python`, compiler or model files | Clean environments on Linux, Python 3.11, 3.12, 3.13, 3.14: 94 passed, 1 skipped each | PASS |
| Every core package has a ready-made Windows wheel | Resolved for Windows, Python 3.11 to 3.14, wheels only | PASS |
| Streamlit starts in mock mode and works in a browser | `scripts/ui_check.py` in the core-only environment | PASS |
| Streamlit starts in Groq mode; missing key, wrong provider, no connection are explained | Browser test on 2026-12-09 | PASS |
| Wrong key, limit reached (429), timeout, server error, empty, cut-off and invalid answers | `tests/test_groq.py`, stand-in server | PASS |
| Groq sign-in with a real key, real GPT-OSS answers | `scripts/check_env.py --call` | PENDING |
| At most 50 requests for the team: booked before sending, retries counted, kept after restart, safe with parallel processes, shares cannot exceed 50 | `agent/usage.py`, `tests/test_groq.py` | PASS for one computer and for the division into shares |
| The same limit in daily use on several computers | Each computer needs its own share name; code cannot check that from here | PENDING (team) |
| No paid plan, no other provider, no fallback | Address and model fixed in code: `test_address_and_model_are_fixed`. The plan of the key is the account owner's responsibility | PASS |
| Mock tests use no requests | `test_mock_never_touches_the_allowance` | PASS |
| Tokens, time, errors and cost recorded | `scripts/api_usage.py`, dashboard, `test_cost_summary` | PASS |
| 41 main and 12 held-out cases and their expected results unchanged | `data/test_cases.json` has no change since commit ff667ef | PASS |
| `logs/final_run.jsonl` unchanged and protected | SHA-256 c16cacdd...4563; `run_all` refuses the file; `.gitattributes` keeps Git from altering it | PASS |
| Agent behaves as before | 160 of 160 Qwen and 107 of 107 SmolLM2 outputs identical | PASS |
| Application run on Windows | `docs/SETUP_WINDOWS.md`, step 8 | PENDING |
| Application run on BITS Prayogshala | `docs/SETUP_PRAYOGSHALA.md`. Access through a JupyterLab proxy was tested on the development computer only | PENDING |

No requirement is marked FAIL.
