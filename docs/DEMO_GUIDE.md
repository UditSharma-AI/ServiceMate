# Demo guide (12 to 20 minutes, four speakers)

Start a clean database first: `python -m database.seed --force --anchor 2026-11-20`

**Requests.** Every demo below is about 1 to 3 Groq requests per customer message; "yes" and "no" cost none. Each member has 5. Rehearse everything in mock mode (`SERVICEMATE_PROVIDER=mock`), then record with Groq. If a share runs out, say on camera that the limit works, and continue in mock mode with its warning visible. Do not present mock answers as GPT-OSS.

| Demo | Groq requests |
|---|---|
| Outage in my area (trace) | about 3 |
| Meter reading, yes, second submission | about 3 + 0 + 3; leave out the repeat to save 3 |
| Bill tool down | about 3 |
| Save, change, recall and forget a preference | about 2 per message |
| Very long message | about 2 |

**Opening, shared, 2 min.** Start the app on camera: `python -m streamlit run app.py`. Sign in as C1001 with session date 20 Nov 2026.

**Member 1, language model.** Run one request with the trace and explain understand, plan, act, observe, respond and the tokens at each step.
`python scripts/chat.py --customer C1001 --pin 1001 --date 2026-11-20 --trace "Is there an outage in my area?"`

**Member 2, tools.** *Required scenario: confirmation before a change.* Submit 15240 in the app, show that the database is unchanged, press Yes, show the reference, then submit again to show the duplicate refusal.
*Required scenario: recovery from a failure.*
`python scripts/chat.py --customer C1003 --pin 1003 --date 2026-11-20 --trace --fault check_electricity_bill=-1 "how much do I owe"`

**Member 3, memory and V31.** *Required scenario: memory after a restart.* Save a preference, stop the program with Ctrl+C, start it again with `--date 2026-11-27`, change it, restart with `--date 2026-12-04`, ask what is remembered, forget it. Then paste a very long message in the app and open "What was kept and cut".
Interrupted task: add `--crash-at after_step_1`, then run again with `--resume`.

**Member 4, evaluation.** `python -m pytest`, then the dashboard on port 8502 with `logs/final_run.jsonl`. Pick one number in the report and trace it to log lines.

Each member also shows their own commits, one design decision they made and one problem they solved.
