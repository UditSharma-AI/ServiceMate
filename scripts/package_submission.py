"""Build <BITS_ID>_V31_MP1.zip from the assignment-1 tag.

    python scripts/package_submission.py --bits-id 2025AB12345                  report.pdf is reports/report.pdf of the tagged commit
    python scripts/package_submission.py --bits-id 2025AB12345 --ref HEAD --allow-pending      draft, before the tag exists
Stops if the tag is missing, team details or the video link are still pending, or a secret-looking string is present.
Caches, local databases and model files are never packed, even if they were committed by mistake.
"""
import argparse
import json
import re
import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRET = re.compile(rb"(sk-[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY)")


def git(*a, **k):
    return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, **k)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bits-id", required=True)
    ap.add_argument("--tag", default="assignment-1")
    ap.add_argument("--report", help="use this PDF instead of reports/report.pdf of the tagged commit (stored in the ZIP as report.pdf)")
    ap.add_argument("--allow-pending", action="store_true", help="practice run; the file is named DRAFT_...")
    ap.add_argument("--ref", help="package this commit instead of the tag (only with --allow-pending)")
    a = ap.parse_args()
    if not re.fullmatch(r"20\d{2}[A-Za-z0-9]{5,9}", a.bits_id):
        sys.exit("That does not look like a BITS ID, for example 2025AB12345.")
    problems = []
    if a.ref and not a.allow_pending:
        sys.exit("--ref is for drafts: add --allow-pending, or create the tag.")
    ref = a.ref or a.tag
    if git("rev-parse", ref).returncode:
        sys.exit(f"Git tag {a.tag} does not exist. Create it on the final commit: git tag {a.tag}")
    if a.ref:
        problems.append(f"packaged from {a.ref}, not from the {a.tag} tag")
    z = git("archive", "--format=zip", "--prefix=ServiceMate/", ref).stdout
    src = zipfile.ZipFile(BytesIO(z))
    skip = re.compile(r"(__pycache__/|\.pyc$|\.db$|\.db-journal$|\.gguf$|(^|/)\.env$)")
    names = [n for n in src.namelist() if not skip.search(n) or n.endswith(".env.example")]
    if a.report and not Path(a.report).is_file():
        sys.exit(f"{a.report} not found.")
    tj = src.read("ServiceMate/config/team.json").decode()
    if "PENDING" in tj or "TO BE ADDED" in tj or "PASTE VIDEO LINK HERE" in tj:
        problems.append("config/team.json still has pending entries (for example the video link)")
    for need in ("logs/final_run.jsonl", "data/test_cases.json", "README.md", "requirements.txt", ".env.example", "CONTRIBUTIONS.md", "docs/TEST_PLAN.md"):
        if f"ServiceMate/{need}" not in names:
            problems.append(f"{need} is not in the tagged commit")
    if not a.report and "ServiceMate/reports/report.pdf" not in names:
        problems.append("no report PDF: pass --report")
    for n in names:
        if SECRET.search(src.read(n)):
            sys.exit(f"Possible secret in {n}. Nothing was written.")
    if problems and not a.allow_pending:
        sys.exit("Not ready:\n- " + "\n- ".join(problems))
    out = ROOT.parent / f"{'DRAFT_' if problems else ''}{a.bits_id}_V31_MP1.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as o:
        if a.report:
            o.write(a.report, "report.pdf")
        elif "ServiceMate/reports/report.pdf" in names:
            o.writestr("report.pdf", src.read("ServiceMate/reports/report.pdf"))
        for n in names:
            if not n.endswith("/"):
                o.writestr(n, src.read(n))
    print(f"Wrote {out}" + ("".join(f"\n  still pending: {p}" for p in problems)))


if __name__ == "__main__":
    main()
