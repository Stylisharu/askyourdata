from __future__ import annotations

import argparse
import csv
import json
import os
import re
import statistics as st
from datetime import datetime

import psycopg

from common import EVAL_DIR, ROOT, Settings, load_jsonl
from askyourdata.guard import check_sql

APP_TABLES = {"orders", "order_items", "order_payments", "order_reviews", "customers", "sellers",
              "products", "product_categories"}
INDEX_NAMES = re.findall(r"INDEX IF NOT EXISTS (\w+)", (ROOT / "db" / "indexes.sql").read_text())
LARGE_TABLE_ROWS = 10_000


def walk(plan: dict):
    yield plan
    for p in plan.get("Plans", []):
        yield from walk(p)


def measure(cur, sql: str, reps: int, big_tables: set[str]) -> dict:
    times, plan = [], None
    for _ in range(reps):
        cur.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}", prepare=False)
        doc = cur.fetchone()[0][0]
        times.append(doc["Execution Time"])
        plan = doc
    nodes = list(walk(plan["Plan"]))
    seq = sorted({n["Relation Name"] for n in nodes if n["Node Type"] == "Seq Scan" and n.get("Relation Name") in big_tables})
    return {"exec_ms": round(st.median(times), 3), "plan_ms": round(plan["Planning Time"], 3),
            "seq_scans_large": seq, "index_scans": sum(n["Node Type"].startswith(("Index", "Bitmap Index")) for n in nodes),
            "shared_hit": plan["Plan"].get("Shared Hit Blocks", 0), "shared_read": plan["Plan"].get("Shared Read Blocks", 0),
            "top_node": plan["Plan"]["Node Type"], "est_rows": plan["Plan"]["Plan Rows"], "actual_rows": plan["Plan"]["Actual Rows"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(EVAL_DIR / "questions.jsonl"))
    ap.add_argument("--runs", help="runs.jsonl from run_eval.py to also profile generated SQL")
    ap.add_argument("--config", default="self_correct")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--out")
    a = ap.parse_args()

    s = Settings()
    owner_dsn = os.environ.get("OWNER_DSN") or (f"host={s.db_host} port={s.db_port} dbname={s.db_name} user=app_owner "
                                               f"sslmode={s.db_sslmode} " + (f"password={os.environ['APP_OWNER_PASSWORD']}"
                                                                              if os.environ.get("APP_OWNER_PASSWORD") else ""))
    items = [{"id": q["id"], "difficulty": q["difficulty"], "kind": "gold", "sql": q["sql"]} for q in load_jsonl(a.questions)]
    if a.runs:
        for r in load_jsonl(a.runs):
            if r["config"] == a.config and r["repeat"] == 0 and r["status"] == "ok" and r["sql"]:
                items.append({"id": r["id"], "difficulty": r["difficulty"], "kind": "generated", "sql": r["sql"],
                              "correct": r["strict"]})

    out_dir = EVAL_DIR / "results" / (a.out or "explain-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    with psycopg.connect(owner_dsn, autocommit=False) as conn:
        cur = conn.cursor()
        sizes = dict(cur.execute("SELECT relname, reltuples::bigint FROM pg_class WHERE relname = ANY(%s)",
                                 (list(APP_TABLES),)).fetchall())
        big = {t for t, n in sizes.items() if n >= LARGE_TABLE_ROWS}
        conn.rollback()
        for variant in ("with_indexes", "no_secondary_indexes"):
            for it in items:
                if not check_sql(it["sql"], APP_TABLES).ok:
                    continue
                try:
                    cur.execute("SET LOCAL statement_timeout = '60s'")
                    if variant == "no_secondary_indexes":
                        for ix in INDEX_NAMES:
                            cur.execute(f"DROP INDEX IF EXISTS {ix}")
                    m = measure(cur, it["sql"], a.reps, big)
                except psycopg.Error as e:
                    m = {"error": str(e).splitlines()[0]}
                finally:
                    conn.rollback()
                rows.append({**{k: v for k, v in it.items() if k != "sql"}, "variant": variant, **m})
            print(f"{variant}: profiled {len(items)} queries", flush=True)

    keys = sorted({k for r in rows for k in r}, key=lambda k: (k not in ("id", "kind", "variant"), k))
    with (out_dir / "explain.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow({k: json.dumps(v) if isinstance(v, list) else v for k, v in r.items()})

    def agg(kind, variant):
        sub = [r for r in rows if r["kind"] == kind and r["variant"] == variant and "exec_ms" in r]
        if not sub:
            return None
        return {"n": len(sub), "median_ms": round(st.median(r["exec_ms"] for r in sub), 2),
                "p95_ms": round(sorted(r["exec_ms"] for r in sub)[int(.95 * (len(sub) - 1))], 2),
                "total_ms": round(sum(r["exec_ms"] for r in sub), 1),
                "with_large_seq_scan": sum(bool(r["seq_scans_large"]) for r in sub)}

    md = ["# Query processing analysis", "", f"Large tables (>= {LARGE_TABLE_ROWS:,} rows): {', '.join(sorted(big)) or 'none'}", "",
          "| SQL | indexes | queries | median exec ms | p95 exec ms | total ms | queries with seq scan on a large table |",
          "|---|---|---|---|---|---|---|"]
    for kind in ("gold", "generated"):
        for variant in ("with_indexes", "no_secondary_indexes"):
            g = agg(kind, variant)
            if g:
                md.append(f"| {kind} | {variant} | {g['n']} | {g['median_ms']} | {g['p95_ms']} | {g['total_ms']} | {g['with_large_seq_scan']} |")

    gen = {r["id"]: r for r in rows if r["kind"] == "generated" and r["variant"] == "with_indexes" and "exec_ms" in r}
    gold = {r["id"]: r for r in rows if r["kind"] == "gold" and r["variant"] == "with_indexes" and "exec_ms" in r}
    pairs = [(gold[i]["exec_ms"], gen[i]["exec_ms"]) for i in gen if i in gold and gen[i].get("correct")]
    if pairs:
        ratios = [g2 / max(g1, 1e-3) for g1, g2 in pairs]
        slow = sorted(((gen[i]["exec_ms"] / max(gold[i]["exec_ms"], 1e-3), i) for i in gen if i in gold and gen[i].get("correct")), reverse=True)[:5]
        md += ["", "## Generated vs reference SQL (correct answers only)", "",
               f"- pairs: {len(pairs)}; median time ratio generated/reference: {st.median(ratios):.2f}",
               f"- generated slower by >2x: {sum(r > 2 for r in ratios)}; faster by >2x: {sum(r < .5 for r in ratios)}",
               "- slowest relative to reference: " + ", ".join(f"{i} ({r:.1f}x)" for r, i in slow)]
    (out_dir / "explain_summary.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
