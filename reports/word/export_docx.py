"""Editable Word version of the report, with the same content and numbers as reports/generate_report.py.

    python -m reports.word.export_docx            writes reports/ServiceMate_Final_Project_Report.docx and, with LibreOffice, reports/report.pdf

It runs generate_report.build() with its layout functions swapped for recorders, then renders the recorded
document with docx-js (needs Node.js and `npm install docx` once in reports/word/). The PDF is made by LibreOffice
from the .docx; in Word, File > Save As > PDF gives the same document.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import reports.generate_report as gr  # noqa: E402

TAG = re.compile(r"(<[^>]+>)")


def runs(markup):
    st, out = [{}], []
    for tok in TAG.split(str(markup)):
        if not tok:
            continue
        if tok.startswith("<"):
            t, cur = tok.lower(), dict(st[-1])
            if t in ("<b>", "<strong>"):
                cur["b"] = True; st.append(cur)  # noqa: E702
            elif t in ("<i>", "<em>"):
                cur["i"] = True; st.append(cur)  # noqa: E702
            elif t.startswith("<font"):
                if "name='m'" in t or 'name="m"' in t:
                    cur["mono"] = True
                if m := re.search(r"color=['\"]#?([0-9a-f]{6})", t):
                    cur["color"] = m.group(1)
                st.append(cur)
            elif t.startswith("<a "):
                if m := re.search(r"href=['\"]([^'\"]+)", tok):
                    cur["link"] = html.unescape(m.group(1))
                st.append(cur)
            elif t.startswith("<br"):
                out.append({**st[-1], "t": "", "br": True})
            elif t.startswith("</") and len(st) > 1:
                st.pop()
            continue
        out.append({**st[-1], "t": html.unescape(tok)})
    return out


class Rec(dict):
    pass


def P(s, st=gr.B):
    kind = {"h1": "h1", "h2": "h2", "ti": "title", "su": "subtitle", "r": "ref", "cap": "cap", "c2": "cap"}.get(getattr(st, "name", "b"), "p")
    return Rec(type=kind, runs=runs(s))


def heads(h):
    return [P(h[0], gr.H1), P(h[1], gr.H2)] if isinstance(h, tuple) else [P(h, gr.H2)] if h else []


N = {"t": 0, "f": 0}


def tbl(rows, widths, cap=None, head=None, n=None, small=False):
    out = list(heads(head))
    if cap:
        N["t"] += 1
        out.append(Rec(type="cap", runs=[{"t": f"Table {N['t']}. ", "b": True}] + runs(cap)))
    out.append(Rec(type="table", widths=widths, small=small, rows=[[runs(c) for c in r] for r in rows]))
    return out


def fig(path, cap, width=1.0, head=None, n=None):
    N["f"] += 1
    return [*heads(head), Rec(type="fig", path=str(path), width=width), Rec(type="cap", figure=True, runs=[{"t": f"Figure {N['f']}. ", "b": True}] + runs(cap))]


class Mark:
    page = 0

    def __new__(cls):
        return Rec(type="mainend")


class Doc:
    page, story = 0, None

    def __init__(self, *a, **k):
        pass

    def build(self, s, **k):
        Doc.story = s


def spec() -> list[dict]:
    gr.P, gr.heads, gr.tbl, gr.fig, gr.Mark, gr.SimpleDocTemplate = P, heads, tbl, fig, Mark, Doc
    gr.code = lambda text, wrap=116: Rec(type="code", lines=text.splitlines())
    gr.PageBreak = lambda: Rec(type="pagebreak")
    gr.build(out=Path("/tmp/servicemate_spec_only.pdf"))
    flat = []
    for x in Doc.story:
        flat += x if isinstance(x, list) else [x] if isinstance(x, Rec) else []
    title = lambda x: "".join(r["t"] for r in x.get("runs", []))  # noqa: E731
    i = next(k for k, x in enumerate(flat) if x["type"] == "h1" and title(x).startswith("Appendix F"))
    flat.insert(i, Rec(type="landscape"))
    j = next(k for k, x in enumerate(flat) if x["type"] == "h1" and title(x) == "References")
    flat.insert(j, Rec(type="portrait"))
    return [x for k, x in enumerate(flat) if not (x["type"] == "pagebreak" and k + 1 < len(flat) and flat[k + 1]["type"] in ("landscape", "portrait"))]


def main(out=ROOT / "reports" / "ServiceMate_Final_Project_Report.docx") -> None:
    js = Path(__file__).with_name("render.js")
    sp = out.with_suffix(".spec.json")
    sp.write_text(json.dumps(spec(), ensure_ascii=False), encoding="utf-8")
    subprocess.run(["node", str(js), str(sp), str(out), "ServiceMate · Group 139 · V31"], check=True)
    sp.unlink()
    print("Wrote", out)
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out.parent), str(out)], check=True, capture_output=True)
        out.with_suffix(".pdf").replace(out.parent / "report.pdf")    # the one submitted report
        print("Wrote", out.parent / "report.pdf")
    else:
        print("LibreOffice not found: open the .docx in Word and use File > Save As > PDF.")


if __name__ == "__main__":
    main()
