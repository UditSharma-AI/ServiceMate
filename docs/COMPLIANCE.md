# Compliance matrix, Group 139, V31

Checked against the BITS document *Conversational AI, Group Assignment 1, Student Instructions*.
**Met**: implemented and verified with evidence. **Partly met**: implemented, evidence incomplete. **Not met**: missing. **Not run**: an experiment that was not carried out.
Last checked 2026-12-11. Unless a row says otherwise, measured results are from Qwen3-0.6B (historical run of 7 Dec 2026). Results after the fixes of 10 Dec are kept separate (`reports/rerun_2026-12-10.json`).

## Tasks

| Requirement | Where | Evidence | Status |
|---|---|---|---|
| 1(a) Service description | report 1(a) | | Met |
| 1(b) Architecture with real names, alternatives | `reports/diagrams.py`, report 1(b) | Names match the code | Met |
| 1(c) Pattern per request, one without an agent | report 1(c) | Section 3(c) results | Met |
| 1(d) Lifecycle with real output and tokens | `lifecycle()` in `reports/generate_report.py` | Read from log cases TC12 and TC01 | Met |
| 2(a) System prompt in a file, improved with numbers | `prompts/v1`, `prompts/v2` | Exact turns 2% to 39% | Met |
| 2(b) Structured output, two approaches, hard cases separate | `agent/schemas.py`, `evaluation/nlu.py` | 90 test sentences; report table 3 and figure 2 | Met |
| 2(c) Format and business checks, recovery measured | `agent/understanding.py` | Report table 4; `test_bad_json_recovery_ladder` | Met |
| 2(d) Generation settings | `evaluation/settings_exp.py` | Report 2(d). The reply-wording evidence is weak (8 to 24 replies) | Met |
| 3(a) Validated tools, ownership, confirmation, no duplicates | `tools/`, `_resolve_pending()` | `tests/test_tools.py`, TC12 to TC19, TC26, TC27 | Met |
| 3(b) Own ReAct loop, stopping rules, adapts to errors | `agent/react.py` | TC04, TC30, H12 | Met |
| 3(c) Baseline comparison | `run_workflow()` | 24 multi-step cases: 24 against 21 | Met |
| 3(d) Failures, restart from saved state | `resume()` | TC30 to TC35, process really killed | Met |
| 4(a) State outside the model | `ConversationState`, `sessions` table | Report table 8 | Met |
| 4(b) Two short-term strategies | `context/context_manager.py` | Window sweep, report 4(b) | Met |
| 4(c) Long-term memory, alternative tested, fresh starts, change, forget | `memory/long_term.py` | TC36 to TC38; retrieval table | Met |
| 4(d) Privacy: ask, truthful recall, separation | `memory/`, `tools/registry.py`, `agent/conversation.py` | TC39, `test_customers_are_isolated`; another customer's ID refused before any tool (H10 fix, R02–R04, `tests/test_regressions_2026_12_10.py`) | Met |
| 4(d) Personal details kept out of the log | `memory/privacy.py`, `mask()` in `evaluation/nlu.py` | The historical log (unchanged) has fictional test labels such as C1003 in understanding-only experiments. Separate clean experiment `logs/privacy_recheck_2026-12-10.jsonl` and the post-fix log: see `reports/rerun_2026-12-10.json`, field `privacy` | Met (new runs clean: 0 entries; historical log unchanged) |
| 4(e) Token budget, strategy against an alternative | `Caps`, `evaluation/context_exp.py` | Report tables 10 and 11 | Met |
| 5(a) Two LLMs compared, one recommended | `agent/llm.py` | Historical: Qwen3-0.6B 51/53, SmolLM2-135M 16/53; repeated on 2026-12-09 with identical outputs | Met |
| 5(a) Production model GPT-OSS 20B measured | `--suite groq`, `data/groq_subset.json` | `logs/groq_run.jsonl` (11 Dec 2026, Windows laptop): 8 of 9 passed (88.9%), H10 failed; derived `reports/groq/results.json` and `reports/groq/case_table.json` recomputed from the log and identical | Met |
| 5(b) Optimisation measured | `early_finish`, templates | 40% fewer input tokens, half the time | Met |
| 5(c) Monthly cost, assumptions stated | `config/pricing.json` | Report 5(c): official Groq price read on 2026-12-09, earlier estimate kept and labelled. Uses Qwen's tokens; the figure from GPT-OSS's tokens per turn in the nine-case run is given as well | Met |
| 6 V31 in code, edge case, expected against actual, forced decision | `context/context_manager.py` | 2,017 of 2,017 calls within budget; TC40, TC41, `tests/test_context.py` | Met |
| 6 Own improvement with effect | `check_reply()` | False replies 17 to 7 of 72 | Met |
| 7 Report at most 10 pages plus appendices | `reports/report.pdf` (from `reports/ServiceMate_Final_Project_Report.docx`) | Main part 9 pages; the preview build fails if longer than 10 | Met |
| 7(a) Response quality | `data/quality_ratings.json` | 30 sampled replies scored 0–2 on four criteria by an AI evaluator (Claude, Anthropic); no human rating | Met (AI-assisted) |
| 7(b) Failures with proof, lessons | report 7(b), Appendix D | | Met |
| 7(c) Evidence: confirmation, recovery, memory after restart | Appendix B and C; `docs/EVIDENCE_INDEX.md` | On BITS Prayogshala: confirmation S04, S05 and E1; recovery E2; memory after restart E4 and E7b (screenshot S06 shows saving and recall, not the restart itself) | Met |
| Screenshots from BITS Prayogshala | `assets/screenshots_prayogshala/` (9 real screenshots, copied unchanged), Appendix B | S09 shows the dashboard results tab with the session log and no test results; it is labelled so and not used as proof of results | Met |
| 8 Demo video, individual contributions | `CONTRIBUTIONS.md`, `config/team.json` | Names, IDs, agreed shares and responsibilities filled in. No video link or recorded timestamps yet; no commits under the accounts of Ankur, Ritu or Soumya; no review records | Not met |

