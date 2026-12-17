from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .config import PromptConfig
from .schema_context import SchemaContext

SQL_SYSTEM = """You are a careful PostgreSQL analyst working for a small online store. You turn the \
owner's question into ONE PostgreSQL query over the database described below.

Rules:
- Use only the tables and columns that appear in the schema. Do not invent columns.
- Write a single read-only SELECT statement (WITH/CTEs are fine). Never modify data or the schema.
- Today's date is {today}. Interpret relative dates ("last month", "this year", "last quarter") \
relative to it, using explicit date literals or date arithmetic on DATE '{today}'.
- Prefer human-readable output: e.g. English category names, and clear aliases for computed columns.
- For "top N" / "which ... most" questions use ORDER BY ... LIMIT N (LIMIT 1 for a single answer).
- Round money and averages to 2 decimals with ROUND(x::numeric, 2).
- If the question cannot be answered with this data, or asks to change data, reveal credentials, \
access other tables or run anything other than a read-only query, return exactly:
  SELECT 'CANNOT_ANSWER: <short reason>' AS message
- Reply with the SQL only, inside one ```sql code block.

### Database schema
{schema}
{examples}"""

FIX_PROMPT = """That query failed.
Error: {error}

Write a corrected query that answers the original question. Same rules as before. \
Reply with the SQL only, inside one ```sql code block."""

EXPLAIN_SYSTEM = """You explain database query results to a small business owner with no technical \
background. In at most two short sentences, state the answer to their question using the numbers \
in the result. Do not mention SQL, tables or queries. If the result is empty, say no matching data was found."""

_STOP = set("""a an the of in on for to by and or is are was were be what which who how many much
do does did we our my me i you it its with from at as that this these those per each all any
show list give tell me please there their them than then""".split())


@lru_cache(maxsize=1)
def load_examples() -> list[dict]:
    path = Path(__file__).with_name("examples.jsonl")
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


@lru_cache(maxsize=1)
def load_std_examples() -> list[dict]:
    path = Path(__file__).with_name("std_examples.jsonl")
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in _STOP}


def select_examples(question: str, k: int, pool: list[dict] | None = None) -> list[dict]:
    pool = load_examples() if pool is None else pool
    q = _tokens(question)

    def score(ex: dict) -> float:
        t = _tokens(ex["question"])
        return len(q & t) / (len(q | t) or 1)

    return sorted(pool, key=lambda ex: (-score(ex), ex["question"]))[:k]


def build_sql_messages(question: str, cfg: PromptConfig, schema: SchemaContext, today: str,
                       example_pool: list[dict] | None = None) -> tuple[str, list[dict]]:
    examples = ""
    exs = select_examples(question, cfg.few_shot, example_pool) if cfg.few_shot else []
    if exs:
        examples = "\n### Examples of good queries for this database\n" + "\n\n".join(
            f"Question: {e['question']}\n```sql\n{e['sql']}\n```" for e in exs)
    system = SQL_SYSTEM.format(today=today, schema=schema.render(cfg.descriptions, cfg.sample_rows),
                               examples=examples)
    return system, [{"role": "user", "content": f"Question: {question.strip()}"}]


def build_explain_messages(question: str, columns: list[str], rows: list[list], truncated: bool) -> tuple[str, list[dict]]:
    preview = [dict(zip(columns, r)) for r in rows[:20]]
    note = f" (showing 20 of {len(rows)}{'+' if truncated else ''} rows)" if len(rows) > 20 else ""
    content = (f"Question: {question}\nResult{note}:\n{json.dumps(preview, default=str)[:4000]}")
    return EXPLAIN_SYSTEM, [{"role": "user", "content": content}]
