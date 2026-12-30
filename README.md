<<<<<<< HEAD
# Furniture Store SQL Analyst Agent

A self-correcting SQL agent that lets a furniture store owner interrogate their own
database in plain English. Ask "which products are below their minimum stock level?"
and you get a written answer, the numbers behind it, and a full view of the SQL the
agent wrote to get there.

The interesting part is not the text-to-SQL translation. It is what happens when the
translation is wrong. Instead of returning a stack trace, the agent reads the database
error, reasons about it against the schema, rewrites the query, and tries again, up to
three times before it admits defeat.

---

## Why I built it

I was helping a family friend who runs a furniture showroom. All of his inventory and
sales data sits in a database, and every question he had ("what is still unpaid?",
"which category actually makes money?") turned into a request for someone technical to
write a query. The data was there, the access was not.

The goal was a tool he could use himself, that was honest about what it was doing, and
that could not damage anything by accident. That produced three hard requirements:

1. **Read-only, always.** The model can propose whatever it likes; the application layer
   decides what actually runs.
2. **Show your work.** Every generated query, execution result and correction is visible
   in the UI, so a wrong answer can be spotted rather than trusted blindly.
3. **Recover from failure.** LLMs hallucinate column names. The system needs to treat
   that as a normal event with a recovery path, not as a crash.

---

## Architecture

The workflow is a LangGraph `StateGraph`. Each node returns a partial state update and a
trace entry, and the conditional edges decide whether to answer, retry or stop.

```mermaid
graph TD
    A([User question]) --> B[generate_sql]
    B -->|SQL drafted| C[execute_sql]
    B -->|model unavailable| G([Answer])

    C -->|success| D[generate_insight]
    C -->|error and retries left| E[correct_sql]
    C -->|error and retry budget spent| F[fallback]

    E -->|rewritten SQL| C
    E -->|model unavailable| G

    D --> G
    F --> G

    subgraph Guardrails
        H[validate_query<br/>SELECT only, single statement]
    end

    C -.->|every query passes through| H
```

| Node | Responsibility |
| --- | --- |
| `generate_sql` | Turns the question plus the live schema into a single SQLite `SELECT`. |
| `execute_sql` | Validates, then runs the query read-only. On failure it records the driver error and increments the retry counter. |
| `correct_sql` | Receives the failed query *and* the exact database error, diagnoses the mistake, and rewrites the query. |
| `generate_insight` | Converts the result set into a short business answer with real numbers. |
| `fallback` | Terminal node after three failed attempts, returns a graceful message instead of an error. |

### State

```python
class AgentState(TypedDict, total=False):
    question: str
    schema: str
    sql_query: str
    db_results: pd.DataFrame | None
    sql_error: str
    final_answer: str
    retry_count: int
    trace: list[TraceStep]
```

`trace` is what powers the transparency panel in the UI. Each node appends one entry, so
the front end can stream the agent's reasoning as it happens without knowing anything
about the graph internals.

### Self-correction in practice

A typical recovery, taken straight from the trace of a real run:

```
generate_sql    SELECT product_name, stock_qty FROM inventory WHERE stock_qty < minimum_stock
execute_sql     failed: no such column: stock_qty
correct_sql     attempt 1 of 3, rewriting the query
                SELECT product_name, current_stock, minimum_stock FROM inventory
                WHERE current_stock < minimum_stock ORDER BY current_stock LIMIT 10
execute_sql     returned 10 rows
generate_insight answer ready
```

The correction prompt gets the schema, the original question, the broken SQL and the raw
driver message. That combination is usually enough to fix column and join mistakes on the
first retry.

---

## Security model

The LLM never touches the database directly. Every query goes through
`validate_query()` in [`src/database/db_manager.py`](src/database/db_manager.py), which:

- strips comments first, so nothing can hide behind `--` or `/* */`
- rejects anything that is not a single `SELECT` or `WITH` statement
- rejects a statement containing a `;`, which blocks stacked queries
- rejects a blocklist of mutating keywords (`INSERT`, `UPDATE`, `DELETE`, `DROP`,
  `ALTER`, `CREATE`, `PRAGMA`, `ATTACH`, and others)
- caps returned rows so a runaway `SELECT *` cannot flood the UI

A rejected query is not a dead end: it is fed back into the correction loop as an error,
exactly like a syntax mistake would be.

Everything else degrades rather than crashes. A missing API key, a provider timeout, an
empty question or a query that returns zero rows all produce a readable message in the
chat. If the database call succeeds but the summarisation call fails, the app still shows
the table.

---

## Tech stack

| Layer | Choice | Reason |
| --- | --- | --- |
| Orchestration | LangGraph | Explicit state machine with conditional edges, which is what a retry loop actually is. |
| LLM | Gemini via `langchain-google-genai` | Fast and inexpensive for schema-grounded generation. |
| Database | SQLite through SQLAlchemy | Zero setup for a demo; swapping in MySQL is a connection string change. |
| Front end | Streamlit | Chat, streaming status and native dataframes without writing a front end. |
| Data | pandas | Result handling and display. |

---

## Running it locally

Requires Python 3.11 or newer.

```bash
git clone <your-repo-url>
cd "AI Agent"

python -m venv .venv
.venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate

pip install -r requirements.txt
```

Add your key:

```bash
cp .env.example .env
```

```env
GOOGLE_API_KEY=your_key_here
GEMINI_MODEL=gemini-2.5-flash
DATABASE_URL=sqlite:///data/furniture_store.db
```

A free key comes from [Google AI Studio](https://aistudio.google.com/app/apikey). You can
also paste it into the sidebar at runtime if you would rather not write it to disk.

Build the database, then start the app:

```bash
python data/setup_db.py
streamlit run app.py
```

The generator is seeded, so everyone gets the same 50 products, 60 customers, 180
invoices and 338 line items spread across the last twelve months. Twelve products sit
below their reorder point on purpose, and a share of invoices are left `Partial` or
`Pending`, so the interesting questions have interesting answers.

---

## Questions worth asking

- Which products are below their minimum stock level?
- What were my total sales in the last 90 days?
- Which category makes me the most profit?
- Who are my top 5 customers by spend?
- How much money is still outstanding on unpaid invoices?
- What is my average margin on sofas compared to chairs?
- Which products have not sold at all this year?

---

## Project structure

```
.
├── src/
│   ├── agent/
│   │   ├── graph.py         # StateGraph wiring and routing functions
│   │   ├── nodes.py         # generate / execute / correct / explain
│   │   ├── prompts.py       # prompt templates and SQL dialect rules
│   │   └── state.py         # AgentState, trace helpers, retry limit
│   └── database/
│       └── db_manager.py    # SQLAlchemy engine, schema reflection, read-only guard
├── data/
│   └── setup_db.py          # schema + seeded synthetic data
├── app.py                   # Streamlit chat interface
├── requirements.txt
└── .env.example
```

---

## Notes and next steps

The database schema is reflected at runtime rather than hardcoded into the prompt, so
adding a table to `setup_db.py` makes it queryable without touching the agent. The same
holds for a migration to MySQL, which needs a new `DATABASE_URL` and a driver.

Things I would add next:

- Charting when the result set is time series shaped, so trends are visible without
  reading rows.
- A semantic layer for business terms ("margin", "dead stock") so the definitions live in
  one place rather than in the prompt.
- Caching of question and SQL pairs that were confirmed correct, to cut latency and cost
  on repeat questions.
=======
# furniture-agent
AI agent for Furniture shop
>>>>>>> 6672a9e4562ca0d8c83717ce4860bb6c10e18d45
