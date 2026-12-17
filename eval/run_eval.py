from __future__ import annotations

import argparse
import csv
import statistics as st
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from common import (EVAL_DIR, Executor, Settings, build_pipeline, lenient_match, load_jsonl, oracle_llm,
                    readonly_dsn, strict_match)
import json

_local = threading.local()


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(EVAL_DIR / "questions.jsonl"))
    ap.add_argument("--configs", default="schema_only,schema_plus,few_shot,self_correct")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--ids", help="comma-separated question ids to run (default: all)")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--explain", action="store_true", help="also time the result-explanation call")
    ap.add_argument("--oracle", action="store_true", help="mock LLM that returns the reference SQL")
    ap.add_argument("--out", help="output dir (default eval/results/<timestamp>)")
    a = ap.parse_args()

    qs = load_jsonl(a.questions)
    if a.ids:
        keep = set(a.ids.split(","))
        qs = [q for q in qs if q["id"] in keep]
    if a.limit:
        qs = qs[: a.limit]
    configs = a.configs.split(",")
    s = Settings()
    out = EVAL_DIR / "results" / (a.out or datetime.now().strftime("%Y%m%d-%H%M%S") + ("-oracle" if a.oracle else ""))
    out.mkdir(parents=True, exist_ok=True)

    gold_ex = Executor(readonly_dsn(s), timeout_ms=60_000, max_rows=10_000)
    gold = {}
    for q in qs:
        r = gold_ex.run(q["sql"])
        if not r.ok:
            raise SystemExit(f"reference SQL for {q['id']} fails: {r.error}")
        gold[q["id"]] = r.rows
    gold_ex.close()
    print(f"{len(qs)} questions x {len(configs)} configs x {a.repeats} repeats -> {out}")

    def pipeline():
        if not hasattr(_local, "p"):
            _local.p = build_pipeline(oracle_llm(qs) if a.oracle else None, s)
        return _local.p

    def job(q, cfg, rep):
        ans = pipeline().answer(q["question"], cfg, explain=a.explain)
        ref = gold[q["id"]]
        ok = ans.status == "ok"
        return {
            "id": q["id"], "difficulty": q["difficulty"], "config": cfg, "repeat": rep,
            "question": q["question"], "status": ans.status,
            "strict": ok and strict_match(ref, ans.rows), "lenient": ok and lenient_match(ref, ans.rows),
            "sql": ans.sql, "gold_sql": q["sql"], "n_attempts": len(ans.attempts),
            "first_attempt_failed": len(ans.attempts) > 1,
            "attempt_errors": [x.guard_reason or x.db_error for x in ans.attempts if (x.guard_reason or x.db_error)],
            "message": ans.message, "rows_returned": len(ans.rows), "rows_expected": len(ref),
            "llm_ms": ans.llm_ms, "explain_ms": ans.explain_ms, "db_ms": ans.db_ms, "total_ms": ans.total_ms,
            "input_tokens": ans.input_tokens, "output_tokens": ans.output_tokens, "cost_usd": ans.cost_usd,
            "model": ans.model,
        }

    jobs = [(q, c, r) for r in range(a.repeats) for c in configs for q in qs]
    rows, t0 = [], time.time()
    with ThreadPoolExecutor(a.workers) as pool, (out / "runs.jsonl").open("w") as f:
        futs = [pool.submit(job, *j) for j in jobs]
        for i, fu in enumerate(as_completed(futs), 1):
            r = fu.result()
            rows.append(r)
            f.write(json.dumps(r, default=str) + "\n")
            f.flush()
            if i % 20 == 0 or i == len(futs):
                print(f"  {i}/{len(futs)} done ({time.time() - t0:.0f}s)", flush=True)

    summarize(rows, configs, out)


