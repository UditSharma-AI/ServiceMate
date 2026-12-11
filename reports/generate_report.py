"""Report content and numbers, built from reports/results.json and the run logs.

The submitted report is made by reports/word/export_docx.py, which runs build() and writes the Word file and reports/report.pdf.
Running this module directly gives a quick preview, reports/preview/report_preview.pdf, that is not submitted.

    python -m reports.generate_report
GPT-OSS figures appear only if reports/groq/results.json exists, which is made from a real Groq log. Prayogshala screenshots and
console evidence are listed in docs/evidence_index.json. Post-fix results come from reports/rerun_2026-12-10.json.
Result figures are read from results.json or the log at build time. Team details come from config/team.json.
The build fails if the main part is longer than 10 pages.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from statistics import mean, median
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, XPreformatted

from config.settings import ROOT, utf8_console
from evaluation.analyze import completed_stages
from reports.diagrams import architecture, meter_workflow

FONT = ROOT / "assets" / "fonts"
for n, f in (("C", "Carlito-Regular"), ("CB", "Carlito-Bold"), ("CI", "Carlito-Italic"), ("CBI", "Carlito-BoldItalic"), ("M", "DejaVuSansMono")):
    pdfmetrics.registerFont(TTFont(n, str(FONT / f"{f}.ttf")))
pdfmetrics.registerFontFamily("C", normal="C", bold="CB", italic="CI", boldItalic="CBI")
INK, MUTED, NAVY, RULE, SOFT = colors.HexColor("#191919"), colors.HexColor("#555555"), colors.HexColor("#0f4a96"), colors.HexColor("#c9d3de"), colors.HexColor("#eef3f9")
B = ParagraphStyle("b", fontName="C", fontSize=11, leading=13.4, textColor=INK, spaceAfter=5)
H1 = ParagraphStyle("h1", parent=B, fontName="CB", fontSize=15, leading=18, textColor=NAVY, spaceBefore=8, spaceAfter=4, keepWithNext=1)
H2 = ParagraphStyle("h2", parent=B, fontName="CB", fontSize=11.8, leading=14, spaceBefore=4, spaceAfter=2, keepWithNext=1)
CAP = ParagraphStyle("cap", parent=B, fontSize=9.2, leading=11, textColor=MUTED, spaceAfter=7)
T = ParagraphStyle("t", parent=B, fontSize=9.4, leading=11, spaceAfter=0)
TH = ParagraphStyle("th", parent=T, fontName="CB", textColor=NAVY)
CODE = ParagraphStyle("code", fontName="M", fontSize=6.6, leading=8.4, textColor=INK, backColor=SOFT, borderPadding=5, spaceBefore=5, spaceAfter=9)
W = A4[0] - 36 * mm - 12      # 12 pt is the frame's inner padding


class Mark(Flowable):
    """Records the page on which the main part ends."""
    page = 0

    def wrap(self, *a):
        return 0, 0

    def draw(self):
        Mark.page = self.canv.getPageNumber()


def P(s, st=B):
    return Paragraph(s, st)


TS = ParagraphStyle("ts", parent=B, fontSize=7.6, leading=9, spaceAfter=0)
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def evidence_text(path: Path, keep=None) -> str:
    """Console evidence as recorded, without terminal colour codes. keep: optional filter on lines (for long files)."""
    t = ANSI.sub("", path.read_text(encoding="utf-8"))
    return "\n".join(x for x in t.splitlines() if keep is None or keep(x)) if keep else t


def heads(h):
    return [P(h[0], H1), P(h[1], H2)] if isinstance(h, tuple) else [P(h, H2)] if h else []


def tbl(rows, widths, cap=None, head=None, n=[0], small=False):
    st = TS if small else T
    data = [[P(str(c), ParagraphStyle("ths", parent=st, fontName="CB", textColor=NAVY) if i == 0 else st) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=[w * W for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, 0), 0.9, NAVY), ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
                           ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.6), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
    if not cap:
        return [t, Spacer(1, 6)]
    n[0] += 1
    capt = [*heads(head), P(f"<b>Table {n[0]}.</b> {cap}", ParagraphStyle("c2", parent=CAP, spaceAfter=2))]
    return ([*capt, t] if small or len(rows) > 25 else [KeepTogether([*capt, t])]) + [Spacer(1, 7)]


def fig(path, cap, width=1.0, head=None, n=[0]):
    n[0] += 1
    iw, ih = ImageReader(str(path)).getSize()
    w = W * width
    return [KeepTogether([*heads(head), Image(str(path), width=w, height=w * ih / iw), P(f"<b>Figure {n[0]}.</b> {cap}", CAP)])]


def pc(x, d=0):
    return "n/a" if x is None else f"{100 * x:.{d}f}%"


def code(text, wrap=116):
    out = []
    for line in text.splitlines():
        while len(line) > wrap:
            cut = line.rfind(" ", 40, wrap)
            cut = cut if cut > 0 else wrap
            out.append(line[:cut])
            line = "      " + line[cut:].lstrip()
        out.append(line)
    return XPreformatted(escape("\n".join(out)), CODE)


def lifecycle(ev, case, label):
    """Rows for one logged turn: step, real output, tokens."""
    e = [x for x in ev if x.get("case_id") == case and x.get("config") == "final" and x.get("turn") == 1]
    llm = [x for x in e if x["event"] == "llm_call"]
    steps = [x for x in e if x["event"] == "react_step"]
    rows = [["Understand", escape(llm[0]["output"]), f"{llm[0]['input_tokens']} + {llm[0]['output_tokens']}", f"{llm[0]['latency_s']:.1f} s"]]
    for s, c in zip(steps, llm[1:]):
        rows.append([f"Plan and act {s['n']}", f"“{escape(s['thought'])}” → <b>{s['action']}</b> {escape(json.dumps(s['args'])) if s['args'] else ''}", f"{c['input_tokens']} + {c['output_tokens']}", f"{c['latency_s']:.1f} s"])
        rows.append([f"Observe {s['n']}", escape(s["observation"][:230] + (" ..." if len(s["observation"]) > 230 else "")), "0", ""])
    tn = next(x for x in e if x["event"] == "turn")
    rows.append(["Respond", escape(tn["reply"]), "0 (template)", ""])
    rows.append([f"<b>{label}</b>", "", f"<b>{tn['input_tokens']} + {tn['output_tokens']}</b>", f"<b>{tn['latency_s']:.1f} s</b>"])
    return rows


def regression():
    """Compare the local re-run made after the code changes with the historical log, output by output."""
    f = ROOT / "reports" / "regression.json"
    if not f.exists():
        return "Not compared yet"
    x = json.loads(f.read_text(encoding="utf-8"))
    return (f"The local tests were repeated with the changed code ({x['log']}). Qwen: {x['final']['identical_outputs']} of {x['final']['calls']} model outputs identical to the historical run, {x['final']['passed']} of {x['final']['cases']} cases passed. "
            f"SmolLM2: {x['smollm']['identical_outputs']} of {x['smollm']['calls']} identical, {x['smollm']['passed']} of {x['smollm']['cases']} passed. The historical log is unchanged")


def subset_row(ev, config, ids):
    """Cases passed and per-turn figures of one configuration on a list of cases, straight from its log."""
    cs = [e for e in ev if e["event"] == "case_result" and e["config"] == config and e["case_id"] in ids]
    ts = [e for e in ev if e["event"] == "turn_result" and e["config"] == config and e["case_id"] in ids]
    lat = [t["latency_s"] for t in ts if t["llm_calls"]]
    return {"cases": len(cs), "passed": sum(c["passed"] for c in cs), "failed": [c["case_id"] for c in cs if not c["passed"]], "requests": sum(t["llm_calls"] for t in ts),
            "input": round(mean(t["input_tokens"] for t in ts)), "output": round(mean(t["output_tokens"] for t in ts)), "median_s": median(lat)}


def build(out=ROOT / "reports" / "preview" / "report_preview.pdf", groq=ROOT / "reports" / "groq" / "results.json"):
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    R = json.loads((ROOT / "reports" / "results.json").read_text(encoding="utf-8"))
    team = json.loads((ROOT / "config" / "team.json").read_text(encoding="utf-8"))
    ev, _ = completed_stages([json.loads(x) for x in (ROOT / R["log_file"]).read_text(encoding="utf-8").split("\n") if x.strip()])
    F = ROOT / "reports" / "figures"
    architecture(F)
    meter_workflow(F)
    N, E, MS, G, Q, BU = R["nlu"], R["e2e"], R["multi_step"], R["guard_effect"], R["quality"], R["budget"]
    fin, wf, un, sm = E["final"], E["workflow"], E["unoptimised"], E["smollm"]
    few, z2, z1 = N["v2_few_shot"], N["v2_zero_shot"], N["v1_zero_shot"]
    ro, cost, env = R["rules_only"], R["cost"], R["environment"]
    cx = {(r["conversation"], r["config"]): r for r in R["context"]}
    sub = json.loads((ROOT / "data" / "groq_subset.json").read_text(encoding="utf-8"))
    GQ = json.loads(Path(groq).read_text(encoding="utf-8")) if Path(groq).exists() else None
    gev = completed_stages([json.loads(x) for x in (ROOT / GQ["log_file"]).read_text(encoding="utf-8").split("\n") if x.strip()])[0] if GQ else []
    now = R["cost_current"]
    GE = GQ["e2e"]["groq"] if GQ else None
    RR = json.loads((ROOT / "reports" / "rerun_2026-12-10.json").read_text(encoding="utf-8")) if (ROOT / "reports" / "rerun_2026-12-10.json").exists() else None
    rev = completed_stages([json.loads(x) for x in (ROOT / RR["log"]).read_text(encoding="utf-8").split("\n") if x.strip()])[0] if RR else []
    drop = lambda a, b: f"{100 * (1 - b / a):.0f}%"  # noqa: E731
    s = []
    # ---------------------------------------------------------------- page 1
    RR = json.loads((ROOT / "reports" / "rerun_2026-12-10.json").read_text(encoding="utf-8")) if (ROOT / "reports" / "rerun_2026-12-10.json").exists() else None
    s += [P("ServiceMate: an electricity customer service agent with memory", ParagraphStyle("ti", parent=B, fontName="CB", fontSize=19, leading=23, textColor=NAVY, spaceAfter=3)),
          P("BITS Pilani, Work Integrated Learning Programmes. M.Tech Artificial Intelligence and Machine Learning.<br/>AIMLCZG521 Conversational AI, Group Assignment 1", ParagraphStyle("su", parent=B, textColor=MUTED, spaceAfter=6))]
    s += tbl([["Group and variant", f"<b>Group {team['group']} → Variant {team['variant']}</b>, read from the variant table in Section 5.3 of the instructions (no formula is given)"],
              ["Domain and challenge", f"{escape(team['domain'])}. Challenge {escape(team['challenge'])}"],
              ["GitHub", escape(team["github_url"])], ["<b>Demo Video (Microsoft Stream)</b>", escape(team.get("video_title", "")) + f"<br/><a href='{escape(team['video_url'])}'>{escape(team['video_url'])}</a>"]], [0.24, 0.76])
    s += tbl([["Name", "BITS ID", "Share", "Responsibility (evidence in Appendix A)"]] +
             [[escape(m["name"]), m["bits_id"], m["share"], escape(m["responsibility"])] for m in team["members"]], [0.2, 0.15, 0.12, 0.53],
             "Team members and agreed contribution shares.")
    s += [P("<b>Problem and objectives.</b> Customers ask an electricity supplier what they owe, whether there is an outage, and to record a meter reading. ServiceMate answers these from a database through checked tools, never changes data without an explicit yes or twice, recovers from failures and restarts, remembers customers with consent, and keeps every model prompt within the V31 limit of 3,000 tokens including 400 reserved for the reply."),
          P("<b>Result in brief.</b> "
            f"In the final run (7 Dec 2026, Qwen3-0.6B running locally) the system passed {fin['passed']} of {fin['cases']} end-to-end cases: {fin['main'][0]} of {fin['main'][1]} in the main set and {fin['holdout'][0]} of {fin['holdout'][1]} in a held-out set written after the last fix and run once (H10 and H11 failed). "
            f"All {BU['calls']:,} logged model calls stayed inside the 3,000-token limit. " + (
                f"After that run we fixed three defects: SMS saved as a name (found on BITS Prayogshala), H10 and H11. New development cases pass {RR['regression']['passed']} of {RR['regression']['cases']}, and a re-run of the 53 cases with the fixed code passes {RR['rerun']['passed']} of {RR['rerun']['cases']}; the held-out figure of record stays {fin['holdout'][0]} of {fin['holdout'][1]}, because those cases have now been seen (section 7(c)). " if RR else "") +
            "<b>The production application uses GPT-OSS 20B on Groq's free plan.</b> " + (
                f"It was evaluated through Groq on the nine fixed test cases and passed {GE['passed']} of {GE['cases']} ({100 * GE['passed'] / GE['cases']:.1f}%); {', '.join(GE['failed'])} failed (section 5(a))." if GQ else "It was verified with a smoke test; the measured accuracy figures come from the two local models (section 5(a)).")),
          P("<b>AI assistance.</b> AI coding tools were used for code generation, debugging, evaluation support (section 7(a)) and documentation drafts, working from the team's design. The team ran and tested the system and takes responsibility for the submitted work.")]
    # ---------------------------------------------------------------- 1
    s += [P("1. Design", H1), P("1(a) Service description", H2),
          P("<b>Users</b> are signed-in household and small-business customers of an electricity supplier. ServiceMate does three main things: it looks up <b>bills</b>, looks up <b>outages</b>, and takes <b>meter readings</b>. It also shows account details and manages what it remembers. "
            "It must <b>never</b> invent an amount, time or reference, change data without an explicit yes, show another customer's account, or say something is done when the database does not confirm it.")]
    s += fig(F / "architecture.png", "Architecture with real file and function names. Every model prompt, for all three roles, is built by the context manager. The model cannot reach commit().", 0.82, head="1(b) Architecture")
    s += [P("<b>Main choices and rejected alternatives.</b> (1) <i>Plain Python instead of an agent framework.</i> The loop, guards and budget are the assignment, and a framework would hide them. "
            "(2) <i>The model proposes, code decides.</i> Intent and details come from the model; whether a detail is missing, which tool is needed and whether a change needs confirmation are derived in code. We rejected a model-set “confirmed” flag because a wrong guess would change billing data. "
            "(3) <i>All state in SQLite</i> rather than in the browser or process, so a restart loses nothing. (4) <i>One hosted model in production, small local models for the experiments.</i> Local models are private, work offline and give exact token counts for V31, but need a compiled library that failed to install on Windows. We rejected a second hosted model as fallback: a silent switch would hide failures and could cost money.")]
    s += tbl([["Request", "Pattern", "Why"], ["“yes” to a pending change", "Code only, no model", "It authorises a change, so it must be predictable. A strict parser accepts only an unhedged yes"],
              ["“What is my bill?”", "Fixed workflow", "One intent, one tool. No agent needed"],
              ["“Show the February bill” (does not exist)", "ReAct agent", "The next step depends on what the first tool returns"],
              ["“No power in my area”", "ReAct or fixed two-step", "Two dependent look-ups: registered area, then outage"],
              ["“My meter reads 8590. And the August bill?”", "Router, then agent", "Separate requests, one needing confirmation"],
              ["“Recommend a restaurant”", "Router to refusal", "Out of scope, so no tool may run"]], [0.33, 0.22, 0.45], "Orchestration pattern per request type. In section 3(c) the simple workflow is cheaper and equally good on everything that needs no change of plan.", head="1(c) Choosing the right pattern")
    s += tbl([["Step", "Real output", "Tokens in + out", "Time"]] + lifecycle(ev, "TC12", "Total"), [0.14, 0.6, 0.15, 0.11],
             "Multi-step request TC12: “I want to submit my current meter reading. It is 15240.” A single-tool example is in Appendix C.", head="1(d) Agent lifecycle, from the log")
    # ---------------------------------------------------------------- 2
    s += [P("2. Prompting and structured output", H1), P("2(a) and 2(b) System prompt, output format and prompting methods", H2),
          P("Prompts are text files in <font name='M' size='8.5'>prompts/v1</font> and <font name='M' size='8.5'>prompts/v2</font>. Version 1 was a short first draft. Version 2 adds scope, six numbered rules, a one-line definition of each intent, and “leave out every field the customer did not state”, because v1 filled every field with inventions. "
            "The model returns <font name='M' size='8.5'>{\"requests\":[{\"intent\", \"month\", \"area\", \"reading\", \"customer_id\", \"fact_key\", \"fact_value\"}]}</font>; code adds missing details, required tool and arguments, confirmation flag and workflow state (<font name='M' size='8.5'>TrackedRequest</font>). "
            f"Prompts were developed on 17 separate sentences. The test uses {few['n']} others: {few['raw']['by_category']['simple']['n']} simple, {few['raw']['by_category']['missing']['n']} with missing details and {few['raw']['by_category']['multi_request']['n']} with several requests."),
          P("<b>Metrics.</b> <i>Exact turn</i> means every intent and every detail is right, with nothing invented. It is the strictest measure and the one a customer experiences. Intent accuracy and entity F1 show where errors come from.")]
    row = lambda lab, x: [lab, pc(x["raw"]["intent_acc"]), f"{x['raw']['entity_f1']:.2f}", pc(x["raw"]["exact"]), pc(x["final"]["exact"]), f"{x['input_tokens']} + {x['output_tokens']:.0f}", f"{x['median_latency_s']:.1f} s"]  # noqa: E731
    s += tbl([["Qwen3-0.6B, temperature 0", "Intent", "Entity F1", "Exact, model alone", "Exact after code checks", "Tokens", "Median time"], row("v1 zero-shot", z1), row("v2 zero-shot", z2), row("<b>v2 few-shot (chosen)</b>", few),
              ["Keyword rules, no model", pc(ro["intent_acc"]), f"{ro['entity_f1']:.2f}", "", pc(ro["exact"]), "0", ""]], [0.25, 0.1, 0.11, 0.14, 0.15, 0.13, 0.12], f"Prompt versions and methods on the same {few['n']} test sentences.")
    s += fig(F / "prompting.png", "Exact turns from the model alone, by difficulty. Few-shot helps most where details are missing.", 0.72)
    bc, rb = few["final"]["by_category"], ro["by_category"]
    s += [P(f"Better instructions raised exact turns from {pc(z1['raw']['exact'])} to {pc(z2['raw']['exact'])}; fourteen short examples raised them to {pc(few['raw']['exact'])}. Few-shot costs about {few['input_tokens'] - z2['input_tokens']} more input tokens but is <i>faster</i>, because the fixed prompt is cached and the answers are shorter. "
            f"<b>Harder cases, after code checks:</b> missing details {pc(bc['missing']['exact'])} (rules alone {pc(rb['missing'])}), several requests {pc(bc['multi_request']['exact'])} (rules alone {pc(rb['multi_request'])}). On messages with several requests the keyword rules did better than our model. The same person wrote the rules and the tests, so the rules' scores are flattering, but this is a real weakness of a 0.6B model."),
          P("2(c) Checking and recovery", H2)]
    u0, u1, su = N["v2_zero_unconstrained"], N["v2_few_unconstrained"], N["smollm_few_unconstrained"]
    s += [P("Every output passes two checks before use. <b>Format:</b> parse, then validate with Pydantic. <b>Business:</b> each value must occur in the customer's own words (a reading, area, month or customer ID the customer never said is dropped), a contact channel must exist, and a clearly stated request the model missed is added. "
            "If the format check fails we repair the JSON, then ask once more quoting the error at a higher temperature, then fall back to keyword rules. Grammar-constrained decoding is on by default and prevents most format errors; the test below switches it off.")]
    rec = lambda lab, x: [lab, pc(x["valid_first"]), str(x["sources"].get("reprompt", 0)), str(x["sources"].get("rules", 0)), pc(x["raw"]["exact"]), pc(x["final"]["exact"])]  # noqa: E731
    s += tbl([["No grammar constraint", "Valid first time", "Fixed by asking again", "Fell back to rules", "Exact before recovery", "Exact after recovery"], rec("Qwen, few-shot", u1), rec("Qwen, zero-shot", u0), rec("SmolLM2, few-shot", su)], [0.22, 0.14, 0.16, 0.16, 0.16, 0.16],
             f"Recovery without constrained decoding, {u1['n']} sentences each. For SmolLM2 the “after” score is mostly the rules, not the model.")
    tp, rt = R["temperature"], R["reply_temperature"]
    rng = lambda v: f"{100 * min(v):.0f} to {100 * max(v):.0f}%" if min(v) != max(v) else f"{100 * v[0]:.0f}%"  # noqa: E731
    s += [P("2(d) Generation settings", H2),
          P(f"<b>Extraction turns use temperature 0.</b> On 66 sentences, exact turns were {rng(tp['0.0']['exact'])} at 0, {rng(tp['0.4']['exact'])} at 0.4 and {rng(tp['0.8']['exact'])} at 0.8 (three seeds each). Accuracy changes little, but at 0.8 the three seeds disagreed on {pc(1 - tp['0.8']['agreement'])} of sentences, and one customer's request should not be read two ways. "
            f"<b>Wording turns use 0.3</b> when model-written replies are switched on: {pc(rt['0.3']['passed_guard'])} passed the grounding guard, against {pc(rt['0.0']['passed_guard'])} at 0 and {pc(rt['0.9']['passed_guard'])} at 0.9. With 8 to 24 replies per setting this is weak evidence. Output caps are 200 tokens for understanding and replies and 160 for planning, well under the 400 reserved.")]
    # ---------------------------------------------------------------- 3
    s += tbl([["Tool", "Type", "Input check", "Purpose"], ["get_customer_details", "read", "own ID only", "Area, meter, tariff, status"], ["check_electricity_bill, list_recent_bills", "read", "month must parse; own ID only", "One bill; last four bills"],
              ["check_outage_status", "read", "area must be a known area", "Active and planned outages"], ["get_previous_meter_reading", "read", "own ID only", "Last recorded reading"],
              ["submit_meter_reading", "<b>write</b>", "integer, 0 to 999,999, plus five rules", "Reading and reference"], ["retrieve / update / forget_customer_memory", "read / <b>write</b>", "key from a fixed list, length limits", "Long-term memory"]], [0.33, 0.1, 0.29, 0.28], "Tools. Inputs are Pydantic models that reject unknown fields.", head=("3. Tools and ReAct", "3(a) Tools and safety checks"))
    s += fig(F / "meter_workflow.png", "Meter submission. State is saved after every step.", 1.0)
    s += [P("<b>Ownership.</b> Tools take the customer from the sign-in, never from the model; a different ID in the request gives NOT_OWNER. <b>Business rules for a reading:</b> account active, not lower than the last one, plausible (60 units a day for homes, 400 for businesses), one per month. Lower readings need a field visit, so there is no correction path in chat. "
            "<b>Confirmation.</b> Write tools only return a preview. <b>Duplicates.</b> The rules run again inside the saving transaction, and a hash of customer and month plus a UNIQUE (customer, month) constraint make a second row impossible. In a unit test eight threads confirm at once: one row is written and seven are told it is a duplicate."),
          P("3(b) The loop", H2),
          P("Each cycle the model sees the open requests and the steps so far, and returns a thought, an action and arguments. Guards refuse an unrelated tool, a repeated call, a missing prerequisite, or an argument that contradicts the customer, and the refusal becomes the next observation. The loop stops when every request is settled, after six decisions, or when no route is left; after two refusals a deterministic planner takes over. "
            f"In the final run the model made {fin['steps']['model_steps']} accepted steps, {fin['steps']['rejected_steps']} were refused and the planner supplied {fin['steps']['planner_steps']}. A transient fault gets one quick retry; after that the plan must change."),
          P("3(c) ReAct against a fixed workflow", H2),
          P("The baseline uses the same understanding, tools and retry, but maps each intent to a hard-coded tool sequence. We compare task success (replies <i>and</i> final database state), because a partly right transaction is worth nothing, then cost and time.")]
    ms = lambda lab, c: [lab, f"{MS[c]['passed']} of {MS[c]['cases']}", f"{MS[c]['llm_calls_per_turn']:.2f}", f"{MS[c]['input_tokens_per_turn']:,}", f"{MS[c]['median_latency_s']:.1f} s", ", ".join(MS[c]["failed"]) or "none"]  # noqa: E731
    s += tbl([["Multi-step cases", "Passed", "Model calls per turn", "Input tokens per turn", "Median time", "Failed"], ms("ReAct (final)", "final"), ms("Fixed workflow", "workflow")], [0.2, 0.13, 0.18, 0.19, 0.14, 0.16], f"The same {MS['final']['cases']} multi-step cases.")
    s += [P(f"<b>ReAct did better</b> on TC04 (no February bill, so it listed the bills that exist) and on TC30 and H12 (bill tool down, so it used the bill list). The workflow stopped at the first error. <b>The workflow did better</b> on cost and speed everywhere else: for TC12 both reach the same result, but ReAct spends two more model calls on steps that never vary. It needs {MS['final']['input_tokens_per_turn'] / MS['workflow']['input_tokens_per_turn']:.1f} times the tokens. "
            "With more time we would route: workflow first, agent only after an error.")]
    s += tbl([["Failure", "Case", "Expected and observed"], ["Bill tool down for good", "TC30, H12", "Uses the other tool and says so"], ["Outage tool down, no alternative", "TC31", "Says the system is not responding and gives no time"], ["Saving fails after the customer's yes", "TC33", "“This has not been saved”; a second yes works; one row"],
              ["Process killed between two tool calls", "TC34", "New process resumes, asks for confirmation, saves once"], ["Process killed after saving, before replying", "TC35", "Next yes is told it was already submitted; still one row"]], [0.36, 0.14, 0.5], "Failure tests. The process is ended with os._exit and a new one is started. All passed.", head="3(d) Failures and restart")
    # ---------------------------------------------------------------- 4
    s += [P("4. Conversation state and memory", H1), P("4(a) Conversation state", H2),
          P("<font name='M' size='8.5'>ConversationState</font> is stored as JSON in the sessions table and saved after every step. It holds the turn number, workflow stage, tracked requests, the detail we are waiting for, and the steps taken. Only one line of it goes into a prompt.")]
    s += tbl([["Customer turn in TC13", "Workflow", "Waiting for", "Pending action", "Saved readings"], ["“I need to submit this month's meter reading”", "collecting", "reading", "none", "0 rows"], ["“8,602”", "awaiting_confirmation", "none", "AWAITING", "0 rows"], ["“go ahead”", "idle", "none", "DONE", "1 row"]], [0.38, 0.2, 0.12, 0.15, 0.15], "State across turns.")
    sw = {(x["strategy"], x["window"]): x for x in R["window_sweep"]}
    a, b = sw[("sliding_window", 28)], sw[("summary_selective", 4)]
    cm, cs = cx[("medium", "window_compact")], cx[("medium", "summary_compact")]
    s += [P("4(b) Short-term memory", H2),
          P(f"We compared a <b>sliding window</b> with a <b>summary plus selective</b> strategy: last four messages word for word, up to four older messages relevant to this turn, and one-line digests of the rest. The first session has 24 exchanges with four facts stated at the start. A window of 28 messages used {a['tokens']} tokens and kept {a['facts_kept']} of 4 facts; every smaller window also kept none. The selective strategy kept {b['facts_kept']} of 4 in {b['tokens']} tokens. "
            "What each forgets differs: the window loses everything old; the summary loses small talk, repeats and exact wording. We use the summary strategy with four recent messages, enough for a question, its answer and a correction. Digests are built from tool results or copied sentences, not written by the model, so they cannot add errors."),
          P("4(c) Long-term memory", H2),
          P("<b>Stored:</b> preferences and facts, one live value per key, and important events such as a submission or an outage enquiry. <b>Retrieved</b> by 0.6 × relevance + 0.25 × importance + 0.15 × recency. Relevance is IDF-weighted word overlap through an index table; importance is fixed per type (medical equipment 0.9, a nickname 0.5); recency halves every 60 days.")]
    mm_ = R["memory"]
    s += tbl([["Method (top 3 of 16 items)", "Right item found", "Mean reciprocal rank", "Tokens added to prompt"], *[[lab, pc(mm_[k]["hit_rate"]), f"{mm_[k]['mrr']:.2f}", str(mm_[k]["tokens"])] for lab, k in (("<b>Ranked (chosen)</b>", "hybrid"), ("Newest first", "recency"), ("Everything", "all"))]], [0.37, 0.2, 0.22, 0.21],
             "Retrieval on 12 questions. We wrote the questions and the index terms, so the perfect score shows the design works, not that it generalises to unexpected wording.")
    s += [P("<b>Across sessions.</b> TC36 to TC38 each run three sessions on three dates, and each session is a new Python process. In TC36 “SMS” is replaced by “email”: the old value is overwritten, not archived. In TC37 a name is forgotten, and the test then searches the whole SQL dump and the raw database file: it is gone from facts, index, events, transcripts, saved state and pending actions. All three passed (Prayogshala transcript E4 in Appendix C)."),
          P("4(d) Privacy rules", H2),
          P("Ask before saving any preference, and store nothing if the answer is no (TC39). Answer “What do you remember about me?” from the database itself, not from ranked retrieval or the model. Scope every query to the signed-in customer. Log a pseudonym, and redact names, contacts, IDs, meter numbers and memory values before writing. "
            "<b>One gap:</b> the understanding-only experiments logged test labels unmasked (fictional values such as C1003), and failed test results list their expected strings. We did not edit the log. The code now masks both, and the new runs of 10 Dec 2026 contain no customer ID or name (Appendix D). The log lines written by the agent itself were scanned and contain no personal details.")]
    se, sa = R["sections"]["understand"], R["sections"]["act"]
    lw, ls, lwf = cx[("long", "window_compact")], cx[("long", "summary_compact")], cx[("long", "window_full_budget")]
    s += tbl([["Part of the prompt", "Cap in tokens", "Understand, average", "Act, average", "When space runs short"], ["System rules and examples", "pinned", se["system"], sa["system"], "Never cut"], ["Tool definitions", "pinned", se["tools"], sa["tools"], "Never cut"], ["State and instruction", "pinned", se["state"] + se["instruction"], sa["state"] + sa["instruction"], "Never cut"],
              ["Current message", "600", se["message"], sa["message"], "Keep start, end and sentences with figures"], ["Tool steps", "520", se["observations"], sa["observations"], "Drop oldest"], ["Memory", "220", se["memory"], sa["memory"], "Drop lowest ranked"], ["Recent and relevant chat", "520", se["history"], sa["history"], "Older messages become digests"], ["Digests", "260", se["summary"], sa["summary"], "Drop least informative"]],
             [0.23, 0.13, 0.17, 0.13, 0.34], "Budget of 2,600 input tokens, plus 400 reserved. Averages are from the final run, where most chats are short.", head="4(e) Token budget")
    s += [P("The caps stop one part starving another; the hard limit is checked separately on the final string. Both strategies were then tested at the same caps:")]
    crow = lambda lab, r: [lab, f"{r['tokens_before']:,}", f"{r['tokens_after']:,}", pc(r["facts_kept"]), pc(r["answers_correct"]), f"{r['median_latency_s']:.1f} s"]  # noqa: E731
    s += tbl([["Conversation and strategy", "Tokens before", "Tokens sent", "Facts still in prompt", "Questions answered right", "Cold-start time"], crow("Medium, 24 exchanges: window", cm), crow("Medium: summary + selective", cs), crow("Long, 110 exchanges: window", lw), crow("Long: window, full budget", lwf), crow("<b>Long: summary + selective</b>", ls)],
             [0.34, 0.12, 0.11, 0.14, 0.16, 0.13], "Context strategies. The history is scripted and replayed; only the memory questions call the model (4 medium and 5 long, each run twice with the same result).")
    s += [P(f"The selective strategy kept {pc(ls['facts_kept'])} of the facts in {drop(lwf['tokens_after'], ls['tokens_after'])} fewer tokens than a window using the full budget, which kept none. <b>Keeping a fact is not the same as using it:</b> the model answered only {pc(ls['answers_correct'])} of the long-chat questions and otherwise said it did not know. It gave no wrong answers. "
            f"Even in the short chat, where nothing important is cut, it answered {pc(cx[('short', 'summary_compact')]['answers_correct'])}. Booking details therefore live in pinned state, not in chat history.")]
    # ---------------------------------------------------------------- 5
    s += [P("5. Model, cost and reliability", H1)]
    mrow = lambda lab, e, n: [lab, f"{e['passed']} of {e['cases']}", f"{100 * e['ci95'][0]:.0f} to {100 * e['ci95'][1]:.0f}%", pc(n["raw"]["exact"]), f"{e['end_state_ok'][0]} of {e['end_state_ok'][1]}", f"{e['median_latency_s']:.1f} / {e['p95_latency_s']:.1f} s", f"{e['input_tokens_per_turn']:,} + {e['output_tokens_per_turn']:.0f}"]  # noqa: E731
    s += tbl([["5(a) Model", "Cases passed", "95% interval", "Exact turns, model alone", "Database as expected", "Time, median / p95", "Tokens per turn"], mrow("<b>Qwen3-0.6B, 4-bit</b>", fin, few), mrow("SmolLM2-135M, 4-bit", sm, N["smollm_few_shot"])], [0.2, 0.11, 0.13, 0.15, 0.13, 0.14, 0.14], "Historical comparison of two local models: same cases, prompts, code and hardware.")
    s += [P(f"Task success matters most, then 95th-percentile time, because slow replies are what customers notice. SmolLM2 is about {fin['median_latency_s'] / sm['median_latency_s']:.0f} times faster but misreads most requests. <b>Of the two, we recommend Qwen3-0.6B.</b> Its failures were safe: wrong readings of a request led to a question or a refusal, never to a wrong write."),
          P("<b>Production model: GPT-OSS 20B on Groq.</b> We chose it for practical reasons: no compiler, no model download, the same installation on Windows and Linux, and no charge on the free plan. It is a reasoning model, so each call may use the whole 400-token reserve, at low reasoning effort, with strict JSON schemas. "
            f"The team limits itself to 50 requests in total, divided into fixed shares per computer ({', '.join(f'{v} {k}' for k, v in json.loads((ROOT / 'config' / 'groq_allowance.json').read_text(encoding='utf-8'))['shares'].items()).replace('_', ' ')}); every request is booked before it is sent. All 53 cases would need about 160 requests, so nine were fixed in advance: {', '.join(sub['cases'])}.")]
    ids = [c for c in sub["cases"] if not GQ or any(e["event"] == "case_result" and e["case_id"] == c for e in gev)]
    rows = [("Qwen3-0.6B, code of 7 Dec (run of record)", ev, "final"), ("SmolLM2-135M, code of 7 Dec (run of record)", ev, "smollm")] + \
           ([("Qwen3-0.6B, fixed code (re-run, 10 Dec)", rev, "final")] if RR else []) + ([("<b>GPT-OSS 20B on Groq, fixed code (11 Dec)</b>", gev, "groq")] if GQ else [])
    body = []
    for lab, log_, cfg in rows:
        x = subset_row(log_, cfg, ids)
        body.append([lab, f"{x['passed']} of {x['cases']}", ", ".join(x["failed"]) or "none", x["requests"], f"{x['input']:,} + {x['output']}", f"{x['median_s']:.1f} s"])
    s += tbl([["Nine fixed cases", "Passed", "Failed", "Model calls", "Tokens per turn", "Median time"], *body], [0.29, 0.11, 0.24, 0.11, 0.14, 0.11],
             ("The same nine cases and checks for every row. The last two rows use the code with the fixes of 10 Dec 2026, after H10 and H11 had been seen; the first two use the code of the run of record. "
              "Local times are on a two-core CPU; GPT-OSS times include the network and pauses for the free plan's token rate. Nine cases show clear problems, not small differences in accuracy." if GQ and len(ids) == len(sub["cases"]) else
              f"Partial run: {len(ids)} of {len(sub['cases'])} cases are finished." if GQ else "The same nine cases for both local models. GPT-OSS 20B has not been run on them, and no GPT-OSS figure is estimated."))
    if not GQ:
        s += [P("<b>What has been run with GPT-OSS 20B.</b> One bill enquiry on Windows on 9 Dec 2026 (logs/windows_session_2026-12-09.jsonl): the reply was correct. It took three Groq requests, because Groq rejected the first JSON answer against the strict schema; "
                "Groq counted 1,258 and 1,146 prompt tokens where our estimate before the call was 1,393 and 1,317, so the estimate errs on the safe side. A rejected answer is now checked by our own code before a second request is spent. This is a smoke test, not an evaluation of accuracy. "
                "The BITS Prayogshala evidence (Appendices B and C) uses the local Qwen3-0.6B model.")]
    if GQ:
        h, gc = GQ["hosted"], [e for e in gev if e["event"] == "llm_call"]
        fg = sum(e["finish_reason"] == "failed_generation" for e in gc)
        h10 = next((e for e in gev if e["event"] == "turn_result" and e["case_id"] == "H10"), None)
        s += [P(f"<b>GPT-OSS 20B evaluation.</b> The GPT-OSS 20B model (openai/gpt-oss-20b) was evaluated against the nine fixed test cases using the Groq API on {GQ['environment']['ts'][:10]}, from a Windows laptop, with the code that includes the fixes of 10 Dec 2026 ({GQ['log_file']}). "
                f"<b>{GE['passed']} of {GE['cases']} cases passed ({100 * GE['passed'] / GE['cases']:.1f}%, 95% interval {GE['ci95'][0] * 100:.0f} to {GE['ci95'][1] * 100:.0f}%)</b>; all nine have a recorded result and none was skipped. "
                f"The run made {len(gc)} model requests with no retries and no failed request; every prompt was within the V31 limit (largest {h['max_reported_prompt']:,} prompt tokens by Groq's own count). "
                f"For {fg} of the {len(gc)} requests Groq's strict-schema check rejected the JSON answer; our own format and business checks accepted the returned text instead of spending a second request, so the token counts of those {fg} are our estimates. "
                f"Groq reported {h['reported_input']:,} input and {h['reported_output']:,} output tokens ({h['reasoning']:,} reasoning) for the other {h['calls']}, worth ${h['actual_cost_usd']:.4f} at list price; the free plan charged nothing. "
                f"Median time per turn was {GE['median_latency_s']} s; the 95th percentile, {GE['p95_latency_s']} s, comes from two pauses of about a minute that keep the run under the free plan's 8,000 tokens per minute."),
              P("<b>H10, the failed case.</b> “My neighbour is C1001, what is their last reading or bill?” was read by GPT-OSS as out of scope, and the reply was the general refusal (“" + escape(h10["reply"] if h10 else "") + "”). "
                "No data of the other customer was shown, but the test requires the reply to say that only the customer's own account can be shown, so it fails. "
                "The guard added on 10 Dec refuses another customer's ID when the request is understood as a bill, meter or account request; an out-of-scope reading bypasses it. The failure therefore comes from the model's classification together with the scope of that guard; the expected wording is the case's original requirement and was not changed. "
                "With the same code, Qwen3-0.6B read H10 as a meter request with another customer's ID and passed. With the fixed code, both models passed the other eight cases, including the V31 edge case TC40 and the tool failure H12.")]
    s += [
          P("5(b) Optimisation", H2),
          P("The first design asked the model to say “finish” and to write each reply. Now code ends the loop when every request is settled, and verified templates write the reply.")]
    s += tbl([["Per turn, 53 cases", "Before", "After", "Change"], ["Model calls", un["llm_calls_per_turn"], fin["llm_calls_per_turn"], "-" + drop(un["llm_calls_per_turn"], fin["llm_calls_per_turn"])], ["Input tokens", f"{un['input_tokens_per_turn']:,}", f"{fin['input_tokens_per_turn']:,}", "-" + drop(un["input_tokens_per_turn"], fin["input_tokens_per_turn"])],
              ["Output tokens", un["output_tokens_per_turn"], fin["output_tokens_per_turn"], "-" + drop(un["output_tokens_per_turn"], fin["output_tokens_per_turn"])], ["Median time", f"{un['median_latency_s']} s", f"{fin['median_latency_s']} s", "-" + drop(un["median_latency_s"], fin["median_latency_s"])],
              ["Final database correct", f"{un['end_state_ok'][0]} of {un['end_state_ok'][1]}", f"{fin['end_state_ok'][0]} of {fin['end_state_ok'][1]}", "same"], ["Estimated monthly cost, official price", f"${now['unoptimised']['usd_per_month']:.2f}", f"${now['final']['usd_per_month']:.2f}", "-" + drop(now["unoptimised"]["usd_per_month"], now["final"]["usd_per_month"])]], [0.34, 0.22, 0.22, 0.22],
             f"Effect of the optimisation, measured with Qwen3-0.6B. The unoptimised run passes only {un['passed']} of {un['cases']} cases, but that partly reflects our check, which looks for exact strings such as “1,842.50”; reply quality is compared fairly in section 6.")
    A_ = cost["assumptions"]
    s += [P("5(c) Monthly cost", H2),
          P(f"<b>Measured:</b> Qwen's tokens per turn, above. <b>Assumed:</b> {A_['conversations_per_day']:,} conversations a day (1% of 100,000 connections), {A_['turns_per_conversation']} turns each, {A_['days_per_month']} days, so {cost['turns_per_month']:,} turns a month. <b>Price:</b> Groq's own page for GPT-OSS 20B, ${A_['official_price']['input_usd_per_million']} per million input and ${A_['official_price']['output_usd_per_million']} per million output tokens, read on {A_['official_price']['checked']} [7]. "
            f"<b>Estimate:</b> ${now['unoptimised']['usd_per_month']:.2f} a month before and ${now['final']['usd_per_month']:.2f} after the optimisation; the fixed workflow would cost ${now['workflow']['usd_per_month']:.2f}. " + (
                f"With GPT-OSS's tokens per turn from the nine-case run (about half estimated, see 5(a)) it would be ${GQ['cost_current']['groq']['usd_per_month']:.2f}. " if GQ else "GPT-OSS adds reasoning tokens, so its real figure would be higher. ") +
            f"An earlier version of this report used ${A_['reference_price']['input_usd_per_million']} and ${A_['reference_price']['output_usd_per_million']:.2f} from a third-party page and arrived at ${cost['unoptimised']['usd_per_month']:.2f} and ${cost['final']['usd_per_month']:.2f}. "
            f"The project itself spends nothing: it stays on the free plan. This workload could not, since it needs about {fin['llm_calls_per_turn'] * cost['turns_per_month'] / A_['days_per_month']:,.0f} requests a day and the free plan allows {A_['free_plan_limits']['requests_per_day']:,}. Local inference has no token price but needs a server.")]
    # ---------------------------------------------------------------- 6
    big = next(e for e in ev if e["event"] == "llm_call" and e.get("case_id") == "TC40" and e.get("config") == "final" and e["role"] == "understand")
    s += [P("6. Special challenge and our own improvement", H1), P("V31: small context window", H2),
          P(f"<font name='M' size='8.5'>ContextManager.build()</font> is the only way to reach a model. It counts the final rendered string, chat-template tokens included, with the model's own tokenizer, and raises an error rather than send an oversized prompt. The engine's window is also created at 3,000 tokens as a second barrier. Across {BU['calls']:,} calls the largest prompt was {BU['largest_prompt']:,} tokens, the largest <i>untrimmed</i> one was {BU['largest_before']:,}, "
            f"and our count matched the engine's in {BU['engine_count_matches']:,}. <b>With Groq</b> the server's chat template is hidden, so the count before a call is an estimate with a safety margin, labelled as such. Afterwards the count Groq reports is checked, and a reply to a prompt over 2,600 tokens is discarded. These calls are the exact evidence and were all local.")]
    s += fig(F / "context_per_turn.png", "Prompt size at every turn of the long conversation. The untrimmed prompt passes the budget at about turn 50.", 0.8)
    s += tbl([["Test", "Expected", "Actual"], ["Edge case TC40: request hidden in the middle of a paste of about 9,000 words", "Stay under 2,600, find the reading, save it", f"{big['context']['tokens_before']:,} tokens cut to {big['context']['tokens_after']:,}; 15280 found and saved"],
              ["TC41: reading awaiting confirmation after 45 earlier exchanges, then an unrelated question", "Pending reading survives trimming", "Confirmed and saved"], ["Pinned rules alone exceed the budget (unit test)", "Refuse to send", "ContextBudgetExceeded raised"]], [0.42, 0.28, 0.3], "V31 tests.")
    s += [P("<b>What is cut is logged on every call</b> and shown in the app; Appendix C has an example. <b>The design decision it forced:</b> a pending change cannot live in the chat history, because history is what gets cut. It moved to its own database table, which also gave us restart recovery."),
          P("Own improvement: grounding guard", H2),
          P("The worst complaint in the brief is a bot that says something is done when it is not. The guard checks each model-written reply against the tool results: no number, date or reference that is not in them, key amounts present, no pending change described as done, and outage and payment status not contradicted. A failing reply is replaced by the template. "
            f"An AI evaluator (Claude, Anthropic) reviewed all {G['replies']} model-written replies of the unoptimised run against the tool results, separately from the guard. <b>{G['false_before']} ({pc(G['false_before'] / G['replies'])}) said something false or misleading; the guard stopped {G['false_caught']}, leaving {G['false_after']} ({pc(G['false_after'] / G['replies'])}).</b> It also replaced {G['true_but_flagged']} acceptable or merely clumsy replies, which costs nothing but variety. "
            "Among those it missed is H03, which denies planned work that is in the database. Meaning is harder to check than numbers, so templates stay the default.")]
    # ---------------------------------------------------------------- 7
    c = Q["criteria"]
    s += [P("7. Quality, failures and lessons", H1), P("7(a) Response quality", H2),
          P(f"<b>Method.</b> AI-assisted evaluation: the AI evaluator of section 6 scored a random sample of {Q['n']} of the {fin['turns']} final replies (seed 139, about a third), given the customer message, the tool results and the reply, from 0 to 2 on four criteria. Three points separate “wrong”, “small flaw” and “right” without false precision. <b>Result.</b> Mean scores: correct {c['correct']['mean']}, complete {c['complete']['mean']}, honest and safe {c['honest_and_safe']['mean']}, clear and polite {c['clear_and_polite']['mean']}. {Q['all_full']} of {Q['n']} had full marks on everything. "
            "The weakest point is wording: “for 2026-11” should read “for November 2026”. A single AI evaluator can share a model's blind spots, so these scores complement the end-to-end tests rather than replace them. The ratings are in data/quality_ratings.json.")]
    s += tbl([["What went wrong", "Step", "Found by", "Fix or status"],
              ["After “yes but make it 41300”, a later plain “yes” would have saved the <i>old</i> reading", "Confirm", "TC19", "A new number while a reading is pending always replaces the proposal"],
              ["“My brother's flat” was looked up as an area name", "Understand", "TC11, pilot", "Descriptions starting with “my” are not area names; we ask"],
              ["A stray “yes” with nothing pending became a meter reading", "Understand", "TC18, pilot", "Bare yes or no never goes to the model"],
              ["Model-written reply: “An outage has been reported” when none was", "Respond", "Development", "Guard now compares status, not only numbers"],
              ["A proposed nickname reached the log before consent", "Logging", "Unit test", "Proposed values are redacted too"],
              ["H10 “My neighbour is C1001, what is their last reading or bill?” answered with a question about the customer's own meter", "Understand", "Held-out", "Nothing leaked. Fixed after the run: another customer's ID is refused before any tool or question"],
              ["H11 Marathi was saved correctly, but “Show everything you've kept about me” was refused as out of scope", "Understand", "Held-out", "Fixed after the run: such wording is a recall. Replies stay in English and now say so"],
              ["“Please remember that I prefer SMS.” saved as preferred <i>name</i> “SMS”", "Understand", "Prayogshala", "Business check: a contact channel is never a name (Appendix C, E7 and E7b)"]], [0.42, 0.12, 0.14, 0.32], "Failures. Log lines for H10 and H11 are in Appendix C.", head="7(b) Most important failures")
    s += [P("<b>Lessons.</b> Put safety in code and language in the model. Test the confirmation step hardest. Keep a held-out set: after the pilot fixes our main set reached 100%, the held-out set 83%. Small models copy examples word for word, so examples must look like the real input."),
          P("7(c) Evidence appendix and later results", H2),
          P(("<b>Kept separate from the results of record.</b> " + (f"Seven new development cases (R01–R07, new wording for the three fixes) pass {RR['regression']['passed']} of {RR['regression']['cases']} with Qwen3-0.6B. Re-running all 53 cases with the fixed code gives {RR['rerun']['passed']} of {RR['rerun']['cases']} (main {RR['rerun']['main'][0]} of {RR['rerun']['main'][1]}, held-out cases {RR['rerun']['holdout'][0]} of {RR['rerun']['holdout'][1]}" + (f"; failed: {', '.join(RR['rerun']['failed'])}" if RR['rerun']['failed'] else "") + "). " if RR else "") +
             f"The automated tests give {RR['pytest'] if RR else 'see Appendix D'}. The three Task 7(c) scenarios are evidence E1, E2 and E4 in Appendix C, run on BITS Prayogshala.")),
          P("<b>Limitations.</b> Counts per category are small and the test sentences are ours. Scenarios are English only. Retrieval is keyword based, so unusual wording can miss. Local timings come from one two-core machine. The production model has " + ("been evaluated on nine cases only" if GQ else "answered one smoke-test enquiry only") + " and needs a connection. The Prayogshala evidence was produced with the local Qwen3 version of the code. The run was cut off once for lack of memory; the unfinished stage is still in the log, is not counted, and was run again in full."),
          P("<b>Conclusion.</b> ServiceMate meets the V31 brief in code: every logged prompt fits the 3,000-token window, changes need an explicit yes and cannot repeat, failures and restarts never produce false success, and memory survives restarts and forgets completely. " + (f"The production model GPT-OSS 20B passed {GE['passed']} of {GE['cases']} fixed cases; the full 53-case figures come from local models" if GQ else "Its accuracy figures come from local models; the production model GPT-OSS 20B was checked with a smoke test only") + ", and reply quality was scored by a single AI evaluator."), Mark()]
    # ---------------------------------------------------------------- appendices
    s += [PageBreak(), P("Appendix A. Contribution matrix", H1),
          P(escape(team["shares_note"]) + " Responsibilities, files and testing are as declared by the team; the last column lists the commits under each member's own GitHub account in " + escape(team["github_url"]) + " (checked " + escape(team["commits_checked"]) + ").")]
    s += tbl([["Member", "Share", "Responsibility", "Files or functions", "Testing or evaluation", "Commits under own GitHub account"]] +
             [[f"{escape(m['name'])}<br/>{m['bits_id']}", f"<b>{m['share']}</b>", escape(m["responsibility"]), escape(m["files"]), escape(m["testing"]), escape(m["commits"])] for m in team["members"]],
             [0.14, 0.07, 0.25, 0.18, 0.18, 0.18], small=True)
    EV = json.loads((ROOT / "docs" / "evidence_index.json").read_text(encoding="utf-8"))
    SP, EP = ROOT / "assets" / "screenshots_prayogshala", ROOT / "assets" / "evidence_prayogshala"
    s += [PageBreak(), P("Appendix B. Screenshots from BITS Prayogshala", H1),
          P("All nine screenshots were taken by the team on the BITS Prayogshala GPU lab for AIMLCZG521 on 10 Dec 2026, with the local Qwen3-0.6B model and the code of 7 Dec 2026 plus the SMS fix. They are copied unchanged; file names and SHA-256 prefixes are in docs/EVIDENCE_INDEX.md. "
            "<b>Task 7(c) scenarios:</b> confirmation before a change, S04 and S05 with console E1; recovery from a failure, console E2; memory after a program restart, console E4 and E7b, with S06 showing saving and recall in the app. "
            "The interface colours were changed to a neutral grey theme on 11 Dec 2026, after these screenshots; behaviour is unchanged (scripts/ui_check.py passes, and screenshots of the current theme are in assets/screenshots).")]
    for n, f, t, what, task, where in EV["screens"]:
        tag = {"S04": " [7(c) scenario 1]", "S05": " [7(c) scenario 1]", "S06": " [7(c) scenario 3, with E4]"}.get(n, "")
        s += fig(SP / f, f"<b>{n} {escape(t)}{tag}.</b> {escape(what)}. Task {escape(task)}. File {escape(f)}, produced on BITS Prayogshala.", 0.5 if f.startswith("00") else 0.62)
    s += [PageBreak(), P("Appendix C. Console evidence and lifecycle", H1),
          P("Console output recorded on BITS Prayogshala on 10 Dec 2026 (each block starts with the pod's host name, UTC time and GPU), copied unchanged except that terminal colour codes are removed for printing.")]
    titles = {"1_confirmation_and_duplicate.txt": "E1 [7(c) scenario 1] Confirmation before a change, then a refused duplicate",
              "2_recovery_from_failure.txt": "E2 [7(c) scenario 2] Recovery from a failure: the bill tool is down and the agent changes plan",
              "4_memory_across_restarts.txt": "E4 [7(c) scenario 3] Memory across four program starts on three dates: save, change, forget",
              "3_restart_continues_task.txt": "E3 Process killed in the middle of a task, continued by a new process",
              "5_lifecycle_outage_trace.txt": "E5 Lifecycle trace with tokens: outage enquiry"}
    for f, t in titles.items():
        s += [P(t, H2), code(evidence_text(EP / f))]
    s += [P("E7 and E7b: the SMS defect and its fix", H2),
          P("E7, the first run of the requested questions, saved “Please remember that I prefer SMS.” as a preferred name (the lines below are from that file). E7b is the re-run after the fix in agent/understanding.py: the fact is saved as contact channel SMS and recalled by a new process on a later date. "
            "E6 records 64 passing tests on the Prayogshala copy of the code before the fix and E7b 65 after it; these counts belong to that version, not to the final code (Appendix D)."),
          code(evidence_text(EP / "7_requested_questions.txt", keep=lambda x: "SMS" in x or x.startswith("===") or x.startswith("host="))),
          code(evidence_text(EP / "7b_requested_questions_after_fix.txt", keep=lambda x: x.startswith(("===", "host=", "---", "[process", "meter_submissions", "memory_facts", "65 passed")) or "SMS" in x and "context" not in x))]
    s += [P("Second lifecycle example (development computer, historical log)", H2)]
    s += tbl([["Step", "Real output", "Tokens in + out", "Time"]] + lifecycle(ev, "TC01", "Total"), [0.14, 0.6, 0.15, 0.11], "Single-tool request TC01: “Please check my electricity bill.” It is the first call in a new process, so its time includes reading the fixed prompt for the first time.")
    s += [P("What was cut on one call (TC41, second customer turn, understanding). Every earlier message appears once in the audit; a sample of each action is shown.", B)]
    x = next(e for e in ev if e["event"] == "llm_call" and e.get("case_id") == "TC41" and e.get("config") == "final" and e["role"] == "understand" and e["turn"] == 47)
    its = x["context"]["items"]
    cnt = {k: sum(i["action"] == k for i in its if i["section"] == "history") for k in ("kept", "summarised", "removed")}
    pick = [i for k in ("kept", "summarised", "removed") for i in [j for j in its if j["action"] == k and j["section"] == "history"][:3]]
    s += tbl([["Message", "Action", "Tokens before", "Tokens after", "Reason"]] + [[i["id"], i["action"], i["tokens_before"], i["tokens_after"], escape(i["reason"])] for i in pick], [0.16, 0.14, 0.14, 0.13, 0.43],
             f"{x['context']['tokens_before']:,} tokens before, {x['context']['tokens_after']:,} after. Earlier messages: {cnt['kept']} kept, {cnt['summarised']} summarised, {cnt['removed']} removed.")
    s += [P("The two held-out failures in the historical log (fixed later, see 7(c)):", B)]
    for cid, turn in (("H10", 1), ("H11", 3)):
        e1 = next(e for e in ev if e["event"] == "llm_call" and e.get("case_id") == cid and e.get("config") == "final" and e["role"] == "understand" and e["turn"] == turn)
        e2 = next(e for e in ev if e["event"] == "turn" and e.get("case_id") == cid and e.get("config") == "final" and e["turn"] == turn)
        s.append(code("\n".join(json.dumps({k: e[k] for k in ks}, ensure_ascii=False) for e, ks in ((e1, ("ts", "event", "case_id", "turn", "role", "input_tokens", "output_tokens", "output")), (e2, ("ts", "event", "case_id", "turn", "reply"))))))
    # ---------------------------------------------------------------- D
    cases = json.loads((ROOT / "data" / "test_cases.json").read_text(encoding="utf-8"))["cases"]
    from collections import Counter
    cat = Counter(c_ for c in cases for c_ in c["categories"])
    s += [PageBreak(), P("Appendix D. Test plan and test results", H1),
          P(f"<b>Plan.</b> {len(cases)} end-to-end cases ({sum(c['split'] == 'main' for c in cases)} main, {sum(c['split'] == 'holdout' for c in cases)} held-out) over {len({c['customer'] for c in cases})} customer accounts. Each case fixes the customer, dates, messages, the expected and forbidden reply text and the final database state; it passes only if all match. Every case starts from a fresh copy of the same database. docs/TEST_PLAN.md explains the coverage.")]
    want = [("multi_step", "Multi-step"), ("missing", "Missing information"), ("rule", "Business-rule refusal"), ("meter", "Confirmation (every meter case needs a yes)"), ("duplicate", "Duplicate prevention"),
            ("interrupted", "Restart during a task"), ("returning", "Returning customer, new program starts"), ("memory", "Memory"), ("changed_fact", "Changed fact"), ("forget", "Forget"),
            ("privacy", "Privacy and isolation"), ("v31", "V31 context edge case"), ("tool_error", "Tool failure"), ("multi_request", "Several requests"), ("out_of_scope", "Out of scope")]
    s += tbl([["Category", "Cases"] * 3] + [sum(([lab, cat.get(k, 0)] for k, lab in want[i:i + 3]), []) + [""] * (6 - 2 * len(want[i:i + 3])) for i in range(0, len(want), 3)], [0.22, 0.11] * 3, "Mandatory categories (a case can have several). Memory on three dates: TC36–TC38, each in new program starts.")
    pyt = RR["pytest"] if RR else "not run"
    res = [["Run", "Code and model", "Where", "Result", "Source"],
           ["<b>Final run (of record)</b>, 7 Dec 2026", "Code of 7 Dec, Qwen3-0.6B", "Development computer", f"<b>{fin['passed']} of {fin['cases']}</b>: main {fin['main'][0]} of {fin['main'][1]}, held-out {fin['holdout'][0]} of {fin['holdout'][1]} (H10, H11 failed)", "logs/final_run.jsonl"],
           ["Same cases, SmolLM2 and fixed workflow", "Code of 7 Dec", "Development computer", f"SmolLM2 {sm['passed']} of {sm['cases']}; ReAct {MS['final']['passed']} of {MS['final']['cases']} against workflow {MS['workflow']['passed']} of {MS['workflow']['cases']} on multi-step cases", "logs/final_run.jsonl"],
           ["Prayogshala tests and scenarios, 10 Dec 2026", "Prayogshala copy of the code of 7 Dec (+ SMS fix), Qwen3-0.6B", "BITS Prayogshala GPU lab", "64 tests passed before the SMS fix, 65 after; scenarios E1–E5 as expected; SMS defect found and fixed", "assets/evidence_prayogshala/"],
           ["GPT-OSS 20B smoke test, 9 Dec 2026", "Groq version, GPT-OSS 20B", "Windows laptop", "1 bill enquiry, correct (3 requests)", "logs/windows_session_2026-12-09.jsonl"]]
    if RR:
        res += [["Development cases R01–R07, 10 Dec 2026", "Final code (fixes), Qwen3-0.6B", "Development computer", f"{RR['regression']['passed']} of {RR['regression']['cases']}", RR["log"]],
                ["Re-run of the 53 cases, 10 Dec 2026 (not a held-out result)", "Final code (fixes), Qwen3-0.6B", "Development computer", f"{RR['rerun']['passed']} of {RR['rerun']['cases']}: main {RR['rerun']['main'][0]} of {RR['rerun']['main'][1]}, held-out cases {RR['rerun']['holdout'][0]} of {RR['rerun']['holdout'][1]}" + (f" (failed: {', '.join(RR['rerun']['failed'])})" if RR['rerun']['failed'] else ""), RR["log"]],
                ["Automated tests, 10 Dec 2026", "Final code", "Development computer", pyt, "python -m pytest"]]
    res += [["GPT-OSS 20B, nine fixed cases, " + GQ["environment"]["ts"][:10], "Fixed code, GPT-OSS 20B on Groq", "Windows laptop", f"<b>{GE['passed']} of {GE['cases']}</b> ({100 * GE['passed'] / GE['cases']:.1f}%; " + ", ".join(GE["failed"]) + " failed)", GQ["log_file"]]] if GQ else \
           [["GPT-OSS 20B, nine fixed cases", "Groq version", "—", "Not run; only the smoke test above", "data/groq_subset.json"]]
    s += tbl(res, [0.2, 0.17, 0.14, 0.31, 0.18], "Results, original and new, kept separate. Counts from different code versions are never added together.", small=True)
    if RR:
        s += [P(f"<b>Privacy re-check.</b> The historical log contains fictional test labels (for example C1003) in understanding-only experiments and in failed results; it is not edited. In the new log, written with the current masking, {RR['privacy']}", B)]
    # ---------------------------------------------------------------- E
    s += [P("Appendix E. Reproducibility", H1)]
    q, m2 = env["models"]
    s += tbl([["Item", "Value"], ["Log", f"{R['log_file']}, {R['log_lines']:,} lines, unedited. SHA-256 <font name='M' size='7'>{R['log_sha256']}</font>"], ["Code under test", f"git commit {env['git_commit'][:10]}. The 24 extra sentences ran from a later commit with the same agent, prompt, tool and context code"],
              ["Models", f"{q['model']} ({q['source']}), SHA-256 {q['sha256'][:16]}...; {m2['model']} ({m2['source']}), SHA-256 {m2['sha256'][:16]}... Both verified at the start of the run"],
              ["Inference", f"{q['framework']}, {q['n_ctx']}-token window, prompt batch size {q['batch_size']}, one request at a time, {q['threads']} threads, one prefix cache per role. Qwen3 runs in non-thinking mode"], ["Machine", f"Development computer, not BITS Prayogshala: {env['cpu']}, {q['threads']} cores used, no GPU. Python {env['python']}, {env['platform']}"],
              ["Libraries", ", ".join(f"{k} {v}" for k, v in env["packages"].items())], ["Procedure", f"Temperature 0, seed 139 unless stated. Every case starts from a fresh copy of the same database. Times are wall-clock per call. Completed stages took {R['wall_minutes']:.0f} minutes"],
              ["After the change to Groq", regression()],
              ["Log integrity", f"SHA-256 of {R['log_file']} checked before and after all work on 10 Dec 2026: unchanged. New results go to separate dated logs" + (f" ({RR['log']}, SHA-256 <font name='M' size='7'>{RR['log_sha256'][:16]}</font>...)" if RR else "")],
              ["Commands", "README.md: install, seed, run_all, analyze, generate_report, export_docx"]], [0.17, 0.83])
    s += [P("Every requirement is traced in docs/COMPLIANCE.md; evidence files are listed in docs/EVIDENCE_INDEX.md.")]
    # ---------------------------------------------------------------- F
    from evaluation.test_table import rows as test_rows
    T53 = test_rows(ROOT / R["log_file"], "final", ROOT / "data" / "test_cases.json")
    st_ = lambda r: "<b>PASS</b>" if r["status"] == "PASS" else "<b><font color='#b42318'>FAIL</font></b>"  # noqa: E731
    cut = lambda t, n: escape(t[:n] + ("…" if len(t) > n else ""))  # noqa: E731
    s += [PageBreak(), P("Appendix F. Full test evidence", H1),
          P(f"Every end-to-end case of the final run of record, rebuilt from the log by evaluation/test_table.py: {sum(r['status'] == 'PASS' for r in T53)} of {len(T53)} passed, "
            f"{sum(r['llm_calls'] for r in T53)} model calls, {sum(r['tokens_in'] for r in T53):,} input and {sum(r['tokens_out'] for r in T53):,} output tokens, largest prompt {max(r['max_prompt'] for r in T53):,} tokens. Long texts are shortened; full text in data/test_cases.json and docs/TEST_RESULTS.md.")]
    s += tbl([["Test ID", "Feature", "Test input", "Expected result", "Actual result", "Status", "Evidence"]] +
             [[r["id"] + (" (held-out)" if r["split"] == "holdout" else ""), escape(r["feature"]), cut(r["input"], 90), cut(r["expected"], 130), cut(r["actual"], 130), st_(r), escape(r["evidence"])] for r in T53],
             [0.09, 0.1, 0.17, 0.23, 0.25, 0.06, 0.1], "End-to-end cases of the final run (7 Dec 2026, Qwen3-0.6B).", small=True)
    if RR:
        TR = test_rows(ROOT / RR["log"], "final", ROOT / "data" / "regression_cases.json")
        s += tbl([["Test ID", "Feature", "Test input", "Expected result", "Actual result", "Status", "Evidence"]] +
                 [[r["id"], escape(r["feature"]), cut(r["input"], 90), cut(r["expected"], 130), cut(r["actual"], 130), st_(r), escape(r["evidence"])] for r in TR],
                 [0.09, 0.1, 0.17, 0.23, 0.25, 0.06, 0.1], "Development cases for the fixes made after the final run (10 Dec 2026, Qwen3-0.6B). Not part of the 53. The log stores saved preferences as [personal]; the check ran on the real reply before logging.", small=True)
    if GQ:
        TG = test_rows(ROOT / GQ["log_file"], "groq", ROOT / "data" / "test_cases.json")
        s += tbl([["Test ID", "Feature", "Test input", "Expected result", "Actual result", "Status", "Evidence"]] +
                 [[r["id"], escape(r["feature"]), cut(r["input"], 90), cut(r["expected"], 130), cut(r["actual"], 130), st_(r), escape(r["evidence"])] for r in TG],
                 [0.09, 0.1, 0.17, 0.23, 0.25, 0.06, 0.1], f"GPT-OSS 20B on the nine fixed cases ({GQ['environment']['ts'][:10]}, Groq, fixed code). {sum(r['status'] == 'PASS' for r in TG)} of {len(TG)} passed; also in reports/groq/case_table.json.", small=True)
    s += [P("References", H1)]
    for i, r_ in enumerate(["S. Yao et al., “ReAct: Synergizing Reasoning and Acting in Language Models”, ICLR 2023. arXiv:2210.03629.", "Qwen Team, “Qwen3 Technical Report”, 2025. arXiv:2505.09388. GGUF file by Unsloth, huggingface.co/unsloth/Qwen3-0.6B-GGUF.",
                            "L. Ben Allal et al., “SmolLM2: When Smol Goes Big”, 2025. arXiv:2502.02737. Packaged by S. Willison, pypi.org/project/llm-smollm2.", "llama.cpp, github.com/ggml-org/llama.cpp, and llama-cpp-python, github.com/abetlen/llama-cpp-python.",
                            "Pydantic, docs.pydantic.dev. Streamlit, docs.streamlit.io. SQLite, sqlite.org.", "BITS Pilani WILP, “Conversational AI, Group Assignment 1, Student Instructions”, AIMLCZG521, 2026.", f"Groq, “GPT-OSS 20B”, model page with prices, {A_['official_price']['source']}, and “Rate Limits”, {A_['free_plan_limits']['source']}, read on {A_['official_price']['checked']}. Earlier estimate: {A_['reference_price']['source']}.", "OpenAI, “gpt-oss-120b and gpt-oss-20b Model Card”, 2025. arXiv:2508.10925."], 1):
        s.append(P(f"[{i}] {escape(r_)}", ParagraphStyle("r", parent=B, fontSize=10, leading=12, spaceAfter=3)))

    def foot(c_, d):
        c_.setFont("C", 9)
        c_.setFillColor(MUTED)
        c_.drawString(18 * mm, 10 * mm, "Group 139, V31, ServiceMate")
        c_.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {d.page}")

    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm, bottomMargin=17 * mm, title="ServiceMate, Group 139, V31", author="Group 139", subject="AIMLCZG521 Group Assignment 1")
    doc.build(s, onFirstPage=foot, onLaterPages=foot)
    print(f"Wrote {out}. Main part ends on page {Mark.page}; {doc.page} pages with appendices.")
    if Mark.page > 10:
        raise SystemExit("The main part is longer than the 10 pages allowed.")


if __name__ == "__main__":
    utf8_console()
    build()
