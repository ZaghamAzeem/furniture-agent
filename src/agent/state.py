"""Shared state passed between the graph nodes."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

import pandas as pd

MAX_RETRIES = 3


class TraceStep(TypedDict, total=False):
    """One entry in the workflow trace rendered by the UI."""

    node: str
    label: str
    status: Literal["ok", "error", "warning"]
    detail: str


class AgentState(TypedDict, total=False):
    """State object threaded through the LangGraph workflow.

    Only `question` is required on entry, everything else is filled in by nodes.
    """

    question: str
    schema: str
    sql_query: str
    db_results: pd.DataFrame | None
    sql_error: str
    final_answer: str
    retry_count: int
    trace: list[TraceStep]


def initial_state(question: str, schema: str) -> AgentState:
    return AgentState(
        question=question,
        schema=schema,
        sql_query="",
        db_results=None,
        sql_error="",
        final_answer="",
        retry_count=0,
        trace=[],
    )


def append_trace(
    state: AgentState,
    node: str,
    label: str,
    status: Literal["ok", "error", "warning"] = "ok",
    detail: str = "",
) -> list[TraceStep]:
    """Return the trace list with one step appended.

    Nodes return partial updates, so the existing trace is copied rather than
    mutated in place.
    """
    trace: list[TraceStep] = list(state.get("trace") or [])
    trace.append(TraceStep(node=node, label=label, status=status, detail=detail))
    return trace


def results_to_records(results: Any) -> list[dict]:
    """Serialise a result frame for prompting, tolerating a missing frame."""
    if isinstance(results, pd.DataFrame):
        return results.to_dict(orient="records")
    return []