def summarize(rows: list[dict], configs: list[str], out) -> None:
    diffs = ["easy", "medium", "hard", "all"]
    table = []
    for cfg in configs:
        rc = [r for r in rows if r["config"] == cfg]
        reps = sorted({r["repeat"] for r in rc})
        line = {"config": cfg, "n": len(rc)}
        for d in diffs:
            sub = [r for r in rc if d == "all" or r["difficulty"] == d]
            for metric in ("strict", "lenient"):
                per_rep = [100 * st.mean(r[metric] for r in sub if r["repeat"] == k) for k in reps
                           if any(r["repeat"] == k for r in sub)]
                line[f"{metric}_{d}"] = round(st.mean(per_rep), 1) if per_rep else 0.0
                line[f"{metric}_{d}_sd"] = round(st.stdev(per_rep), 1) if len(per_rep) > 1 else 0.0
        tot = [r["total_ms"] for r in rc]
        line.update({
            "status_ok_pct": round(100 * st.mean(r["status"] == "ok" for r in rc), 1),
            "blocked_or_error_pct": round(100 * st.mean(r["status"] in ("blocked", "db_error") for r in rc), 1),
            "self_corrected_pct": round(100 * st.mean(r["first_attempt_failed"] for r in rc), 1),
            "latency_p50_ms": round(pct(tot, .5)), "latency_p95_ms": round(pct(tot, .95)),
            "llm_ms_mean": round(st.mean(r["llm_ms"] for r in rc)), "db_ms_mean": round(st.mean(r["db_ms"] for r in rc), 1),
            "explain_ms_mean": round(st.mean(r["explain_ms"] for r in rc)),
            "tokens_in_mean": round(st.mean(r["input_tokens"] for r in rc)),
            "tokens_out_mean": round(st.mean(r["output_tokens"] for r in rc)),
            "cost_per_question_usd": round(st.mean(r["cost_usd"] for r in rc), 6),
        })
        table.append(line)

    with (out / "summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(table[0]))
        w.writeheader()
        w.writerows(table)

    md = ["# AskYourData evaluation", "",
          f"Model: {rows[0]['model'] if rows else '-'}; runs: {len(rows)}", "",
          "## Execution accuracy (%; strict = exact result set, lenient = extra columns allowed)", "",
          "| config | easy | medium | hard | all (strict) | all (lenient) |", "|---|---|---|---|---|---|"]
    for t in table:
        sd = lambda k: f" ± {t[k + '_sd']}" if t[k + "_sd"] else ""
        md.append(f"| {t['config']} | {t['strict_easy']}{sd('strict_easy')} | {t['strict_medium']}{sd('strict_medium')} | "
                  f"{t['strict_hard']}{sd('strict_hard')} | **{t['strict_all']}**{sd('strict_all')} | {t['lenient_all']}{sd('lenient_all')} |")
    md += ["", "## Behaviour, latency and cost (per question)", "",
           "| config | ran OK % | blocked/DB error % | self-corrected % | p50 ms | p95 ms | LLM ms | DB ms | tokens in/out | cost USD |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for t in table:
        md.append(f"| {t['config']} | {t['status_ok_pct']} | {t['blocked_or_error_pct']} | {t['self_corrected_pct']} | "
                  f"{t['latency_p50_ms']} | {t['latency_p95_ms']} | {t['llm_ms_mean']} | {t['db_ms_mean']} | "
                  f"{t['tokens_in_mean']}/{t['tokens_out_mean']} | {t['cost_per_question_usd']} |")

    fails = defaultdict(list)
    for r in rows:
        if not r["strict"] and r["repeat"] == 0:
            fails[r["config"]].append(r)
    md += ["", "## Failures (repeat 0)", ""]
    for cfg in configs:
        md.append(f"### {cfg} ({len(fails[cfg])})")
        for r in sorted(fails[cfg], key=lambda r: r["id"]):
            why = r["message"] or ("extra columns only" if r["lenient"] else
                                   f"wrong result ({r['rows_returned']} rows vs {r['rows_expected']} expected)")
            md.append(f"- **{r['id']}** {r['question']} — {why}")
        md.append("")
    (out / "summary.md").write_text("\n".join(md))
    print("\n".join(md[:8 + len(table)]))
    print(f"\nwrote {out}/summary.md, summary.csv, runs.jsonl")


if __name__ == "__main__":
    main()
