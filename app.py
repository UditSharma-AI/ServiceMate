"""ServiceMate customer application:  python -m streamlit run app.py"""
from __future__ import annotations

import threading
from datetime import date
from pathlib import Path

import streamlit as st

from agent.conversation import ConversationManager
from agent.llm import LLMError, get_provider, provider_problem
from config.settings import INPUT_BUDGET, Settings
from database.db import authenticate, connect
from database.seed import seed
from memory.long_term import FACTS, LongTermMemory

st.set_page_config(page_title="ServiceMate", page_icon="⚡", layout="wide")
BOT, USER = ":material/bolt:", ":material/person:"    # neutral icons; colours come from .streamlit/config.toml
S = Settings()


@st.cache_resource(show_spinner="Starting the language model...")
def provider(name: str):
    return get_provider(name), threading.Lock()


def ensure_db() -> None:
    if not Path(S.db_path).exists():
        seed(S.db_path, date.today())


def manager() -> ConversationManager:
    """Rebuilt from SQLite on every rerun: the browser session holds only IDs, so nothing is lost on restart."""
    return ConversationManager(provider(S.provider)[0], S, st.session_state.cid, st.session_state.day, session_id=st.session_state.get("sid"))


def model_panel(sb, p) -> None:
    """Which model answers, and for Groq how much of the request allowance is left."""
    sb.subheader("Model")
    if p.kind == "mock":
        sb.warning("Mock mode: answers come from keyword rules, not from a language model.")
        return
    sb.caption(f"{p.model_id} ({'Groq, free plan' if p.kind == 'hosted' else 'local'})")
    if p.kind == "hosted":
        u = p.tracker.summary()
        sb.progress(min(1.0, u["used"] / max(1, u["share"])), text=f"Requests used: {u['used']} of {u['share']}, {u['remaining']} left")
        sb.caption(f"Share '{u['installation']}' of the team's {u['team_limit']}. Tokens so far: {u['input_tokens']:,} in, {u['output_tokens']:,} out. Charged: ₹0 on the free plan.")


def login() -> None:
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid:
        st.title("ServiceMate")
        st.write("Electricity customer service. Check a bill, look up an outage or submit a meter reading.")
        c = connect(S.db_path)
        ids = [r["customer_id"] for r in c.execute("SELECT customer_id FROM customers ORDER BY customer_id")]
        with st.form("login"):
            cid = st.selectbox("Customer ID", ids)
            pin = st.text_input("PIN", type="password", max_chars=4)
            day = st.date_input("Session date", date.today(), help="Demo control: lets you return as the same customer on a later date.")
            if st.form_submit_button("Sign in", type="primary", width="stretch"):
                if authenticate(c, cid, pin):
                    st.session_state.update(cid=cid, day=day, sid=ConversationManager.latest_open_session(S.db_path, cid), last=None)
                    c.close()
                    st.rerun()
                st.error("That PIN doesn't match this customer ID. Please try again.")
        st.caption("All customers are fictional. The demo PIN is the four digits of the customer ID, for example 1001 for C1001.")
        c.close()


def shorten(text: str) -> str:
    return text if len(text) < 1200 else f"{text[:400]} ... *({len(text):,} characters; middle hidden)* ... {text[-200:]}"


def say(text: str) -> None:
    st.session_state.queued = text


def sidebar(m: ConversationManager) -> None:
    sb = st.sidebar
    sb.title("ServiceMate")
    me = m.conn.execute("SELECT c.*, a.name area FROM customers c JOIN areas a USING(area_id) WHERE customer_id=?", (m.cid,)).fetchone()
    sb.markdown(f"**{me['name']}**  \n{m.cid}, {me['area']}  \nSession date: {m.today:%d %b %Y}")
    subs = m.conn.execute("SELECT * FROM meter_submissions WHERE customer_id=? ORDER BY submitted_at DESC", (m.cid,)).fetchall()
    sb.subheader("Your submissions")
    if subs:
        for s in subs:
            sb.markdown(f"`{s['reference']}`  \nReading {s['reading']} for {s['cycle']}")
    else:
        sb.caption("No meter readings submitted yet.")
    sb.subheader("What I remember")
    if sb.toggle("Show my saved details", value=False):
        mem = LongTermMemory(m.conn, m.cid, m.today)
        facts, events = mem.facts(), mem.events(5)
        if not facts and not events:
            sb.caption("Nothing is saved about you.")
        for f in facts:
            base = "note" if f["key"].startswith("note_") else f["key"]
            a, b = sb.columns([4, 2])
            a.markdown(f"**{FACTS[base][0]}**  \n{f['value']}")
            b.button("Forget", key=f"f{f['fact_id']}", on_click=say, args=(f"Forget my {FACTS[base][0].lower()}",))
        for e in events:
            sb.caption(f"{e['event_date']}: {e['summary']}")
        if facts or events:
            sb.button("Forget everything", on_click=say, args=("Forget everything you remember about me",), width="stretch")
    sb.subheader("Session")
    if sb.button("New chat", width="stretch", help="Closes this chat. Saved memory stays."):
        m.close()
        st.session_state.update(sid=None, last=None)
        st.rerun()
    if sb.button("Sign out", width="stretch", help="The open chat is kept. Signing in again continues it, also after the app is restarted."):
        st.session_state.clear()
        st.rerun()
    old = m.conn.execute("SELECT session_id, started_at FROM sessions WHERE customer_id=? AND session_id<>? ORDER BY updated_at DESC LIMIT 5", (m.cid, m.state.session_id)).fetchall()
    if old:
        with sb.expander("Earlier chats"):
            pick = st.selectbox("Chat", [o["session_id"] for o in old], format_func=lambda x: f"{next(o['started_at'] for o in old if o['session_id'] == x)} ({x[-4:]})")
            for r in m.conn.execute("SELECT role,text FROM turns WHERE session_id=? ORDER BY turn_id", (pick,)):
                st.caption(("You: " if r["role"] == "user" else "ServiceMate: ") + r["text"])


    model_panel(sb, m.p)


