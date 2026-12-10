# Setup on BITS Prayogshala (JupyterLab)

**Status: run by the team on the AIMLCZG521 GPU lab on 10 Dec 2026 with the local Qwen3 version (evidence in `assets/evidence_prayogshala/` and `assets/screenshots_prayogshala/`). The Groq version has not been run there.** The Python version and machine shown in the report's appendix belong to the development computer, not to Prayogshala. This guide starts by finding out what Prayogshala offers, because that can differ between accounts. The commands assume a Linux terminal; step 1 shows whether that is true.

## 1. Look before installing

In JupyterLab choose File > New > Terminal. If there is no terminal, open a notebook and put `!` in front of each command.

```bash
uname -a ; python3 --version ; pwd ; df -h . | tail -1
python3 -c "import socket; socket.create_connection(('api.groq.com', 443), 8); print('Groq is reachable')"
```

| You see | Then |
|---|---|
| Python 3.11 to 3.14 | continue |
| an older Python | try `python3.12 --version` and `python3.13 --version`, or `conda create -n sm python=3.13 -y && conda activate sm`. If neither works, ask Prayogshala support for a newer kernel |
| an error instead of "Groq is reachable" | the network blocks Groq or needs a proxy. Ask support. You can still run mock mode and the tests |

## 2. Get the project

```bash
cd ~
git clone <your repository address> ServiceMate      # or upload the ZIP in the file browser and run: python3 -m zipfile -e <file>.zip .
cd ServiceMate && ls app.py
```

Your home folder is usually kept between sessions, but check it: create a file, stop the server from JupyterLab's File > Hub Control Panel, start it again and see whether the file is still there. If it is not, the database and the request counter are lost with it, so run `scripts/api_usage.py --export` and commit the result at the end of every session.

## 3. Install

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
```

If `venv` is not available, use `python3 -m pip install --user -r requirements.txt` and replace `.venv/bin/python` by `python3` below. Nothing is compiled.

## 4. Record the environment

```bash
.venv/bin/python scripts/check_env.py --save prayogshala
```

This lists Python, system, processor, memory, graphics card, disk, network and JupyterLab facts, and which providers can run. It sends nothing to Groq and stores no key or user name.

## 5. Key and share

```bash
cp .env.example .env && chmod 600 .env
nano .env            # or open .env from the terminal's folder in the JupyterLab editor
```

Fill in `GROQ_API_KEY` and `SERVICEMATE_INSTALLATION`. **Prayogshala is a separate computer, so it needs a share name that nobody else uses**, for example `evaluation`. Never type the key into a notebook cell: notebooks save their cells and output.

## 6. Test

```bash
.venv/bin/python -m pytest
.venv/bin/python scripts/check_env.py --call          # one real Groq request
```

## 7. Open the application in the browser

```bash
.venv/bin/python -m streamlit run app.py --server.headless true --server.port 8501 --server.enableCORS false --server.enableXsrfProtection false
```

JupyterLab shows other web applications through the extension `jupyter-server-proxy`. Take the address of your JupyterLab page and replace everything from `/lab` on by `/proxy/8501/`, including the last slash:

`https://<host>/user/<you>/lab/tree/ServiceMate` becomes `https://<host>/user/<you>/proxy/8501/`

A "404" there means the extension is not installed. `check_env.py` shows it as `jupyter_server_proxy: null`, unless it is installed for the server only. Ask support for it, since it has to be installed where JupyterLab runs, or use the terminal version, which shows the same agent:

```bash
.venv/bin/python scripts/chat.py --customer C1001 --pin 1001 --trace
```

The two security switches above are only for use behind JupyterLab's own sign-in. Do not use them elsewhere.

## 8. The GPT-OSS experiment (about 23 requests)

```bash
.venv/bin/python -m evaluation.run_all --suite groq --log logs/groq_run.jsonl
.venv/bin/python -m evaluation.analyze --log logs/groq_run.jsonl --out reports/groq
.venv/bin/python scripts/api_usage.py --export
```

If it stops at a limit, repeat the first command with `--resume` later. Finished cases are not repeated. Run it once, from one computer only.

## 9. Screenshots for the report

Save PNG files in `assets/prayogshala/`. The report adds them automatically, with the file name as caption (`1_application_running.png` becomes "Application running"). Show the Prayogshala address bar in each:

1. the output of `check_env.py` and of `pytest`
2. the application before and after confirming a meter reading
3. recovery from a failure: `.venv/bin/python scripts/chat.py --customer C1003 --pin 1003 --trace --fault check_electricity_bill=-1 "how much do I owe"`
4. memory after stopping and restarting the application
5. "What was kept and cut" after pasting a very long message

Make sure that no key, name or mail address is visible. Then run `.venv/bin/python -m reports.generate_report` and change the Prayogshala rows in `docs/COMPLIANCE.md`.

Each turn costs 1 to 3 requests. Prepare the screenshots in mock mode first, and use Groq only for the final pictures.

## Local models on Prayogshala (optional)

`.venv/bin/python -m pip install -r requirements-local.txt && .venv/bin/python scripts/download_models.py`. This needs about 2 GB of free memory, 500 MB of disk, and either a matching ready-made wheel or a C++ compiler.
