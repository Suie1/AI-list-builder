"""Web version of the list builder.   Run with:  streamlit run app.py

It opens in your browser at http://localhost:8501. The agent, tools and
guardrails are the same ones chat.py uses; only the screen is different.
"""

import json
import os
from datetime import datetime

import streamlit as st

from agent.salesforce import connect, load_env

load_env()

from agent.core import ListBuilderAgent  # noqa: E402  (needs .env loaded first)
from agent.guardrails import build_query  # noqa: E402
from agent.tools import DEFERRED, ToolRunner  # noqa: E402

st.set_page_config(page_title="Marketing List Builder", page_icon="📬", layout="wide")

EXAMPLES = [
    "Undergrads in Engineering",
    "Alumni who came to Reunion Weekend or Homecoming, outside New York",
    "Grad students in the hotel school graduating in 2028",
    "Everyone who attended the Fall Open House",
]

COLUMN_NAMES = {
    "FirstName": "First name",
    "LastName": "Last name",
    "College__c": "College",
    "Student_Level__c": "Level",
    "Class_Year__c": "Class year",
}

TOOL_LABELS = {
    "get_schema": "Looked up the available fields",
    "preview_audience": "Previewed the audience",
    "create_marketing_list": "Asked to create the list",
}


# setup


@st.cache_resource(show_spinner="Connecting to Salesforce…")
def get_salesforce():
    return connect()


def start_conversation():
    runner = ToolRunner(get_salesforce(), confirm=DEFERRED)
    st.session_state.runner = runner
    st.session_state.agent = ListBuilderAgent(runner)
    st.session_state.chat = []  # what's shown on screen
    st.session_state.note_for_agent = None  # tells the agent what the buttons did
    os.makedirs("logs", exist_ok=True)
    st.session_state.log_path = f"logs/web-{datetime.now():%Y%m%d-%H%M%S}.jsonl"


if "agent" not in st.session_state:
    start_conversation()

runner: ToolRunner = st.session_state.runner
agent: ListBuilderAgent = st.session_state.agent


def ask(text: str):
    """Send one message to the agent and record what it did."""
    st.session_state.chat.append({"role": "user", "text": text})
    to_agent = text
    if st.session_state.note_for_agent:
        to_agent = f"({st.session_state.note_for_agent})\n\n{text}"
        st.session_state.note_for_agent = None
    start = len(runner.log)
    try:
        reply = agent.send(to_agent)
    except Exception as e:  # e.g. a bad API key or no network
        reply = f"Something went wrong talking to the model: {e}"
    steps = runner.log[start:]
    st.session_state.chat.append({"role": "assistant", "text": reply, "steps": steps})
    with open(st.session_state.log_path, "a") as f:
        f.write(json.dumps({"user": text, "tools": steps, "reply": reply}, default=str) + "\n")


# sidebar

with st.sidebar:
    st.title("📬 List Builder")
    st.caption("Describe who you want to reach. Nothing is created until you click **Create list**.")
    if st.button("New conversation", use_container_width=True):
        start_conversation()
        st.rerun()

    st.subheader("Try one")
    for example in EXAMPLES:
        if st.button(example, key=f"ex-{example}", use_container_width=True):
            st.session_state.queued = example

    st.divider()
    show_steps = st.toggle("Show what the agent did", value=True)
    try:
        total = get_salesforce().query(build_query("LastName != null", select="COUNT()"))["totalSize"]
        st.caption(f"Connected · {total} contacts you can email")
    except Exception as e:
        st.error(f"Salesforce connection problem: {e}")


# chat history


def show_step(step: dict):
    label = TOOL_LABELS.get(step["tool"], step["tool"])
    result = step["result"]
    if "error" in result:
        st.markdown(f"⚠️ **{label}**: {result['error']}")
        if "where_clause" in step["args"]:
            st.code(step["args"]["where_clause"], language="sql")
        return
    st.markdown(f"✅ **{label}**")
    if step["tool"] == "get_schema":
        st.caption(", ".join(f["name"] for f in result["fields"]))
    elif step["tool"] == "preview_audience":
        st.code(step["args"]["where_clause"], language="sql")
        st.caption(f"{result['count']} contacts match. Sample:")
        if result["sample"]:
            rows = [{COLUMN_NAMES.get(k, k): v for k, v in r.items()} for r in result["sample"]]
            st.dataframe(rows, hide_index=True, use_container_width=True)
    elif step["tool"] == "create_marketing_list":
        st.code(step["args"]["where_clause"], language="sql")


st.header("Who do you want to reach?")
if not st.session_state.chat:
    st.info("Try something like *“Engineering alumni who came to Reunion Weekend”*, or pick an example on the left.")

for msg in st.session_state.chat:
    with st.chat_message(msg["role"]):
        st.markdown(msg["text"])
        if show_steps and msg.get("steps"):
            n = len(msg["steps"])
            with st.expander(f"What the agent did ({n} step{'s' if n != 1 else ''})"):
                for step in msg["steps"]:
                    show_step(step)


# approval card: only a person's click can create the list

pending = runner.pending
if pending:
    with st.container(border=True):
        st.subheader("Ready to create")
        c1, c2 = st.columns([3, 1])
        c1.markdown(f"**{pending['name']}**  \n{pending['description']}")
        c2.metric("Contacts", pending["count"])
        st.code(pending["where_clause"], language="sql")
        st.caption("People who opted out of email are always left out.")
        b1, b2, _ = st.columns([1, 1, 4])
        if b1.button("Create list", type="primary"):
            with st.spinner("Creating the list in Salesforce…"):
                result = runner.approve_pending()
            if "error" in result:
                st.session_state.chat.append({"role": "assistant", "text": f"⚠️ {result['error']}"})
                st.session_state.note_for_agent = f"Creating the list failed: {result['error']}"
            else:
                text = (f"✅ Created **{result['name']}** with {result['members_added']} members"
                        + (f" ({result['members_failed']} failed)" if result["members_failed"] else "")
                        + f". Record ID: `{result['list_id']}`")
                st.session_state.chat.append({"role": "assistant", "text": text})
                st.session_state.note_for_agent = (
                    f"The user approved and the list '{result['name']}' was created "
                    f"with {result['members_added']} members.")
            st.rerun()
        if b2.button("Cancel"):
            runner.pending = None
            st.session_state.chat.append({"role": "assistant", "text": "Cancelled. Nothing was created."})
            st.session_state.note_for_agent = "The user cancelled creating that list. Nothing was created."
            st.rerun()


# input

typed = st.chat_input("Describe your audience…")
request = typed or st.session_state.pop("queued", None)
if request:
    with st.spinner("Thinking…"):
        ask(request)
    st.rerun()
