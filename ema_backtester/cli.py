"""Command line:  python -m ema_backtester <command>

  init-db         create the tables
  load-symbols    read my_stocks.txt into the symbols table
  update          download new candles (first run downloads full history)
  status          show what is in the database
  research        compare time frames and settings, write an HTML report (research_report.html)
  serve           start the web app on http://127.0.0.1:5000
"""
import argparse
import sys

from . import config, data, db


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ema_backtester", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    ls = sub.add_parser("load-symbols")
    ls.add_argument("file", nargs="?", default=config.SYMBOLS_FILE)
    up = sub.add_parser("update")
    up.add_argument("symbols", nargs="*", help="limit to these symbols")
    sub.add_parser("status")
    rs = sub.add_parser("research", help="time frames, settings and trade diagnostics")
    rs.add_argument("--out", default="research_report.html")
    rs.add_argument("--since", default="", help="only use prices from this date (YYYY-MM-DD)")
    sv = sub.add_parser("serve")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=5000)
    a = ap.parse_args(argv)

    if a.cmd == "serve":
        from .app import create_app
        create_app().run(host=a.host, port=a.port, debug=False, threaded=True)
        return 0

    conn = db.connect()
    try:
        db.init_db(conn)
        if a.cmd == "init-db":
            print("Tables ready.")
        elif a.cmd == "load-symbols":
            syms = data.read_symbols_file(a.file)
            n = data.register_symbols(conn, syms, data.load_symbol_map(config.SYMBOL_MAP_FILE))
            print(f"Registered {n} symbols from {a.file}.")
        elif a.cmd == "update":
            def prog(i, n, s):
                print(f"\r[{i}/{n}] {s:<16}", end="", flush=True)
            res = data.update_all(conn, a.symbols or None, progress=prog)
            print()
            bad = [r for r in res if r["status"] == "error"]
            print(f"Updated {len(res) - len(bad)} of {len(res)} symbols.")
            for r in bad:
                print(f"  FAILED {r['symbol']}: {r['error']}")
        elif a.cmd == "research":
            from . import research
            frames = data.load_frames(conn)
            if a.since:
                import pandas as pd
                frames = {k: v[v.index >= pd.Timestamp(a.since)] for k, v in frames.items()}
            frames = {k: v for k, v in frames.items() if len(v) >= 250}
            if len(frames) < 3:
                print("Need price data for at least 3 stocks with a year of history. Run: update")
                return 1
            R = research.run_research(frames)
            research.write_report(R, a.out, a.out.rsplit(".", 1)[0] + ".json")
            print(f"Report written to {a.out}")
        elif a.cmd == "status":
            with db.dict_cursor(conn) as cur:
                cur.execute("SELECT status, count(*) n FROM symbols GROUP BY status ORDER BY status")
                for r in cur.fetchall():
                    print(f"{r['status']:<6} {r['n']}")
                cur.execute("SELECT count(*) n, min(d) a, max(d) b FROM candles")
                r = cur.fetchone()
                print(f"candles: {r['n']} rows, {r['a']} to {r['b']}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
