"""Streamlit front end for the furniture store SQL analyst agent."""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from src.agent.graph import SQLAnalystAgent
from src.agent.nodes import get_llm
from src.database.db_manager import DatabaseManager

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent

NODE_LABELS = {
    "generate_sql": "Drafting SQL",
    "execute_sql": "Running query",
    "correct_sql": "Self-correcting",
    "generate_insight": "Writing the answer",
    "fallback": "Giving up gracefully",
}

SAMPLE_QUESTIONS = [
    "Which products are below their minimum stock level?",
    "What were my total sales in the last 90 days?",
    "Which category makes me the most profit?",
    "Who are my top 5 customers by spend?",
    "How much money is still outstanding on unpaid invoices?",
]

st.set_page_config(
    page_title="Furniture Store SQL Analyst",
    page_icon=":bar_chart:",
    layout="wide",
)

st.markdown(
    """
    <style>
      .block-container { padding-top: 2.5rem; max-width: 1100px; }
      .stChatMessage { border-radius: 12px; }
      code { font-size: 0.85rem; }
      .schema-table { font-size: 0.85rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource(show_spinner=False)
def get_database() -> DatabaseManager:
    return DatabaseManager()


@st.cache_resource(show_spinner=False)
def get_agent(_db: DatabaseManager) -> SQLAnalystAgent:
    return SQLAnalystAgent(_db)


def api_key_is_set() -> bool:
    return bool(os.getenv("GOOGLE_API_KEY", "").strip())


def render_sidebar(db: DatabaseManager) -> None:
    with st.sidebar:
        st.title("Furniture Analyst")
        st.caption("Ask questions about stock, sales and margins in plain English.")

        st.subheader("Connection")
        if db.is_ready():
            st.success("Database connected")
            st.caption(f"`{db.database_url}`")
        else:
            st.error("Database not found")
            st.caption("Run `python data/setup_db.py` to build it, then refresh.")

        if api_key_is_set():
            st.success("Gemini API key loaded")
        else:
            st.warning("Gemini API key missing")

        with st.expander("API key configuration", expanded=not api_key_is_set()):
            entered = st.text_input(
                "GOOGLE_API_KEY",
                type="password",
                help="Stored for this session only. For permanent use, put it in your .env file.",
            )
            if st.button("Apply key", use_container_width=True):
                if entered.strip():
                    os.environ["GOOGLE_API_KEY"] = entered.strip()
                    get_llm.cache_clear()
                    st.success("Key applied for this session.")
                    st.rerun()
                else:
                    st.error("Enter a key first.")

        st.subheader("Database schema")
        tables = db.get_table_names()
        if not tables:
            st.caption("No tables to show yet.")
        for table in tables:
            with st.expander(table):
                sample = db.get_sample_rows(table, limit=3)
                if sample.empty:
                    st.caption("No rows.")
                else:
                    st.caption(", ".join(sample.columns))
                    st.dataframe(sample, hide_index=True, use_container_width=True)

        st.divider()
        if st.button("Clear conversation", use_container_width=True):
            st.session_state.messages = []
            st.rerun()


def render_trace(trace: list[dict], container) -> None:
    """Render the agent's internal steps inside a status container."""
    for step in trace:
        status = step.get("status", "ok")
        label = step.get("label", step.get("node", ""))
        detail = step.get("detail", "")
        node = step.get("node", "")

        if node == "correct_sql":
            container.warning(f"Self-correction: {label}")
        elif status == "error":
            container.error(label)
        elif status == "warning":
            container.warning(label)
        else:
            container.markdown(f"**{label}**")

        if detail:
            if node in ("generate_sql", "correct_sql") or (
                node == "execute_sql" and status == "ok"
            ):
                container.code(detail, language="sql")
            else:
                container.caption(detail)


def render_answer(message: dict) -> None:
    st.markdown(message["content"])

    frame = message.get("dataframe")
    if isinstance(frame, pd.DataFrame) and not frame.empty:
        st.dataframe(frame, hide_index=True, use_container_width=True)
        st.caption(f"{len(frame)} row(s) returned")

    trace = message.get("trace") or []
    if trace:
        corrected = any(step.get("node") == "correct_sql" for step in trace)
        title = "Agent workflow (self-corrected)" if corrected else "Agent workflow"
        with st.expander(title):
            render_trace(trace, st)


def answer_question(agent: SQLAnalystAgent, question: str) -> dict:
    """Stream the workflow into a status box and return the assistant message."""
    final_state: dict = {}
    seen = 0

    with st.status("Thinking...", expanded=True) as status:
        try:
            for node_name, update in agent.stream(question):
                final_state.update(update)
                status.update(label=NODE_LABELS.get(node_name, node_name))

                trace = update.get("trace") or []
                if len(trace) > seen:
                    render_trace(trace[seen:], st)
                    seen = len(trace)
        except Exception as exc:  # keep the chat alive whatever the graph throws
            status.update(label="Something went wrong", state="error")
            st.error(str(exc))
            return {
                "role": "assistant",
                "content": (
                    "I hit an unexpected problem while answering that. "
                    "Try rephrasing the question, or check the sidebar for the "
                    "database and API key status."
                ),
                "trace": final_state.get("trace", []),
            }

        failed = any(
            step.get("node") == "fallback" for step in final_state.get("trace", [])
        )
        status.update(
            label="Answer ready" if not failed else "Could not answer",
            state="complete" if not failed else "error",
            expanded=False,
        )

    return {
        "role": "assistant",
        "content": final_state.get("final_answer", "No answer was produced."),
        "dataframe": final_state.get("db_results"),
        "trace": final_state.get("trace", []),
    }


def main() -> None:
    db = get_database()
    render_sidebar(db)

    st.title("Furniture Store SQL Analyst")
    st.caption(
        "A LangGraph agent that writes SQL, checks its own work and explains the numbers."
    )

    if "messages" not in st.session_state:
        st.session_state.messages = []

    if not db.is_ready():
        st.error(
            "The database is not set up yet. Run `python data/setup_db.py` from the "
            "project root, then reload this page."
        )
        st.stop()

    if not st.session_state.messages:
        st.markdown("**Try one of these:**")
        columns = st.columns(len(SAMPLE_QUESTIONS[:3]))
        for column, sample in zip(columns, SAMPLE_QUESTIONS[:3]):
            if column.button(sample, use_container_width=True):
                st.session_state.pending_question = sample
                st.rerun()
        with st.expander("More examples"):
            for sample in SAMPLE_QUESTIONS[3:]:
                st.markdown(f"- {sample}")

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            if message["role"] == "assistant":
                render_answer(message)
            else:
                st.markdown(message["content"])

    question = st.chat_input("Ask about stock, sales, customers or margins")
    if not question:
        question = st.session_state.pop("pending_question", None)

    if question:
        st.session_state.messages.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)

        agent = get_agent(db)
        with st.chat_message("assistant"):
            message = answer_question(agent, question)
            render_answer(message)

        st.session_state.messages.append(message)


if __name__ == "__main__":
    main()
