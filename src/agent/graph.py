"""Workflow wiring for the SQL analyst agent.

    generate_sql -> execute_sql -+-> generate_insight -> END
                        ^        |
                        |        +-> correct_sql (up to 3 times)
                        +-----------------+
                                 |
                                 +-> fallback -> END
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from src.agent.nodes import (
    correct_sql,
    fallback,
    generate_insight,
    generate_sql,
    make_execute_sql,
)
from src.agent.state import MAX_RETRIES, AgentState, initial_state
from src.database.db_manager import DatabaseManager


def route_after_generation(state: AgentState) -> str:
    """Skip execution if generation already produced a terminal answer."""
    if state.get("final_answer"):
        return "end"
    return "execute"


def route_after_execution(state: AgentState) -> str:
    """Decide between answering, self-correcting, or giving up."""
    if not state.get("sql_error"):
        return "insight"
    if state.get("retry_count", 0) >= MAX_RETRIES:
        return "fallback"
    return "correct"


def route_after_correction(state: AgentState) -> str:
    """A correction that failed to produce SQL ends the run."""
    if state.get("final_answer"):
        return "end"
    return "execute"


def build_graph(db: DatabaseManager):
    """Compile the StateGraph against a specific database connection."""
    workflow = StateGraph(AgentState)

    workflow.add_node("generate_sql", generate_sql)
    workflow.add_node("execute_sql", make_execute_sql(db))
    workflow.add_node("correct_sql", correct_sql)
    workflow.add_node("generate_insight", generate_insight)
    workflow.add_node("fallback", fallback)

    workflow.set_entry_point("generate_sql")

    workflow.add_conditional_edges(
        "generate_sql",
        route_after_generation,
        {"execute": "execute_sql", "end": END},
    )
    workflow.add_conditional_edges(
        "execute_sql",
        route_after_execution,
        {
            "insight": "generate_insight",
            "correct": "correct_sql",
            "fallback": "fallback",
        },
    )
    workflow.add_conditional_edges(
        "correct_sql",
        route_after_correction,
        {"execute": "execute_sql", "end": END},
    )

    workflow.add_edge("generate_insight", END)
    workflow.add_edge("fallback", END)

    return workflow.compile()


class SQLAnalystAgent:
    """Convenience wrapper so the UI only deals with a question in, state out."""

    def __init__(self, db: DatabaseManager | None = None) -> None:
        self.db = db or DatabaseManager()
        self.graph = build_graph(self.db)
        self._schema: str | None = None

    @property
    def schema(self) -> str:
        if self._schema is None:
            self._schema = self.db.get_schema_description()
        return self._schema

    def run(self, question: str) -> AgentState:
        """Execute the workflow end to end and return the final state."""
        state = initial_state(question, self.schema)
        # recursion_limit guards against a routing bug turning into an endless loop.
        return self.graph.invoke(state, config={"recursion_limit": 25})

    def stream(self, question: str):
        """Yield (node_name, partial_state) as each node completes."""
        state = initial_state(question, self.schema)
        for chunk in self.graph.stream(state, config={"recursion_limit": 25}):
            for node_name, update in chunk.items():
                yield node_name, update
