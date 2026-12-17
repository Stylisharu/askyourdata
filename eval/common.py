from __future__ import annotations

import datetime as dt
import decimal
import itertools
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from askyourdata.config import Settings
from askyourdata.executor import Executor
from askyourdata.llm import BaseLLM, MockLLM, make_llm
from askyourdata.pipeline import Pipeline
from askyourdata.schema_context import load_schema_context

EVAL_DIR = ROOT / "eval"


def load_jsonl(path: Path | str) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]


def readonly_dsn(s: Settings) -> str:
    return os.environ.get("READONLY_DSN") or s.dsn()


def oracle_llm(questions: list[dict]) -> MockLLM:
    by_q = {q["question"].strip(): q["sql"] for q in questions}

    def respond(system: str, messages: list[dict]) -> str:
        last = messages[-1]["content"]
        if last.startswith("Question: ") and last[10:].strip() in by_q:
            return f"```sql\n{by_q[last[10:].strip()]}\n```"
        return "The result shows the requested figures."
    return MockLLM(respond, model="oracle")


def build_pipeline(llm: BaseLLM | None = None, settings: Settings | None = None) -> Pipeline:
    s = settings or Settings()
    ex = Executor(readonly_dsn(s), timeout_ms=s.statement_timeout_ms, max_rows=10_000)
    conn = ex.connection()
    schemas = {n: load_schema_context(conn, n) for n in ("public", "raw")}
    return Pipeline(llm or make_llm(s), ex, schemas, today=s.reference_date)


_TS = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(\.\d+)?$")


def norm(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float, decimal.Decimal)):
        f = float(v)
        return round(f, 2) + 0.0
    if isinstance(v, dt.datetime):
        v = v.isoformat()
    elif isinstance(v, dt.date):
        v = v.isoformat()
    if isinstance(v, str):
        s = v.strip()
        m = _TS.match(s)
        if m:
            return m.group(1) if m.group(2) == "00:00:00" else f"{m.group(1)} {m.group(2)}"
        return s
    return str(v)


def _norm_rows(rows: list[list]) -> list[tuple]:
    return [tuple(norm(v) for v in r) for r in rows]


def strict_match(ref: list[list], pred: list[list]) -> bool:
    if len(ref) != len(pred):
        return False
    if not ref:
        return True
    if len(ref[0]) != len(pred[0]):
        return False
    return lenient_match(ref, pred)


def lenient_match(ref: list[list], pred: list[list]) -> bool:
    if len(ref) != len(pred):
        return False
    if not ref:
        return True
    R, P = _norm_rows(ref), _norm_rows(pred)
    nr, np_ = len(R[0]), len(P[0])
    if np_ < nr:
        return False
    ref_cols = [Counter(r[j] for r in R) for j in range(nr)]
    pred_cols = [Counter(p[k] for p in P) for k in range(np_)]
    candidates = [[k for k in range(np_) if pred_cols[k] == ref_cols[j]] for j in range(nr)]
    if any(not c for c in candidates):
        return False
    target = Counter(R)
    tried = 0
    for combo in itertools.product(*candidates):
        if len(set(combo)) != nr:
            continue
        tried += 1
        if Counter(tuple(p[k] for k in combo) for p in P) == target:
            return True
        if tried > 5000:
            break
    return False
