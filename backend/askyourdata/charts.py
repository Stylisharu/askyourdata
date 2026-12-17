from __future__ import annotations

import re

_DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?([T ][\d:.]+)?$")
_TIME_WORDS = ("date", "day", "week", "month", "quarter", "year", "period")


def _numeric(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def chart_spec(columns: list[str], rows: list[list]) -> dict:
    if not rows or not columns:
        return {"type": "none"}
    if len(rows) == 1 and len(columns) == 1 and _numeric(rows[0][0]):
        return {"type": "kpi", "label": columns[0], "value": rows[0][0]}
    if len(columns) < 2 or len(rows) < 2 or len(rows) > 60:
        return {"type": "none"}

    numeric_cols = [i for i in range(len(columns)) if all(_numeric(r[i]) or r[i] is None for r in rows)
                    and any(_numeric(r[i]) for r in rows)]
    label_cols = [i for i in range(len(columns)) if i not in numeric_cols]
    if not numeric_cols:
        return {"type": "none"}
    x = label_cols[0] if label_cols else 0
    ys = [i for i in numeric_cols if i != x][:3]
    if not ys:
        return {"type": "none"}

    xs = [r[x] for r in rows]
    is_time = (all(isinstance(v, str) and _DATE.match(v) for v in xs)
               or any(w in columns[x].lower() for w in _TIME_WORDS))
    return {"type": "line" if is_time else "bar", "x": columns[x], "y": [columns[i] for i in ys],
            "labels": [str(v) for v in xs], "series": [[r[i] for r in rows] for i in ys]}
