"""LangGraph nodes: generate, execute, correct and explain.

Each node returns a partial state update. Nothing here raises on a failed query
because a failure is a routing signal, not a crash.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache

import pandas as pd
from dotenv import load_dotenv

from src.agent import prompts
from src.agent.state import AgentState, append_trace
from src.database.db_manager import (
    DatabaseManager,
    QueryExecutionError,
    UnsafeQueryError,
)

load_dotenv()

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
PREVIEW_ROWS = 30


class LLMUnavailableError(Exception):
    """Raised when the model cannot be reached or is not configured."""


@lru_cache(maxsize=4)
def get_llm(model: str = DEFAULT_MODEL, temperature: float = 0.0):
    """Build the Gemini client. Cached so Streamlit reruns do not rebuild it."""
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise LLMUnavailableError(
            "GOOGLE_API_KEY is not set. Add it to your .env file or enter it in the sidebar."
        )

    try:
        from langchain_google_genai import ChatGoogleGenerativeAI
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise LLMUnavailableError(
            "langchain-google-genai is not installed. Run: pip install -r requirements.txt"
        ) from exc

    # transport="rest" avoids the gRPC certificate issues that show up behind
    # TLS-inspecting corporate proxies.
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        temperature=temperature,
        timeout=45,
        max_retries=1,
        transport="rest",
    )


def call_llm(prompt: str, temperature: float = 0.0) -> str:
    """Single completion call with the provider error surface flattened."""
    llm = get_llm(DEFAULT_MODEL, temperature)
    try:
        response = llm.invoke(prompt)
    except LLMUnavailableError:
        raise
    except Exception as exc:  # provider errors vary widely, normalise them
        raise LLMUnavailableError(f"The model call failed: {exc}") from exc

    content = getattr(response, "content", response)
    if isinstance(content, list):
        # Multi-part responses come back as a list of blocks.
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    return str(content).strip()


def clean_sql(raw: str) -> str:
    """Strip markdown fences and stray prose the model sometimes adds."""
    text = raw.strip()

    fenced = re.search(r"```(?:sql)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)

    text = text.strip()

    # Drop any lead-in before the first SELECT or WITH.
    match = re.search(r"\b(select|with)\b", text, flags=re.IGNORECASE)
    if match:
        text = text[match.start():]

    return text.strip().rstrip(";").strip()


def _results_preview(frame: pd.DataFrame) -> str:
    if frame.empty:
        return "(no rows)"
    return frame.head(PREVIEW_ROWS).to_markdown(index=False)


def generate_sql(state: AgentState) -> dict:
    """Node 1: turn the question into a SQLite query."""
    question = (state.get("question") or "").strip()

    if not question:
        return {
            "final_answer": prompts.EMPTY_QUESTION_ANSWER,
            "trace": append_trace(
                state, "generate_sql", "No question provided", status="warning"
            ),
        }

    prompt = prompts.GENERATE_SQL_PROMPT.format(
        schema=state.get("schema", ""),
        rules=prompts.SQL_RULES,
        question=question,
    )

    try:
        query = clean_sql(call_llm(prompt))
    except LLMUnavailableError as exc:
        return {
            "final_answer": f"I could not reach the language model. {exc}",
            "trace": append_trace(
                state, "generate_sql", "Model unavailable", status="error", detail=str(exc)
            ),
        }

    if not query:
        return {
            "final_answer": prompts.FALLBACK_ANSWER,
            "trace": append_trace(
                state, "generate_sql", "Model returned no SQL", status="error"
            ),
        }

    return {
        "sql_query": query,
        "sql_error": "",
        "trace": append_trace(state, "generate_sql", "Generated SQL", detail=query),
    }


def make_execute_sql(db: DatabaseManager):
    """Bind the database manager into the execution node."""

    def execute_sql(state: AgentState) -> dict:
        """Node 2: run the query read-only, or record why it failed."""
        query = state.get("sql_query", "")
        attempt = state.get("retry_count", 0)

        try:
            frame = db.run_query(query)
        except (UnsafeQueryError, QueryExecutionError) as exc:
            message = str(exc)
            return {
                "sql_error": message,
                "db_results": None,
                "retry_count": attempt + 1,
                "trace": append_trace(
                    state,
                    "execute_sql",
                    f"Execution failed (attempt {attempt + 1})",
                    status="error",
                    detail=message,
                ),
            }

        return {
            "db_results": frame,
            "sql_error": "",
            "trace": append_trace(
                state,
                "execute_sql",
                f"Query returned {len(frame)} row(s)",
                detail=query,
            ),
        }

    return execute_sql


def correct_sql(state: AgentState) -> dict:
    """Node 3: rewrite the query using the database error as feedback."""
    prompt = prompts.CORRECT_SQL_PROMPT.format(
        schema=state.get("schema", ""),
        question=state.get("question", ""),
        sql_query=state.get("sql_query", ""),
        sql_error=state.get("sql_error", ""),
        rules=prompts.SQL_RULES,
    )

    try:
        query = clean_sql(call_llm(prompt, temperature=0.1))
    except LLMUnavailableError as exc:
        return {
            "final_answer": f"I could not reach the language model while fixing the query. {exc}",
            "trace": append_trace(
                state, "correct_sql", "Model unavailable", status="error", detail=str(exc)
            ),
        }

    if not query:
        return {
            "final_answer": prompts.FALLBACK_ANSWER,
            "trace": append_trace(
                state, "correct_sql", "No correction produced", status="error"
            ),
        }

    return {
        "sql_query": query,
        "trace": append_trace(
            state,
            "correct_sql",
            f"attempt {state.get('retry_count', 0)} of 3, rewriting the query",
            status="warning",
            detail=query,
        ),
    }


def generate_insight(state: AgentState) -> dict:
    """Node 4: turn the result set into a business answer."""
    frame = state.get("db_results")
    if not isinstance(frame, pd.DataFrame):
        frame = pd.DataFrame()

    prompt = prompts.INSIGHT_PROMPT.format(
        question=state.get("question", ""),
        sql_query=state.get("sql_query", ""),
        row_count=len(frame),
        results=_results_preview(frame),
    )

    try:
        answer = call_llm(prompt, temperature=0.2)
    except LLMUnavailableError as exc:
        # The data is already in hand, so fall back to a factual summary.
        answer = (
            f"The query ran successfully and returned {len(frame)} row(s), but I could "
            f"not generate the written summary ({exc}). The table below has the numbers."
        )
        return {
            "final_answer": answer,
            "trace": append_trace(
                state, "generate_insight", "Summary unavailable", status="warning", detail=str(exc)
            ),
        }

    return {
        "final_answer": answer or "The query ran but produced no summary.",
        "trace": append_trace(state, "generate_insight", "Answer ready"),
    }


def fallback(state: AgentState) -> dict:
    """Terminal node used once the retry budget is spent."""
    return {
        "final_answer": prompts.FALLBACK_ANSWER,
        "trace": append_trace(
            state,
            "fallback",
            "Retry limit reached",
            status="error",
            detail=state.get("sql_error", ""),
        ),
    }
