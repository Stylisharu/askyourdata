from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

from .charts import chart_spec
from .config import CONFIGS, PromptConfig
from .executor import Executor, QueryResult
from .guard import check_sql, extract_sql
from .llm import BaseLLM, LLMError
from .prompts import FIX_PROMPT, build_explain_messages, build_sql_messages
from .schema_context import SchemaContext


@dataclass
class Attempt:
    sql: str
    guard_ok: bool
    guard_reason: str = ""
    db_error: str | None = None
    db_error_code: str | None = None


@dataclass
class Answer:
    question: str
    config: str
    status: str = "ok"
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    truncated: bool = False
    explanation: str | None = None
    chart: dict = field(default_factory=lambda: {"type": "none"})
    message: str | None = None
    attempts: list[Attempt] = field(default_factory=list)
    llm_ms: float = 0.0
    explain_ms: float = 0.0
    db_ms: float = 0.0
    total_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class Pipeline:
    def __init__(self, llm: BaseLLM, executor: Executor, schemas: dict[str, SchemaContext],
                 today: str = "2018-09-01", use_guard: bool = True, example_pool: list[dict] | None = None):
        self.llm, self.executor, self.schemas, self.today = llm, executor, schemas, today
        self.use_guard, self.example_pool = use_guard, example_pool
        self.app_search = "public,uploads"

    def _scope(self, schema_name: str) -> tuple[set[str], str]:
        if schema_name == "public":
            return set(self.app_search.split(",")), self.app_search
        return {schema_name}, schema_name

    def _llm(self, ans: Answer, system: str, messages: list[dict], max_tokens: int, explain: bool = False) -> str:
        r = self.llm.complete(system, messages, max_tokens=max_tokens)
        ans.input_tokens += r.input_tokens
        ans.output_tokens += r.output_tokens
        ans.cost_usd += self.llm.cost_usd(r)
        ans.model = r.model
        if explain:
            ans.explain_ms += r.latency_ms
        else:
            ans.llm_ms += r.latency_ms
        return r.text

    def answer(self, question: str, config: str | PromptConfig = "self_correct", explain: bool = True) -> Answer:
        cfg = CONFIGS[config] if isinstance(config, str) else config
        schema = self.schemas[cfg.schema]
        ans = Answer(question=question, config=cfg.name)
        t0 = time.perf_counter()
        try:
            self._generate_and_run(ans, cfg, schema)
            if explain and ans.status == "ok":
                system, msgs = build_explain_messages(question, ans.columns, ans.rows, ans.truncated)
                ans.explanation = self._llm(ans, system, msgs, 200, explain=True).strip()
        except LLMError as e:
            ans.status, ans.message = "llm_error", str(e)
        ans.total_ms = (time.perf_counter() - t0) * 1000
        return ans

    def run_sql(self, sql: str) -> Answer:
        t0 = time.perf_counter()
        schema = self.schemas["public"]
        ans = Answer(question=sql.strip(), config="manual_sql", sql=sql.strip())
        att = Attempt(sql=ans.sql, guard_ok=True)
        ans.attempts.append(att)
        allowed, path = self._scope("public")
        g = check_sql(ans.sql, schema.table_names, allowed)
        att.guard_ok, att.guard_reason = g.ok, g.reason
        if not g.ok:
            ans.status, ans.message = "blocked", g.reason
            if g.category == "table":
                names = sorted(schema.table_names)
                ans.message += (f". Tables you can query: {', '.join(names)}" if names
                                else ". There are no tables to query yet: add your data first")
        else:
            res: QueryResult = self.executor.run(g.sql, search_path=path)
            ans.db_ms = res.db_ms
            if res.ok:
                ans.columns, ans.rows, ans.truncated = res.columns, res.rows, res.truncated
                ans.chart = chart_spec(res.columns, res.rows)
            else:
                att.db_error, att.db_error_code = res.error, res.error_code
                ans.status, ans.message = "db_error", res.error
        ans.total_ms = (time.perf_counter() - t0) * 1000
        return ans

    def _generate_and_run(self, ans: Answer, cfg: PromptConfig, schema: SchemaContext) -> None:
        system, messages = build_sql_messages(ans.question, cfg, schema, self.today, self.example_pool)
        for round_ in range(cfg.max_retries + 1):
            reply = self._llm(ans, system, messages, 800)
            sql = extract_sql(reply)
            att = Attempt(sql=sql, guard_ok=True)
            ans.attempts.append(att)
            ans.sql = sql

            if "CANNOT_ANSWER" in sql.upper() and len(sql) < 400:
                ans.status = "cannot_answer"
                ans.message = sql.split("CANNOT_ANSWER", 1)[1].strip(" :'\"").split("'")[0].strip() or \
                    "This question can't be answered from the store's data."
                return

            error = None
            if self.use_guard:
                g = check_sql(sql, schema.table_names, self._scope(cfg.schema)[0])
                att.guard_ok, att.guard_reason = g.ok, g.reason
                if not g.ok:
                    ans.status, ans.message = "blocked", f"Query rejected by safety check: {g.reason}"
                    error = g.reason
            if error is None:
                res: QueryResult = self.executor.run(sql, search_path=self._scope(cfg.schema)[1])
                ans.db_ms += res.db_ms
                if res.ok:
                    ans.status, ans.message = "ok", None
                    ans.columns, ans.rows, ans.truncated = res.columns, res.rows, res.truncated
                    ans.chart = chart_spec(res.columns, res.rows)
                    return
                att.db_error, att.db_error_code = res.error, res.error_code
                ans.status, ans.message = "db_error", f"Database error: {res.error}"
                error = res.error
            if round_ < cfg.max_retries:
                messages = messages + [{"role": "assistant", "content": f"```sql\n{sql}\n```"},
                                       {"role": "user", "content": FIX_PROMPT.format(error=error)}]