## V31 details

| Rule | Check | Status |
|---|---|---|
| Prompt + 400 reply tokens at most 3,000 | Every call in the log has `within_budget: true` | Met |
| Exact tokenizer | Our count equals the engine's on all 2,017 calls (local models) | Met |
| Hosted model | Estimate with safety margin before the call, Groq's own count checked after it, reply discarded if over. One real run (Windows smoke test): Groq's counts were below our estimates | Met (one turn) |
| No model call without the context manager | Every adapter refuses other prompts: `test_no_call_without_the_context_manager` | Met |
| What is cut is shown each turn | `context.items` on every `llm_call`; shown in the app | Met |
| Never exceeds silently | `ContextBudgetExceeded`; fuzz test with 60 random conversations | Met |

## Submission

| Requirement | Status |
|---|---|
| At least 30 test cases with all required categories (53 cases) | Met |
| Unedited log; report numbers come from it | Met |
| README commands work from a clean install | Met on Linux, Python 3.11 to 3.14, without `llama-cpp-python`. Windows: see below |
| `.env.example`, no keys in the repository | Met |
| Group 139 → V31 mapping with all four BITS IDs on page 1 | Met. The variant table maps Group 139 to V31; the document gives no formula, and the report says so |
| GitHub repository, faculty access, `assignment-1` tag | Not met. `main` = ea87950 (11 Dec 2026), no tags; `.gitignore`, `.env.example`, `.gitattributes` and `.streamlit/config.toml` are missing on GitHub; faculty access cannot be checked from here |
| Contribution matrix with real commits and timestamps | Partly met. Members, IDs, shares and responsibilities are complete; commits under three members' own accounts, review records and video times are missing |
| ZIP named `<BITS_ID>_V31_MP1.zip` | Partly met. Package built and checked; it must be rebuilt from the `assignment-1` tag with the video link |

## Groq, free plan and portability

