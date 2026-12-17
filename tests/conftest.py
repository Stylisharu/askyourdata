import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "eval"))

READONLY_DSN = os.environ.get("TEST_READONLY_DSN", "host=localhost dbname=askyourdata user=app_readonly password=readonly_dev_pw")


@pytest.fixture(scope="session")
def ro_dsn():
    import psycopg
    try:
        psycopg.connect(READONLY_DSN, connect_timeout=2).close()
    except Exception as e:
        pytest.skip(f"database not available ({e}); run db/setup_db.py first")
    return READONLY_DSN


UPLOAD_DSN = os.environ.get("TEST_UPLOAD_DSN", "host=localhost dbname=askyourdata user=app_uploader password=uploader_dev_pw")


@pytest.fixture(autouse=True)
def _demo_data_source():
    try:
        from askyourdata import uploads
        uploads.set_setting(UPLOAD_DSN, "source", "demo")
    except Exception:
        pass
    yield


def clear_own_data(up_dsn: str = UPLOAD_DSN) -> None:
    import psycopg
    from askyourdata import uploads
    with psycopg.connect(up_dsn) as c:
        left = [r[0] for r in c.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'uploads' AND tablename NOT LIKE '\\_%'")]
        for stmt in ("DELETE FROM std.orders", "DELETE FROM std.products", "DELETE FROM std.customers",
                     "DELETE FROM ingest.raw_batches", "DELETE FROM ingest.sync_runs", "DELETE FROM ingest.connections"):
            c.execute(stmt)
        c.commit()
    for t in left:
        uploads.delete_table(up_dsn, t)
