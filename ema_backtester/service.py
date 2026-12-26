"""Orchestration: load data, run the backtest for every symbol, cache results."""
import datetime as dt
import threading
from collections import OrderedDict

import pandas as pd

from . import config, data, db, engine, metrics
from .timeframe import resample_bars
from .signals import compute_signals, heikin_ashi



# Bump this whenever a run's result gains new fields. Saved results from an older format are then ignored and
# recomputed, so an upgrade never shows blanks from a stale cache.
RESULT_FORMAT = 2


class Service:
    def __init__(self, dsn=None):
        self.dsn = dsn or config.DATABASE_URL
        self._lock = threading.Lock()
        self._runs = OrderedDict()          # (hash, version) -> result, newest last
        self._by_id = {}
        self._frames = None
        self._frames_version = None

    # ---- data ---------------------------------------------------------------
    def _conn(self):
        return db.connect(self.dsn)

    def frames(self, conn=None):
        """(frames, version): cached in memory until the data version changes."""
        own = conn is None
        conn = conn or self._conn()
        try:
            ver = db.data_version(conn)
            with self._lock:
                if self._frames is not None and self._frames_version == ver:
                    return self._frames, ver
            fr = data.load_frames(conn)
            with self._lock:
                self._frames, self._frames_version = fr, ver
            return fr, ver
        finally:
            if own:
                conn.close()

    def meta(self):
        with self._conn() as conn, db.dict_cursor(conn) as cur:
            cur.execute("SELECT symbol, yahoo, status, error, last_date, n_rows, updated_at FROM symbols ORDER BY symbol")
            syms = cur.fetchall()
        for s in syms:
            s["last_date"] = s["last_date"].isoformat() if s["last_date"] else None
            s["updated_at"] = s["updated_at"].isoformat() if s["updated_at"] else None
        last = max((s["last_date"] for s in syms if s["last_date"]), default=None)
        return {"symbols": syms, "last_data_date": last,
                "defaults": config.DEFAULTS,
                "n_ok": sum(1 for s in syms if s["status"] == "ok"),
                "n_error": sum(1 for s in syms if s["status"] == "error")}

    # ---- backtest -----------------------------------------------------------
    def run_backtest(self, raw_params, force=False):
        p = config.validate_params(raw_params)
        phash = config.params_hash(p)
        with self._conn() as conn:
            frames, ver = self.frames(conn)
            ver = f"{ver}|r{RESULT_FORMAT}"
            key = (phash, ver)
            if not force:
                with self._lock:
                    if key in self._runs:
                        self._runs.move_to_end(key)
                        return self._runs[key]
                hit = db.find_run(conn, phash, ver)
                if hit:
                    hit["cached"] = True
                    self._remember(key, hit)
                    return hit
            result = self._compute(p, frames, conn)
            result.update({"params": p, "params_hash": phash, "data_version": ver, "cached": False})
            if force:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM runs WHERE params_hash=%s AND data_version=%s", (phash, ver))
                conn.commit()
            result["run_id"] = db.save_run(conn, result)
        self._remember(key, result)
        return result

    def _remember(self, key, result):
        with self._lock:
            self._runs[key] = result
            self._by_id[result["run_id"]] = result
            while len(self._runs) > 16:
                _, old = self._runs.popitem(last=False)
                self._by_id.pop(old["run_id"], None)

    def get_run(self, run_id):
        with self._lock:
            if run_id in self._by_id:
                return self._by_id[run_id]
        with self._conn() as conn, db.dict_cursor(conn) as cur:
            cur.execute("SELECT params_hash, data_version FROM runs WHERE id=%s", (run_id,))
            row = cur.fetchone()
            if not row:
                return None
            hit = db.find_run(conn, row["params_hash"], row["data_version"])
        if hit:
            self._remember((row["params_hash"], row["data_version"]), hit)
        return hit

    def _compute(self, p, frames, conn):
        with conn.cursor() as cur:
            cur.execute("SELECT symbol, status, error, n_rows FROM symbols ORDER BY symbol")
            registered = cur.fetchall()
        res = engine.run_universe(frames, p)
        short = {s: (n, need) for s, n, need in res["short"]}
        tf_word = "" if p["timeframe"] == "daily" else p["timeframe"] + " "
        missing = []
        for sym, status, err, n_rows in registered:
            if status == "error":
                missing.append({"symbol": sym, "reason": err or "download failed"})
            elif sym not in frames:
                missing.append({"symbol": sym, "reason": "no data downloaded yet"})
            elif sym in short:
                n, need = short[sym]
                missing.append({"symbol": sym, "reason": f"only {n} {tf_word}bars (needs {need})"})
        trades, pending, skipped, dates = res["trades"], res["pending"], res["skipped"], res["dates"]
        tested = res["tested"]
        trades.sort(key=lambda t: (t["entry_date"], t["symbol"]))
        for i, t in enumerate(trades, 1):
            t["id"] = i
        closed = [t for t in trades if t["status"] == "closed"]
        summary = metrics.summarize(trades, p, len(tested), len(dates))
        return {
            "summary": summary, "trades": trades,
            "equity_curve": metrics.equity_curve(closed, p["start_capital"]),
            "xirr": metrics.xirr_summary(trades, p),
            "by_symbol": metrics.by_symbol(trades),
            "pending": sorted(pending, key=lambda x: (x["side"], x["symbol"])),
            "missing": missing, "skipped": skipped, "symbols_tested": len(tested),
            "date_range": [min(dates).strftime("%Y-%m-%d"), max(dates).strftime("%Y-%m-%d")] if dates else None,
            "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        }

    def compare(self, raw_params):
        rows = []
        for candle in ("HA", "regular"):
            for fill in ("next_open", "same_close"):
                r = self.run_backtest({**(raw_params or {}), "candle": candle, "fill_mode": fill})
                s = r["summary"]
                rows.append({"candle": candle, "fill_mode": fill, "run_id": r["run_id"],
                             **{k: s[k] for k in ("trades", "win_rate", "net_pnl", "gross_pnl",
                                                   "profit_factor", "payoff_ratio", "expectancy",
                                                   "max_dd", "max_dd_pct", "avg_hold_days")}})
        return rows

    def compare_stops(self, raw_params):
        """Same strategy with no stop and with a range of percent stops."""
        base = config.validate_params(raw_params)
        levels = [None, 1.5, 2.5, 4.0, 6.0, 8.0]
        if base["stop_type"] == "pct" and base["stop_pct"] not in levels:
            levels.append(base["stop_pct"])
        levels = [levels[0]] + sorted(x for x in levels[1:])
        rows = []
        for lv in levels:
            over = {"stop_type": "none"} if lv is None else {"stop_type": "pct", "stop_pct": lv}
            r = self.run_backtest({**base, **over})
            s = r["summary"]
            stopped = sum(1 for t in r["trades"] if t["status"] == "closed" and t["exit_reason"] == "stop_loss")
            rows.append({"stop_pct": lv, "run_id": r["run_id"], "stopped": stopped,
                         "stopped_pct": round(stopped / s["trades"] * 100, 1) if s["trades"] else 0.0,
                         **{k: s[k] for k in ("trades", "win_rate", "net_pnl", "gross_pnl", "profit_factor",
                                               "payoff_ratio", "expectancy", "max_dd", "max_dd_pct", "avg_hold_days")}})
        return rows

    def compare_sells(self, raw_params):
        """The original sell (the Nth red candle) against the profit-aware sell and a few variations of it."""
        base = config.validate_params(raw_params)
        rc = base["red_count"]
        rows_def = [
            (f"Original: sell after {rc} red candles", {"profit_exit": False}),
            (f"Profit-aware: {rc} reds if losing; if winning wait for 5 reds or 5% below the EMA",
             {"profit_exit": True, "profit_reds": 5, "profit_below_ema_pct": 5.0}),
            (f"... wait for 4 reds or 5% below the EMA", {"profit_exit": True, "profit_reds": 4, "profit_below_ema_pct": 5.0}),
            (f"... wait for 6 reds or 5% below the EMA", {"profit_exit": True, "profit_reds": 6, "profit_below_ema_pct": 5.0}),
            (f"... wait for 5 reds or 3% below the EMA", {"profit_exit": True, "profit_reds": 5, "profit_below_ema_pct": 3.0}),
            (f"... wait for 5 reds or 8% below the EMA", {"profit_exit": True, "profit_reds": 5, "profit_below_ema_pct": 8.0}),
            (f"... wait for 5 reds only (no EMA condition)", {"profit_exit": True, "profit_reds": 5, "profit_below_ema_pct": 0.0}),
        ]
        rows = []
        for label, over in rows_def:
            r = self.run_backtest({**base, **over})
            s, x = r["summary"], r["xirr"]
            rows.append({"label": label, "profit_exit": over["profit_exit"], "profit_reds": over.get("profit_reds"),
                         "below_pct": over.get("profit_below_ema_pct"), "run_id": r["run_id"],
                         "xirr": x.get("xirr_closed") if x.get("has_data") else None,
                         **{k: s[k] for k in ("trades", "win_rate", "net_pnl", "profit_total", "loss_total", "profit_factor",
                                               "expectancy", "max_dd", "max_dd_pct", "avg_hold_days")}})
        return rows

    # ---- chart --------------------------------------------------------------
    def chart(self, run_id, trade_id, before=40, after=20):
        run = self.get_run(run_id)
        if not run:
            raise KeyError("run not found")
        trade = next((t for t in run["trades"] if t["id"] == trade_id), None)
        if not trade:
            raise KeyError("trade not found")
        frames, _ = self.frames()
        df = frames.get(trade["symbol"])
        if df is None:
            raise KeyError("no price data for " + trade["symbol"])
        p = run["params"]
        df = resample_bars(df, p.get("timeframe", "daily"))
        sig = compute_signals(df, p)
        ha = heikin_ashi(df)
        ix = df.index
        i0 = ix.get_loc(pd.Timestamp(trade["entry_signal_date"]))
        i1 = ix.get_loc(pd.Timestamp(trade.get("exit_bar") or trade["exit_date"]))
        lo, hi = max(0, i0 - before), min(len(df), i1 + after + 1)

        def bars(frame):
            f = frame.iloc[lo:hi]
            return [{"time": d.strftime("%Y-%m-%d"), "open": round(r.Open, 2), "high": round(r.High, 2),
                     "low": round(r.Low, 2), "close": round(r.Close, 2)} for d, r in f.iterrows()]

        e = sig["ema"].iloc[lo:hi]
        return {"trade": trade, "regular": bars(df), "ha": bars(ha),
                "ema": [{"time": d.strftime("%Y-%m-%d"), "value": round(v, 2)} for d, v in e.items()],
                "ema_len": p["ema_len"], "candle": p["candle"], "timeframe": p.get("timeframe", "daily")}
