# Contributions, Group 139, V31

Group 139 maps to **V31** (electricity customer service, challenge 1: small context window) in the variant table of Section 5.3 of the instructions.

The team agreed equal contribution shares of 25% each. Responsibilities, files and testing are as declared by the team. The last column lists the commits under each member's own GitHub account in https://github.com/UditSharma-AI/ServiceMate (checked 11 Dec 2026). This table is kept in step with `config/team.json`, which the report reads.

| Member | BITS ID | Share | Responsibility | Files or functions | Testing or evaluation | Commits under own GitHub account |
|---|---|---|---|---|---|---|
| Udit Sharma | 2025AB05319 | 25% | Core architecture, LLM adapters, prompts v1/v2, structured output and recovery, ReAct loop, tools and database | agent/, tools/, database/, prompts/ | Final experiment log (logs/final_run.jsonl) and the end-to-end test set | 24 commits (web uploads and edits), 9 to 11 Dec 2026, from b3e8049 to 8150444 |
| Ankur Ashit Sarkar | 2025AA05809 | 25% | BITS Prayogshala deployment and testing: environment setup, llama.cpp build for the pod CPU, thread pinning, evidence scenarios 0-7 | assets/evidence_prayogshala/, assets/screenshots_prayogshala/ (the deployment scripts are not in the repository) | pytest and scenarios 0-7 on the Prayogshala GPU lab, 10 Dec 2026 (assets/evidence_prayogshala/); found the SMS defect | None |
| Ritu Saxena | 2025AB05142 | 25% | Conversation state, long-term memory and the V31 context manager | memory/, context/, tests/test_memory.py, tests/test_context.py | Memory across restarts (TC36-TC38) and V31 edge cases (TC40, TC41) | None |
| Soumya Jha | 2025AA05216 | 25% | Evaluation, model comparison, user interface and report | evaluation/, app.py, dashboard.py, reports/ | Response-quality ratings and model comparison tables | None |

Demo video: [ConvAI Assignment Group 139 - Prerequisite Assignment Demo Video Recording (11 December 2026)](https://wilpbitspilaniacin0-my.sharepoint.com/:v:/g/personal/2025ab05319_wilp_bits-pilani_ac_in/IQCqELLVlw4USZZSaccPrDolATRZxueqxGVYonDaaiTLq2k?e=NpNnGL)
