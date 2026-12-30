"""SQLAlchemy access layer for the furniture store database.

Everything the agent touches goes through here so the engine, the read-only
guard and the schema description all live in one place. The connection string
is the only SQLite-specific detail, which keeps a MySQL migration to a config
change.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "furniture_store.db"

# Anything that mutates data or schema is rejected before it reaches the engine.
FORBIDDEN_KEYWORDS = {
    "insert", "update", "delete", "drop", "alter", "create", "replace",
    "truncate", "attach", "detach", "pragma", "vacuum", "reindex", "grant",
    "revoke", "commit", "rollback",
}

# Rows returned to the UI. Large result sets are trimmed so the chat stays usable.
MAX_ROWS = 500


class UnsafeQueryError(Exception):
    """Raised when a generated query would modify the database."""


class QueryExecutionError(Exception):
    """Raised when the database rejects an otherwise permitted query."""


def _strip_sql_comments(query: str) -> str:
    query = re.sub(r"--[^\n]*", " ", query)
    query = re.sub(r"/\*.*?\*/", " ", query, flags=re.DOTALL)
    return query


def validate_query(query: str) -> str:
    """Return a cleaned single SELECT statement or raise UnsafeQueryError."""
    if not query or not query.strip():
        raise UnsafeQueryError("The query is empty.")

    cleaned = _strip_sql_comments(query).strip().rstrip(";").strip()
    if not cleaned:
        raise UnsafeQueryError("The query contains no executable statement.")

    # Multiple statements would let a second, hidden command slip through.
    if ";" in cleaned:
        raise UnsafeQueryError("Only a single statement may be executed.")

    lowered = cleaned.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise UnsafeQueryError("Only SELECT statements are permitted.")

    words = set(re.findall(r"[a-z_]+", lowered))
    blocked = words & FORBIDDEN_KEYWORDS
    if blocked:
        raise UnsafeQueryError(
            f"Query rejected, it contains restricted keyword(s): {', '.join(sorted(blocked))}."
        )

    return cleaned


class DatabaseManager:
    """Thin wrapper around a SQLAlchemy engine with read-only enforcement."""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or os.getenv(
            "DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"
        )
        self._engine: Engine | None = None

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            self._engine = create_engine(self.database_url, future=True)
        return self._engine

    @property
    def db_path(self) -> Path | None:
        """Filesystem path when running on SQLite, otherwise None."""
        if self.database_url.startswith("sqlite:///"):
            return Path(self.database_url.replace("sqlite:///", "", 1))
        return None

    def is_ready(self) -> bool:
        """True when the database is reachable and the core tables exist."""
        try:
            tables = set(inspect(self.engine).get_table_names())
        except SQLAlchemyError:
            return False
        return {"inventory", "customers", "sales", "sale_items"}.issubset(tables)

    def get_table_names(self) -> list[str]:
        try:
            return sorted(inspect(self.engine).get_table_names())
        except SQLAlchemyError:
            return []

    def get_schema_description(self) -> str:
        """Human readable schema used as grounding context for the LLM."""
        inspector = inspect(self.engine)
        blocks: list[str] = []

        for table in sorted(inspector.get_table_names()):
            columns = inspector.get_columns(table)
            lines = [f"TABLE {table}:"]
            for column in columns:
                lines.append(f"  - {column['name']} ({column['type']})")

            for fk in inspector.get_foreign_keys(table):
                local = ", ".join(fk.get("constrained_columns") or [])
                remote_table = fk.get("referred_table")
                remote = ", ".join(fk.get("referred_columns") or [])
                if local and remote_table:
                    lines.append(f"  FK: {local} -> {remote_table}.{remote}")

            blocks.append("\n".join(lines))

        return "\n\n".join(blocks) if blocks else "No tables found."

    def get_sample_rows(self, table: str, limit: int = 3) -> pd.DataFrame:
        """Small preview used by the sidebar schema explorer."""
        if table not in self.get_table_names():
            return pd.DataFrame()
        with self.engine.connect() as connection:
            return pd.read_sql_query(
                text(f"SELECT * FROM {table} LIMIT :limit"),
                connection,
                params={"limit": limit},
            )

    def run_query(self, query: str) -> pd.DataFrame:
        """Validate then execute a read-only query, returning a DataFrame."""
        safe_query = validate_query(query)
        try:
            with self.engine.connect() as connection:
                frame = pd.read_sql_query(text(safe_query), connection)
        except SQLAlchemyError as exc:
            # Unwrap the driver message; the raw SQLAlchemy repr is noisy for the LLM.
            message = str(getattr(exc, "orig", exc)).strip()
            raise QueryExecutionError(message) from exc

        if len(frame) > MAX_ROWS:
            frame = frame.head(MAX_ROWS)
        return frame
