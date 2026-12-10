# Contributions, Group 139, V31

Group 139 maps to **V31** (electricity customer service, challenge 1: small context window) in the variant table of Section 5.3 of the instructions. The instructions give no formula.

The team has agreed **equal shares of 25% each**, as the instructions expect; all four members still have to confirm this. The responsibilities in the matrix are unchanged. Shares are not proof of work: Task 8 is marked on each student's own commits, demonstration and explanation.

## What the repository shows (checked 10 December 2026)

- GitHub `main` has three commits, all web uploads under Udit Sharma's account on 9 Dec 2026 (b3e8049, 22ded0a, 4653508). The code they contain was built with an AI assistant (see the disclosure in the report).
- The teammate archive of 7 Dec 2026 has six local commits authored as "Claude (AI assistant)". They are not evidence for any student.
- No commits or pull requests from Ankur, Ritu or Soumya, and no review records, exist yet. "Reviewed" entries below are the team's plan.
- Video times are the team's plan, not times read from the recording.

## Matrix

Kept in step with `config/team.json`, which the report reads.

| BITS ID | Name | Agreed share | Part owned (declared) | Files or functions | Own commits or pull requests | Testing or evaluation | Reviewed | Video timestamps |
|---|---|---|---|---|---|---|---|---|
| 2025AB05319 | Udit Sharma | 25% | Core build: specification, architecture, LLM adapters, prompts v1/v2, structured output and recovery, ReAct loop, tools and database (built with AI assistance, see disclosure) | agent/, tools/, database/, prompts/ (team-declared) | On GitHub (checked 10 Dec 2026): 3 web-upload commits under this account on 9 Dec 2026 (b3e8049, 22ded0a, 4653508) holding the AI-assisted code base. Further own commits: link to be added | Ran the final experiment log (logs/final_run.jsonl) and the end-to-end test set (team-declared) | Planned: Ankur's Prayogshala scripts. No review record found yet | Planned 01:00-05:30; recorded times to be confirmed from the video |
| 2025AA05809 | Ankur Ashit Sarkar | 25% | BITS Prayogshala deployment and testing: environment setup, rebuilding llama.cpp for the pod CPU, thread pinning, evidence scenarios 0-7, requested-question tests; found the SMS classification defect | assets/evidence_prayogshala/, assets/screenshots_prayogshala/ (in the repository). run_prayogshala_evidence.sh, scripts/ui_check_prayogshala.py and ServiceMate_Prayogshala_Run.ipynb are not in the repository yet | None on GitHub yet (checked 10 Dec 2026). Link to be added | pytest and scenarios 0-7 on the Prayogshala GPU lab on 10 Dec 2026 (assets/evidence_prayogshala/) | Planned: Udit's tools and confirmation flow. No review record found yet | Planned 05:30-09:00; recorded times to be confirmed from the video |
| 2025AB05142 | Ritu Saxena | 25% | Conversation state, long-term memory and V31 context manager: review and testing | memory/, context/ (review and tests, team-declared) | None on GitHub yet (checked 10 Dec 2026). Link to be added | Memory across restarts (TC36-TC38) and V31 edge cases (TC40, TC41), team-declared | Planned: Soumya's evaluation scripts. No review record found yet | Planned 09:00-12:00; recorded times to be confirmed from the video |
| 2025AA05216 | Soumya Jha | 25% | Evaluation, model comparison, user interface and report | evaluation/, reports/ (review and edits, team-declared) | None on GitHub yet (checked 10 Dec 2026). Link to be added | Response-quality rating sheet and model comparison tables (team-declared) | Planned: Ritu's memory tests. No review record found yet | Planned 12:00-15:00 (shared introduction 00:00-01:00, wrap-up 15:00-16:00); recorded times to be confirmed from the video |

## To complete before the assignment-1 tag

1. Each member commits the part they own under their own GitHub account (a branch and pull request is best), for example: Ankur adds `run_prayogshala_evidence.sh`, `scripts/ui_check_prayogshala.py` and the notebook; Ritu and Soumya commit their tests or evaluation changes.
2. Another member reviews each pull request on GitHub; record the link here.
3. After recording, replace the planned times with the times in the video.
