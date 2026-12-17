import json
import sqlite3

from askyourdata.charts import chart_spec
from askyourdata.llm import MockLLM


def test_chart_types():
    assert chart_spec(["n"], [[5]])["type"] == "kpi"
    assert chart_spec(["month", "orders"], [["2018-01-01", 3], ["2018-02-01", 4]])["type"] == "line"
    assert chart_spec(["state", "orders"], [["SP", 3], ["RJ", 4]])["type"] == "bar"
    assert chart_spec(["a", "b"], [["x", "y"], ["z", "w"]])["type"] == "none"
    assert chart_spec([], [])["type"] == "none"


def test_bird_runner_on_tiny_fixture(tmp_path):
    import run_bird
    db_dir = tmp_path / "dev_databases" / "shop"
    db_dir.mkdir(parents=True)
    con = sqlite3.connect(db_dir / "shop.sqlite")
    con.executescript("CREATE TABLE sales (id INTEGER PRIMARY KEY, region TEXT, amount REAL);"
                      "INSERT INTO sales (region, amount) VALUES ('north', 10), ('south', 20), ('north', 5);")
    con.commit()
    con.close()
    item = {"question_id": 1, "db_id": "shop", "question": "Total north sales?", "evidence": "",
            "SQL": "SELECT SUM(amount) FROM sales WHERE region = 'north'", "difficulty": "simple"}
    db = db_dir / "shop.sqlite"
    schema = run_bird.schema_text(db, 3)
    assert "CREATE TABLE sales" in schema and "example rows" in schema

    replies = iter(["```sql\nSELECT SUM(amt) FROM sales WHERE region='north'\n```",
                    "```sql\nSELECT SUM(amount) FROM sales WHERE region='north'\n```"])
    llm = MockLLM(lambda s, m: next(replies))
    r = run_bird.run_one(llm, item, db, schema, retries=2)
    assert r["correct"] and r["attempts"] == 2