def context_panel(last) -> None:
    """Required by V31: show the budget and exactly what was cut on the latest turn."""
    if not last:
        return
    peak = max(last, key=lambda x: x["tokens_after"], default=None)
    if not peak:
        st.caption("Context: the last reply needed no language model call.")
        return
    label = "tokens" if peak["exact"] else "tokens (estimate)"
    st.progress(min(1.0, peak["tokens_after"] / INPUT_BUDGET), text=f"Context: {peak['tokens_after']:,} of {INPUT_BUDGET:,} input {label}, plus 400 reserved for the reply")
    with st.expander("What was kept and cut for the last reply"):
        for c in last:
            cut = [i for i in c["items"] if i["action"] != "kept"]
            st.markdown(f"**{c['step']}**: {c['tokens_before']:,} tokens before, {c['tokens_after']:,} after")
            if cut:
                st.dataframe([{"Item": i["id"], "Action": i["action"], "Tokens before": i["tokens_before"], "Tokens after": i["tokens_after"], "Reason": i["reason"]} for i in cut],
                             hide_index=True, width="stretch")
            else:
                st.caption("Nothing was cut.")


def chat(m: ConversationManager) -> None:
    sidebar(m)
    st.session_state.sid = m.state.session_id
    interrupted = m.state.workflow == "acting"
    with st.container():
        if interrupted:
            st.warning("Your last request was interrupted before it finished.")
            if st.button("Continue that request", type="primary"):
                try:
                    with provider(S.provider)[1], st.spinner("Continuing..."):
                        r = m.resume()
                except LLMError as e:
                    st.error(f"That request is still waiting and nothing was changed. {e}")
                    st.stop()
                st.session_state.last = [{"step": n, **c.audit_dict()} for n, c in r.contexts]
                st.rerun()
        with st.chat_message("assistant", avatar=BOT):
            if st.session_state.get("greet_for") != m.state.session_id:     # fixed for the visit; a restart computes it again from the database
                st.session_state.update(greet_for=m.state.session_id, greet=m.greeting())
            st.write(st.session_state.greet)
        for h in m.history():
            with st.chat_message(h.role, avatar=BOT if h.role == "assistant" else USER):
                st.write(shorten(h.text))
    pend = m.pending()
    if pend:
        with st.container(border=True):
            st.markdown(f"**Waiting for your confirmation**  \nShall I {pend[0]['preview']}?")
            a, b, _ = st.columns([1, 1, 4])
            a.button("Yes, confirm", type="primary", on_click=say, args=("yes",), width="stretch")
            b.button("No, cancel", on_click=say, args=("no",), width="stretch")
    elif not m.history():
        tips = ["Please check my electricity bill", "Is there an outage in my area?", "I want to submit my meter reading", "What do you remember about me?"]
        for col, tip in zip(st.columns(len(tips)), tips):
            col.button(tip, on_click=say, args=(tip,), width="stretch")
    context_panel(st.session_state.get("last"))
    text = st.chat_input("Type your message") or st.session_state.pop("queued", None)
    if text:
        with st.chat_message("user", avatar=USER):
            st.write(shorten(text))
        try:
            with provider(S.provider)[1], st.chat_message("assistant", avatar=BOT), st.spinner("Checking..."):
                r = m.handle(text)
            st.session_state.last = [{"step": n, **c.audit_dict()} for n, c in r.contexts]
            st.rerun()
        except LLMError as e:     # no key, limit reached, no connection: say which, and change nothing
            m.log.write("app_error", error=f"{type(e).__name__}: {e}")
            st.error(f"The language model is not available, so your message was not answered. Nothing was changed. {e}")
        except Exception as e:  # last line of defence: be honest, change nothing, keep the session
            m.log.write("app_error", error=f"{type(e).__name__}: {e}")
            st.error("Something went wrong and your request was not completed. Nothing was confirmed. Please try again.")


ensure_db()
if "cid" not in st.session_state:
    if problem := provider_problem(S.provider):
        st.error(f"The language model '{S.provider}' is not ready. {problem}")
    login()
else:
    try:
        mgr = manager()
    except LLMError as e:
        st.error(f"The language model could not start. {e}")
        st.stop()
    try:
        chat(mgr)
    finally:            # also when Streamlit interrupts the script to rerun it; Windows keeps open files locked
        mgr.conn.close()
