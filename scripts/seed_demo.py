"""Fill the database with SYNTHETIC random-walk prices so you can try the app offline.
NOT real market data. Usage:  python scripts/seed_demo.py [n_symbols]
"""
import datetime as dt
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, ".")
from ema_backtester import data, db  # noqa: E402


def fake_frame(seed, n=900):
    r = np.random.default_rng(seed)
    ret = r.normal(0.0004, 0.018, n)
    c = 100 * np.exp(np.cumsum(ret))
    o = np.r_[c[0], c[:-1]] * (1 + r.normal(0, 0.004, n))
    h = np.maximum(o, c) * (1 + np.abs(r.normal(0, 0.006, n)))
    l = np.minimum(o, c) * (1 - np.abs(r.normal(0, 0.006, n)))
    idx = pd.bdate_range(end=dt.date.today() - dt.timedelta(days=1), periods=n)
    df = pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "adj_close": c,
                       "volume": r.integers(2e5, 3e6, n).astype(float)}, index=idx)
    return df


def main(n_symbols=30):
    conn = db.connect()
    db.init_db(conn)
    syms = [f"DEMO{i:02d}" for i in range(1, n_symbols + 1)]
    data.register_symbols(conn, syms)
    table = {f"{s}.NS": fake_frame(i) for i, s in enumerate(syms)}
    res = data.update_all(conn, fetcher=lambda y, start=None: table[y] if start is None else table[y][table[y].index >= start],
                          now=dt.datetime(2000, 1, 1, tzinfo=data.IST))
    print(f"Loaded {sum(r['status'] == 'ok' for r in res)} synthetic symbols.")
    conn.close()


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 30)
