from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics as st
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from common import EVAL_DIR, Settings
from askyourdata.guard import extract_sql
from askyourdata.llm import BaseLLM, make_llm

SYSTEM = """You are an expert SQLite analyst. Write ONE SQLite SELECT query that answers the question.
Use only the tables and columns in the schema; quote identifiers containing spaces with backticks or double quotes.
Use the evidence, when given, to map business terms to columns and values.
Reply with the SQL only, inside one ```sql code block.

### Database schema
{schema}"""
FIX = "That query failed with error: {error}\nReturn a corrected SQLite query in one ```sql code block."


def schema_text(db: Path, samples: int) -> str:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    parts = []
    for name, ddl in con.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        parts.append(ddl.strip() + ";")
        if samples:
            try:
                cur = con.execute(f'SELECT * FROM "{name}" LIMIT {samples}')
                cols = [d[0] for d in cur.description]
                rows = [" | ".join(str(v)[:30] for v in r) for r in cur.fetchall()]
                parts.append(f"/* {len(rows)} example rows from {name}:\n" + " | ".join(cols) + "\n" + "\n".join(rows) + "\n*/")
            except sqlite3.Error:
                pass
    con.close()
    return "\n".join(parts)


def execute(db: Path, sql: str, timeout_s: float = 30.0):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    deadline = time.monotonic() + timeout_s
    con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    try:
        return con.execute(sql).fetchall(), None
    except sqlite3.Error as e:
        return None, str(e)
    finally:
        con.close()


def run_one(llm: BaseLLM, item: dict, db: Path, schema: str, retries: int) -> dict:
    q = item["question"] + (f"\nEvidence: {item['evidence']}" if item.get("evidence") else "")
    msgs = [{"role": "user", "content": q}]
    system = SYSTEM.format(schema=schema)
    tin = tout = 0
    t0 = time.perf_counter()
    for k in range(retries + 1):
        r = llm.complete(system, msgs, max_tokens=800)
        tin, tout = tin + r.input_tokens, tout + r.output_tokens
        sql = extract_sql(r.text)
        rows, err = execute(db, sql)
        if err is None or k == retries:
            break
        msgs = msgs + [{"role": "assistant", "content": f"```sql\n{sql}\n```"},
                       {"role": "user", "content": FIX.format(error=err)}]
    gold, gerr = execute(db, item["SQL"])
    correct = err is None and gerr is None and set(rows) == set(gold)
    return {"question_id": item.get("question_id"), "db_id": item["db_id"], "difficulty": item.get("difficulty", "?"),
            "correct": correct, "sql": sql, "error": err, "attempts": k + 1, "input_tokens": tin,
            "output_tokens": tout, "ms": (time.perf_counter() - t0) * 1000}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bird-dir", required=True)
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--configs", default="schema_plus,self_correct")
    ap.add_argument("--out")
    a = ap.parse_args()

    bird = Path(a.bird_dir)
    data = json.loads((bird / "dev.json").read_text())
    by_diff = defaultdict(list)
    for d in data:
        by_diff[d.get("difficulty", "?")].append(d)
    rng = random.Random(a.seed)
    sample = []
    for diff, items in sorted(by_diff.items()):
        k = round(a.n * len(items) / len(data))
        sample += rng.sample(items, min(k, len(items)))

    cfgs = {"schema_only": (0, 0), "schema_plus": (3, 0), "self_correct": (3, 2)}
    llm = make_llm(Settings())
    out = EVAL_DIR / "results" / (a.out or "bird-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    out.mkdir(parents=True, exist_ok=True)
    schemas: dict = {}
    results = []
    for cfg in a.configs.split(","):
        samples, retries = cfgs[cfg]
        for i, item in enumerate(sample, 1):
            db = bird / "dev_databases" / item["db_id"] / f"{item['db_id']}.sqlite"
            key = (item["db_id"], samples)
            if key not in schemas:
                schemas[key] = schema_text(db, samples)
            r = run_one(llm, item, db, schemas[key], retries)
            r["config"] = cfg
            results.append(r)
            if i % 25 == 0:
                print(f"  {cfg}: {i}/{len(sample)}", flush=True)

    (out / "bird_runs.jsonl").write_text("\n".join(json.dumps(r) for r in results))
    md = ["# BIRD dev sample", "", f"{len(sample)} questions (stratified, seed {a.seed}); model {llm.model}", "",
          "| config | simple | moderate | challenging | all |", "|---|---|---|---|---|"]
    for cfg in a.configs.split(","):
        rs = [r for r in results if r["config"] == cfg]
        acc = lambda d: (f"{100 * st.mean(r['correct'] for r in rs if r['difficulty'] == d):.1f}"
                         if any(r["difficulty"] == d for r in rs) else "-")
        md.append(f"| {cfg} | {acc('simple')} | {acc('moderate')} | {acc('challenging')} | "
                  f"**{100 * st.mean(r['correct'] for r in rs):.1f}** |")
    (out / "bird_summary.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
