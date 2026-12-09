"""Build <BITS_ID>_V31_MP1.zip from the assignment-1 tag.

    python scripts/package_submission.py --bits-id 2025AB12345
Stops if the tag is missing, team details are still PENDING, or a secret-looking string is present.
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
    ap.add_argument("--allow-pending", action="store_true", help="practice run; the file is named DRAFT_...")
    a = ap.parse_args()
    if not re.fullmatch(r"20\d{2}[A-Za-z0-9]{5,9}", a.bits_id):
        sys.exit("That does not look like a BITS ID, for example 2025AB12345.")
    problems = []
    if git("rev-parse", a.tag).returncode:
        sys.exit(f"Git tag {a.tag} does not exist. Create it on the final commit: git tag {a.tag}")
    z = git("archive", "--format=zip", "--prefix=ServiceMate/", a.tag).stdout
    src = zipfile.ZipFile(BytesIO(z))
    names = src.namelist()
    if "PENDING" in src.read("ServiceMate/config/team.json").decode():
        problems.append("config/team.json still contains PENDING entries")
    for need in ("reports/report.pdf", "logs/final_run.jsonl", "data/test_cases.json", "README.md", "requirements.txt"):
        if f"ServiceMate/{need}" not in names:
            problems.append(f"{need} is not in the tagged commit")
    for n in names:
        if n.endswith("/.env") or SECRET.search(src.read(n)):
            sys.exit(f"Possible secret in {n}. Nothing was written.")
    if problems and not a.allow_pending:
        sys.exit("Not ready:\n- " + "\n- ".join(problems))
    out = ROOT.parent / f"{'DRAFT_' if problems else ''}{a.bits_id}_V31_MP1.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as o:
        if "ServiceMate/reports/report.pdf" in names:
            o.writestr("report.pdf", src.read("ServiceMate/reports/report.pdf"))
        for n in names:
            if not n.endswith("/"):
                o.writestr(n, src.read(n))
    print(f"Wrote {out}" + ("".join(f"\n  still pending: {p}" for p in problems)))


if __name__ == "__main__":
    main()
