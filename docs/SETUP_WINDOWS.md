# Setup on Windows 10 or 11 (PowerShell or the PyCharm terminal)

No C++ compiler, CMake, model download or graphics card is needed. Use 64-bit Python 3.13 if you can; the tests also pass on 3.11, 3.12 and 3.14 (tested on Linux).

**Status:** every package in `requirements.txt` has a ready-made Windows wheel. The application itself has not yet been run on Windows by the author of this guide. Step 8 records your own run.

## 1. Get the project

Extract the ZIP to a new folder, for example `C:\Users\hp\Downloads\ServiceMate`. Do not copy it over the old version. Open PowerShell there:

```powershell
cd C:\Users\hp\Downloads\ServiceMate
dir app.py
```

If `app.py` is not listed, you are one folder too high or too low.

## 2. Check Python

```powershell
py --list
```

If 3.13 is missing, install it from https://www.python.org/downloads/ and open a new PowerShell window.

## 3. Create the virtual environment and install

Using the full path to Python avoids the "running scripts is disabled" error and the wrong-interpreter problem behind `No module named 'streamlit'`.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
```

PyCharm: Settings > Project > Python Interpreter > Add Interpreter > Existing > `.venv\Scripts\python.exe`.

If you already have a `.venv` in this folder from an earlier attempt, delete that folder first.

## 4. Try it without a key (mock mode)

```powershell
$env:SERVICEMATE_PROVIDER = "mock"
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open http://localhost:8501, choose C1001, PIN 1001. Mock mode answers from keyword rules, costs nothing and is only for testing. Stop with Ctrl+C, then clear the setting:

```powershell
Remove-Item Env:SERVICEMATE_PROVIDER
```

## 5. Connect Groq (free plan)

1. Sign in at https://console.groq.com and create a key under API Keys. Stay on the Free plan and do not add payment details.
2. Agree in the team who uses which share (`config/groq_allowance.json`, README section "50 requests for the whole team").
3. Create your settings file and edit it:

```powershell
Copy-Item .env.example .env
notepad .env
```

Set `GROQ_API_KEY=` to your key and `SERVICEMATE_INSTALLATION=` to your share, for example `member_1`. Save as `.env`, not `.env.txt`. Git ignores this file; never send it to anyone.

## 6. Check, then run

```powershell
.\.venv\Scripts\python.exe scripts\check_env.py            # sends nothing; "groq" should say "ready"
.\.venv\Scripts\python.exe scripts\check_env.py --call     # one real request to GPT-OSS 20B
.\.venv\Scripts\python.exe -m streamlit run app.py
.\.venv\Scripts\python.exe scripts\api_usage.py            # requests and tokens used
```

The database is created on first start. To start again with clean data: `.\.venv\Scripts\python.exe -m database.seed --force`. This does not touch the request counter.

Developer dashboard, in a second window: `.\.venv\Scripts\python.exe -m streamlit run dashboard.py --server.port 8502`

## 7. Tests

```powershell
.\.venv\Scripts\python.exe -m pytest                              # no Groq requests; 1 test is skipped without the local model
.\.venv\Scripts\python.exe -m evaluation.run_all --suite mock     # all 53 cases through the pipeline, with rules instead of a model
```

In the mock run some cases fail. That is expected: the rules are not a language model.

## 8. Record that it worked

```powershell
.\.venv\Scripts\python.exe scripts\check_env.py --save windows
```

Commit `docs/environments/windows.json` and change the Windows rows in `docs/COMPLIANCE.md` to PASS.

## Optional: the local models

Only needed to repeat the historical Qwen and SmolLM2 experiments. PyPI has `llama-cpp-python` as source code only, which is why your earlier installation looked for NMake and a compiler. The project also publishes ready-made wheels on its own index. Try that first; this command stops instead of compiling if no wheel fits:

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu llama-cpp-python==0.3.38
```

If it reports "No matching distribution found", install **Visual Studio Build Tools** with the workload "Desktop development with C++" (it includes CMake), open a new window and run `.\.venv\Scripts\python.exe -m pip install -r requirements-local.txt`.

Then, for either route:

```powershell
.\.venv\Scripts\python.exe scripts\download_models.py      # about 500 MB, checked against pinned SHA-256 values
$env:SERVICEMATE_PROVIDER = "qwen"
.\.venv\Scripts\python.exe -m streamlit run app.py
```

## If something goes wrong

| Message | What to do |
|---|---|
| `No module named 'streamlit'` (or pydantic) | You used another Python. Start every command with `.\.venv\Scripts\python.exe` |
| `GROQ_API_KEY is not set` | `.env` is missing, named `.env.txt`, or in another folder |
| `Set SERVICEMATE_INSTALLATION` | Enter your share name in `.env` |
| `Groq rejected the API key` | Create a new key and replace it in `.env` |
| `Groq's free-plan limit is reached` | Wait for the time shown. Nothing was changed |
| `The Groq allowance ... is used up` | The team's limit for this computer is reached. See the README |
| `could not be reached` | Check the internet connection, VPN or company firewall |