| Check | Evidence | Status |
|---|---|---|
| Normal installation without `llama-cpp-python`, compiler or model files | Unpacked draft ZIP on Linux, Python 3.11 and 3.14 (10 Dec 2026): 105 passed, 1 skipped (the skipped test needs the local model file). Earlier: 3.12 and 3.13 | Met |
| Every core package has a ready-made Windows wheel | Resolved for Windows, Python 3.11 to 3.14, wheels only | Met |
| Streamlit starts in mock mode and works in a browser | `scripts/ui_check.py`: both apps driven in Chromium after the grey theme change of 11 Dec 2026; screenshots in `assets/screenshots/` | Met |
| Streamlit starts in Groq mode; missing key, wrong provider, no connection are explained | Browser test on 2026-12-09 | Met |
| Wrong key, limit reached (429), timeout, server error, empty, cut-off and invalid answers | `tests/test_groq.py`, stand-in server | Met |
| Groq sign-in with a real key, real GPT-OSS answers | `logs/windows_session_2026-12-09.jsonl`: one bill enquiry answered correctly, Groq-reported usage logged, within budget by Groq's own count | Met (one turn) |
| At most 50 requests for the team: booked before sending, retries counted, kept after restart, safe with parallel processes, shares cannot exceed 50 | `agent/usage.py`, `tests/test_groq.py` | Met for one computer and for the division into shares |
| The same limit in daily use on several computers | Each computer needs its own share name; code cannot check that | Team practice |
| No paid plan, no other provider, no fallback | Address and model fixed in code: `test_address_and_model_are_fixed`. The plan of the key is the account owner's responsibility | Met |
| Mock tests use no requests | `test_mock_never_touches_the_allowance` | Met |
| Tokens, time, errors and cost recorded | `scripts/api_usage.py`, dashboard, `test_cost_summary` | Met |
| 41 main and 12 held-out cases and their expected results unchanged | `data/test_cases.json` has no change since commit ff667ef | Met |
| Git history scanned for keys (all commits, 2026-12-10): none found. `.gitignore` restored on GitHub (it was missing after the web upload) | | Met |
| `logs/final_run.jsonl` unchanged and protected | SHA-256 c16cacdd...4563; `run_all` refuses the file; `.gitattributes` keeps Git from altering it | Met |
| Agent behaves as before | 160 of 160 Qwen and 107 of 107 SmolLM2 outputs identical | Met |
| Application run on Windows | Windows session log of 9 Dec 2026 (Python 3.14): mock mode and Groq mode both answered. No record yet of `pytest` or `check_env.py --save windows` on Windows | Partly met |
| Application run on BITS Prayogshala | `assets/evidence_prayogshala/`: GPU lab, Python 3.12.3, scenarios 0–7, 64 then 65 tests passed, with the Prayogshala copy of the code of 7 Dec (local Qwen3). The Groq version has not been run there | Met (Qwen version) |

## Fixes after the final run (10 Dec 2026)

| Problem | Fix | Test | Status |
|---|---|---|---|
| "Please remember that I prefer SMS." saved as preferred name (found on Prayogshala, E7) | `check_against_text()`: a contact channel is never a name (change from the Prayogshala copy, integrated) | `test_sms_is_a_contact_channel_not_a_name`, R01, E7b | Met |
| H10: neighbour's account answered with a question about the customer's own meter | `ConversationManager._understand()`: another customer's ID is refused before any tool or question | R02–R04, `test_h10_*` | Met |
| H10 with GPT-OSS 20B: read as out of scope, general refusal without the own-account wording; no data shown | Not changed: the nine-case result stays 8 of 9. Possible follow-up, not applied: refuse whenever the message names another customer's ID, whatever the intent, and test it in a separate run | `logs/groq_run.jsonl` | Open finding |
| H11: "Show everything you've kept about me" refused | read as a recall when the customer asks what is stored; Marathi is stored, and replies say they stay in English | R05–R07, `test_h11_*` | Met |
| Held-out result of record | unchanged at 10 of 12; the re-run of all 53 is reported separately | | Met |

No implemented feature failed its tests.
