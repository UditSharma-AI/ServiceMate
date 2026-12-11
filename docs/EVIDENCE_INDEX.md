# Evidence index

Files are copied unchanged from the Prayogshala archive of 10 Dec 2026 (Ankur Ashit Sarkar) (SHA-256 prefixes below). All Prayogshala evidence was produced on the AIMLCZG521 GPU lab with the local Qwen3-0.6B model and the teammate's code of 7 Dec 2026 plus the SMS fix; it does not use the Groq version. `assets/screenshots/` holds screenshots of the current interface (neutral grey theme of 11 Dec 2026), taken by `scripts/ui_check.py` on the development computer in mock mode (keyword rules, no language model): they show the interface only, not model quality. The earlier development-computer screenshots and console files were removed on 11 Dec 2026 because the Prayogshala files cover the same scenarios; they remain in the Git history.

## Screenshots (`assets/screenshots_prayogshala/`)

| No. | Original file | Title | What it proves | Task | Where produced | SHA-256 (first 16) |
|---|---|---|---|---|---|---|
| S01 | 00_prayogshala_lab_running.png | Prayogshala lab running | The AIMLCZG521 GPU lab session on BITS Prayogshala is running (RTX PRO 4500) | Deployment, Task 8 | Prayogshala portal | `c4f4c532b2bb2c7f` |
| S02 | 01_sign_in_wrong_pin.png | Login validation, wrong PIN | A wrong PIN is refused; nothing is shown before sign-in | 1(a), 4(d) customer isolation | Prayogshala | `c2afe72e1df28376` |
| S03 | 02_home.png | ServiceMate home screen | Signed in as C1001 (session date 10 Dec 2026); empty submissions; memory panel off | 1(b) user interface | Prayogshala | `708956b73ab3b7ab` |
| S04 | 03_confirm_before_change.png | Confirmation before a meter-reading change | Reading 15150 proposed with previous reading and usage; Yes/No buttons; sidebar shows no submission yet | 3(a), 7(c) scenario 1 | Prayogshala | `5549ed78b3d8dc7e` |
| S05 | 04_saved_with_reference.png | Saved after yes, with reference | After 'yes' the reading is saved and reference MR-202612-989903 appears in the reply and the sidebar | 3(a), 7(c) scenario 1 | Prayogshala | `a37db1669e44a9e3` |
| S06 | 05_memory_after_restart.png | Memory saved with consent and recalled | Asks before saving WhatsApp, saves after yes, recalls it with past requests; sidebar shows the saved fact. The file name says 'after restart' but the picture itself does not show a restart: the restart proof is console E4 and E7b | 4(c), 4(d); 7(c) scenario 3 together with E4 | Prayogshala | `15d4be02d5dba4ea` |
| S07 | 06_context_audit.png | V31 context audit | A 9,998-token message is cut to 545 tokens; the understand prompt goes from 10,860 to 1,407 tokens within the 2,600 input budget plus 400 for the reply; the app shows what was cut and why | 6 (V31), 4(e) | Prayogshala | `9768e60f7f1977b1` |
| S08 | 07_dashboard.png | Developer dashboard | Separate developer app reading the session log: 114 model calls, largest prompt 1,081 tokens, 100% within budget | 7, 5 | Prayogshala | `9b95ff51a2700fd4` |
| S09 | 08_dashboard_results.png | Dashboard results tab (session log) | The results tab with the session log selected says the log has no test-case results; it does not show the evaluation. The test results are in Appendix D | Dashboard only, not a results proof | Prayogshala | `cc6378f09aa8e0b4` |

## Console evidence (`assets/evidence_prayogshala/`)

| No. | Original file | What it shows | Where produced | SHA-256 (first 16) |
|---|---|---|---|---|
| E0 | 0_environment.txt | Environment: host, GPU, Python 3.12.3, memory | Prayogshala | `0bf51e359e68af52` |
| E1 | 1_confirmation_and_duplicate.txt | Confirmation before a change, then a refused duplicate (7(c) scenario 1) | Prayogshala | `2dc73fde595a1b2e` |
| E2 | 2_recovery_from_failure.txt | Recovery from a failure: bill tool down, bill history used instead (7(c) scenario 2) | Prayogshala | `926c3dd9e137abbc` |
| E3 | 3_restart_continues_task.txt | Process killed after step 1 (exit 137), task continued by a new process (3(d)) | Prayogshala | `c388e390e2c8e64f` |
| E4 | 4_memory_across_restarts.txt | Memory across four program starts on three dates: save, change, forget (7(c) scenario 3) | Prayogshala | `d0566b0aa15282f6` |
| E5 | 5_lifecycle_outage_trace.txt | Lifecycle trace with tokens: outage enquiry (1(d)) | Prayogshala | `1c90753e1ab94cc9` |
| E6 | 6_pytest.txt | Automated tests on the pod: 64 passed (Prayogshala copy of the code of 7 Dec, before the SMS fix) | Prayogshala | `1819082d1c514c6c` |
| E7 | 7_requested_questions.txt | Requested questions, first run: exposed the SMS defect (saved as preferred name) | Prayogshala | `c7f3ede07ee5052c` |
| E7b | 7b_requested_questions_after_fix.txt | Requested questions after the SMS fix: contact channel SMS, recalled after a new program start; 65 passed | Prayogshala | `ffe792fb3ffcae6f` |
| E7c | 7_checks.json | Summary of the requested checks (5 pass, 1 fail before the fix) | Prayogshala | `58303f71a169bcb7` |

## The three scenarios of Task 7(c)

| Scenario | Screenshot | Console |
|---|---|---|
| Confirmation before a change | S04, S05 | E1 |
| Recovery from a failure | none | E2 |
| Memory after a program restart | S06 (saving and recall only) | E4, E7b |
