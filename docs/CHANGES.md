# Changes from the first version (commit 5bd0516)

**Why.** The first version needed `llama-cpp-python`, which did not install on Windows without a compiler. The team decided to use GPT-OSS 20B on Groq's free plan as its only production model, with at most 50 requests in total.

## Findings of the audit

- All headline figures of the report were recounted from `logs/final_run.jsonl` and match.
- The report's cost estimate used a third-party price ($0.075 / $0.30). Groq's own page says $0.17 / $0.36. Recalculated; the old figure is kept and labelled.
- "Python 3.13.18" in the report is the development computer, not Prayogshala. Now stated.
- The README promised Python 3.11, but a pinned package needed 3.12. Fixed and tested.
- If the model was unreachable, the agent could answer from keyword rules without saying so. Now it reports the failure and changes nothing.

## Added

| File | Purpose |
|---|---|
| `agent/usage.py`, `config/groq_allowance.json` | request allowance and usage records |
| `data/groq_subset.json` | the nine cases for GPT-OSS |
| `requirements-local.txt` | optional local models |
| `scripts/check_env.py`, `scripts/api_usage.py` | environment check; usage summary |
| `evaluation/compare_runs.py`, `reports/regression.json`, `logs/regression_local_2026-12-09.jsonl` | proof that the agent is unchanged |
| `tests/test_groq.py` | 31 tests |
| `docs/SETUP_WINDOWS.md`, `docs/SETUP_PRAYOGSHALA.md`, `docs/CHANGES.md`, `.gitattributes` | guides; line endings |

## Changed

| File | Change |
|---|---|
| `agent/llm.py` | `GroqProvider` replaces the general API adapter; local library loaded only when a local model is chosen; adapters refuse prompts that the context manager did not build |
| `agent/conversation.py` | model failures are shown to the user; usage details are logged |
| `context/context_manager.py`, `context/tokens.py` | safety margin for hosted models; 0 for local ones, so local prompts are identical |
| `evaluation/run_all.py`, `e2e.py`, `nlu.py`, `analyze.py` | provider-aware stages, `--suite groq`, `--resume`, protection of the historical log, both prices |
| `app.py`, `dashboard.py` | model and allowance display, clearer errors |
| `config/settings.py`, `config/pricing.json`, `.env.example`, `.gitignore`, `requirements.txt` | Groq as default, official price, split dependencies |
| `reports/`, `README.md`, `docs/`, `CONTRIBUTIONS.md` | documentation |
| `database/db.py`, `agent/logger.py`, `memory_exp.py`, `settings_exp.py`, some scripts and tests | UTF-8, line endings and temporary files on Windows only |

## Not changed

Prompts, tools, business rules, database schema and data, memory, understanding, ReAct loop, replies, all 53 test cases and their expected results, ratings, screenshots, transcripts, and `logs/final_run.jsonl`.

## 10 December 2026: Prayogshala evidence and fixes after the final run

| File | Change |
|---|---|
| `assets/screenshots_prayogshala/`, `assets/evidence_prayogshala/` | Ankur Ashit Sarkar's nine screenshots and console evidence from the Prayogshala GPU lab, copied unchanged; index in `docs/EVIDENCE_INDEX.md` |
| `agent/understanding.py` | a contact channel is never a name (SMS defect found on Prayogshala; change from Ankur Ashit Sarkar's Prayogshala copy); "everything you've kept" is a recall (H11); "keep in mind" starts a memory request in the rule parser |
| `agent/conversation.py` | another customer's ID is refused before any tool or question (H10) |
| `agent/replies.py` | saving a language other than English says that replies stay in English (H11) |
| `data/regression_cases.json`, stage `e2e_regression` | seven new development cases R01–R07 for the fixes; the 53 cases are unchanged |
| `tests/test_regressions_2026_12_10.py` | 8 tests that replay the logged model outputs of H10, H11 and the Prayogshala SMS run |
| `evaluation/test_table.py`, `evaluation/summarise_rerun.py` | test table from any log; summary of the new runs |
| `logs/rerun_local_2026-12-10.jsonl`, `logs/privacy_recheck_2026-12-10.jsonl` | new runs, separate from `logs/final_run.jsonl` (unchanged) |
| `config/team.json`, `CONTRIBUTIONS.md` | names, BITS IDs and declared shares; what GitHub shows |
| `reports/generate_report.py`, `reports/word/` | real screenshots and console evidence instead of placeholders; Word export |
| `scripts/package_submission.py` | drafts from a commit; caches and local databases never packed |

## 11 December 2026: equal shares, neutral theme, one report

| File | Change |
|---|---|
| `config/team.json`, `CONTRIBUTIONS.md`, `README.md`, report | equal shares of 25% each, as agreed by the team; responsibilities unchanged |
| `.streamlit/config.toml`, `app.py`, `dashboard.py` | neutral grey theme instead of blue; neutral chat icons; dashboard charts in slate and grey; no change in behaviour (`scripts/ui_check.py` passes) |
| `assets/screenshots/` | screenshots of the current interface (mock mode, development computer) replace the older development screenshots |
| `assets/evidence/` | removed: the Prayogshala console files cover the same scenarios (still in the Git history) |
| `reports/report.pdf` | the only report PDF, made from `reports/ServiceMate_Final_Project_Report.docx`; the reportlab build is now a preview in `reports/preview/` and is not committed |

## 11 December 2026: GPT-OSS 20B evaluation

| File | Change |
|---|---|
| `logs/groq_run.jsonl` | GPT-OSS 20B on the nine fixed cases, run by the team on a Windows laptop: 8 of 9 passed |
| `reports/groq/results.json`, `reports/groq/case_table.json` | derived from that log; recomputed here and identical |
| report section 5(a), Appendices D and F, README, compliance matrix, test plan and results | the real GPT-OSS figures; the earlier smoke test stays as its own row |
