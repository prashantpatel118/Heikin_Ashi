import os

import pytest

TEST_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres@localhost:5433/ema_bt")


@pytest.fixture(scope="session")
def dsn():
    import psycopg2
    try:
        psycopg2.connect(TEST_DSN).close()
    except Exception as e:                       # no Postgres -> skip DB tests, not fail
        pytest.skip(f"Postgres not reachable at TEST_DATABASE_URL ({e})")
    return TEST_DSN


@pytest.fixture()
def conn(dsn):
    from ema_backtester import db
    c = db.connect(dsn)
    with c.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS trades, runs, candles, symbols CASCADE")
    c.commit()
    db.init_db(c)
    yield c
    c.close()
