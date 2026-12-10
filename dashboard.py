"""ServiceMate developer and evaluation dashboard (separate app):  python -m streamlit run dashboard.py --server.port 8502"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from agent.usage import AllowanceError, UsageTracker, merge
from evaluation.analyze import completed_stages
from config.settings import CONTEXT_LIMIT, INPUT_BUDGET, RESPONSE_RESERVE, ROOT

SLATE, LIGHT, INK, MUTED = "#46505c", "#a9aeb5", "#25282c", "#6b7078"   # neutral palette, matches .streamlit/config.toml
st.set_page_config(page_title="ServiceMate developer dashboard", page_icon="🛠", layout="wide")
st.title("ServiceMate developer dashboard")
st.caption("For the project team. Every figure is read from a JSONL log; personal details are redacted before logging.")


@st.cache_data
def load(path: str, mtime: float) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def usage_panel() -> None:
    """Groq allowance: this installation live, the team from the committed summaries."""
    with st.expander("Groq usage and request allowance", expanded=False):
        team = merge()
        a, b, c = st.columns(3)
        a.metric("Team limit", team["team_limit"])
        b.metric("Used, from exported summaries", team["used"])
        c.metric("Estimated cost at list price", f"${team['estimated_usd_at_list_price']:.4f}", help="Nothing is charged on the free plan. This is what the same tokens would cost at Groq's published price.")
        if team["not_reported"]:
            st.caption("No summary yet from: " + ", ".join(team["not_reported"]) + ". Run python scripts/api_usage.py --export there and commit the file.")
        for p in team["problems"]:
            st.error(p)
        try:
            t = UsageTracker()
            s = t.summary()
            st.markdown(f"**This installation ('{t.name}')**: {s['used']} of {s['share']} requests used, {s['input_tokens']:,} input and {s['output_tokens']:,} output tokens as reported by Groq.")
            if rows := t.rows():
                st.dataframe(rows, hide_index=True, width="stretch")
        except AllowanceError as e:
            st.caption(str(e))


try:
    usage_panel()
except AllowanceError as e:
    st.error(str(e))
logs = sorted((ROOT / "logs").glob("*.jsonl"), key=lambda p: -p.stat().st_mtime)
if not logs:
    st.caption("No logs yet. Use the customer app, or run: python -m evaluation.run_all")
    st.stop()
path = st.selectbox("Log file", logs, format_func=lambda p: p.name)
ev = load(str(path), path.stat().st_mtime)
if any(e["event"] == "stage_start" for e in ev):
    ev, cut_off = completed_stages(ev)
    if cut_off:
        st.caption("Not counted, because the stage was cut off: " + ", ".join(f"{c['stage']} ({c['events']} events)" for c in cut_off))
calls = pd.json_normalize([e for e in ev if e["event"] == "llm_call"], max_level=1)
if calls.empty:
    st.caption("This log has no model calls yet.")
    st.stop()
if "provider_kind" in calls and (calls.provider_kind == "mock").any():
    st.warning("This log contains mock-provider calls. They are not experimental results.")
configs = ["All"] + sorted(calls["config"].dropna().unique())
pick = st.selectbox("Configuration", configs)
if pick != "All":
    calls = calls[calls.config == pick]
calls = calls.reset_index(drop=True)
sel = [e for e in ev if pick == "All" or e.get("config") == pick]
tools = pd.DataFrame([e for e in sel if e["event"] == "tool_call"])


def style(fig: go.Figure, y: str, x: str) -> go.Figure:
    fig.update_layout(template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=320, margin=dict(l=10, r=10, t=10, b=10), font=dict(color=INK), xaxis_title=x, yaxis_title=y,
                      legend=dict(orientation="h", y=1.12), hovermode="x unified")
    return fig


k = st.columns(5)
k[0].metric("Model calls", f"{len(calls):,}")
k[1].metric("Largest prompt", f"{calls['context.tokens_after'].max():,} tokens")
k[2].metric("Calls within budget", f"{calls['context.within_budget'].mean():.0%}")
k[3].metric("Median latency", f"{calls.latency_s.median():.1f} s")
k[4].metric("Tool calls that succeeded", f"{tools.ok.mean():.0%}" if len(tools) else "n/a")

t1, t2, t3, t4, t5 = st.tabs(["Context budget", "Latency and tokens", "Tools and memory", "Results", "Call inspector"])
with t1:
    f = go.Figure()
    f.add_scatter(x=calls.index, y=calls["context.tokens_before"], name="Before trimming", mode="lines", line=dict(color=LIGHT, width=2, dash="dot"))
    f.add_scatter(x=calls.index, y=calls["context.tokens_after"], name="Sent to the model", mode="lines", line=dict(color=SLATE, width=2))
    f.add_hline(y=INPUT_BUDGET, line=dict(color=MUTED, dash="dash", width=1), annotation_text=f"input budget {INPUT_BUDGET}")
    st.plotly_chart(style(f, "Tokens", "Model call"), width="stretch")
    st.caption(f"Limit {CONTEXT_LIMIT} = {INPUT_BUDGET} input + {RESPONSE_RESERVE} reserved for the reply.")
    sec = pd.DataFrame(list(calls["context.sections"])).mean().round(0).sort_values()
    f = go.Figure(go.Bar(x=sec.values, y=sec.index, orientation="h", marker_color=SLATE, text=sec.values, textposition="outside"))
    st.markdown("**Average share of the prompt, by section**")
    st.plotly_chart(style(f, "", "Tokens"), width="stretch")
with t2:
    g = calls.groupby("role").agg(calls=("latency_s", "size"), median_latency_s=("latency_s", "median"), p95_latency_s=("latency_s", lambda s: s.quantile(.95)),
                                  input_tokens=("input_tokens", "mean"), output_tokens=("output_tokens", "mean")).round(2)
    st.dataframe(g, width="stretch")
    f = go.Figure(go.Histogram(x=calls.latency_s, nbinsx=40, marker=dict(color=SLATE, line=dict(color="white", width=2))))
    st.plotly_chart(style(f, "Calls", "Latency in seconds"), width="stretch")
with t3:
    if len(tools):
        st.dataframe(tools.groupby(["tool", "phase"]).agg(calls=("ok", "size"), succeeded=("ok", "sum"), median_ms=("latency_s", lambda s: round(s.median() * 1000, 2))), width="stretch")
        st.markdown("**Errors returned by tools**")
        st.dataframe(tools[~tools.ok][["case_id", "turn", "tool", "error", "error_message"]], hide_index=True, width="stretch")
        st.markdown("**Memory operations** (values are redacted)")
        st.dataframe(tools[tools.tool.str.contains("memory")][["ts", "customer", "session_date", "tool", "phase", "ok"]], hide_index=True, width="stretch")
    else:
        st.caption("No tool calls in this selection.")
with t4:
    cases = pd.DataFrame([e for e in ev if e["event"] == "case_result"])
    if len(cases):
        s = cases.groupby(["config", "split"]).passed.agg(["sum", "count"]).rename(columns={"sum": "passed", "count": "cases"})
        st.dataframe(s, width="stretch")
        st.dataframe(cases[["config", "case_id", "categories", "passed", "replies_ok", "end_state", "wall_s"]], hide_index=True, width="stretch")
    else:
        st.caption("This log has no test-case results. Open logs/final_run.jsonl.")
with t5:
    i = st.number_input("Call number", 0, len(calls) - 1, 0)
    row = calls.iloc[int(i)]
    st.write({"role": row.role, "case": row.get("case_id"), "input_tokens": int(row.input_tokens), "output": row.output})
    st.dataframe(pd.DataFrame(row["context.items"]), hide_index=True, width="stretch")
