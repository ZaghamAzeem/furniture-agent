"""Prompt templates for SQL generation, correction and insight synthesis."""

from __future__ import annotations

SQL_RULES = """Rules you must follow:
- Target dialect is SQLite. Only use functions SQLite supports.
- Return exactly one SELECT statement. Never write INSERT, UPDATE, DELETE,
  DROP, ALTER, CREATE or PRAGMA.
- Dates are stored as TEXT in YYYY-MM-DD format. Use date('now'),
  date('now', '-30 day') or strftime('%Y-%m', sale_date) for time filters.
- Profit per line item is (sale_items.unit_price - inventory.cost_price) * quantity.
  Catalogue margin is inventory.selling_price - inventory.cost_price.
- A product needs restocking when current_stock < minimum_stock.
- Join sales to customers on customer_id, sale_items to sales on sale_id, and
  sale_items to inventory on product_id.
- Always return readable labels (product_name, category, customer name) next to
  aggregated numbers instead of bare ids.
- Round monetary aggregates to 2 decimal places and alias every computed column.
- Add a LIMIT when the question implies a top-N or when the result could be large.
- Output raw SQL only. No markdown fences, no commentary."""

GENERATE_SQL_PROMPT = """You are a senior SQL analyst for a furniture retail store.
Translate the owner's question into a single SQLite query against the schema below.

Database schema:
{schema}

{rules}

Question: {question}

SQL:"""

CORRECT_SQL_PROMPT = """You are debugging a failed SQLite query for a furniture retail store.

Database schema:
{schema}

Original question: {question}

Query that failed:
{sql_query}

Database error:
{sql_error}

Work out what the error means (a wrong column or table name, a bad join, an
unsupported function, a grouping mistake) and rewrite the query so it answers the
original question correctly.

{rules}

Corrected SQL:"""

INSIGHT_PROMPT = """You are a business analyst reporting to the owner of a furniture store.
Answer their question using the query results below.

Question: {question}

SQL executed:
{sql_query}

Rows returned: {row_count}
Results (up to 30 rows shown):
{results}

Write the answer as if you are talking to the owner:
- Lead with the direct answer in one sentence.
- Add two or three short supporting points with the actual numbers.
- Format money as PKR with thousands separators.
- Point out anything worth acting on, such as low stock or unpaid invoices, only
  if the data shows it.
- If no rows came back, say so plainly and suggest what to check.
- Do not mention SQL, tables, columns or the query itself.
- Keep it under 120 words and use plain text, no headings.

Answer:"""

FALLBACK_ANSWER = (
    "I could not build a working query for that question after three attempts. "
    "Try narrowing it down, for example naming a specific product, category or "
    "date range, and I will run it again."
)

EMPTY_QUESTION_ANSWER = (
    "I did not catch a question there. Ask me about stock levels, sales, "
    "customers or profit margins and I will look it up."
)
