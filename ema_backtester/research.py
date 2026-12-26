"""Research: which time frame and settings work, and where could the strategy improve?

Everything here is computed from backtest trades. Three guards against fooling yourself:
  * every setting is shown on the whole period AND on an in-sample (first 60% of dates) /
    out-of-sample (last 40%) split, so a result that only exists in one half is visible;
  * every average comes with a 95% confidence interval and a trade count;
  * "improvement" candidates are reported as hypotheses to test out-of-sample, not as facts.
"""
import html
import json
import math

import numpy as np
import pandas as pd

from . import engine, metrics
from .config import DEFAULTS
from .signals import compute_signals, ema
from .timeframe import DEFAULT_WARMUP, TIMEFRAMES, resample_bars

TRAIN_FRAC = 0.6
MIN_TRADES = 30
STOPS = {"daily": [None, 2.5, 4.0, 6.0], "weekly": [None, 5.0, 8.0, 12.0], "monthly": [None, 10.0, 15.0, 20.0]}


# ---------------------------------------------------------------- evaluation
def _trade_returns(trades):
    return np.array([t["net"] / (t["qty"] * t["entry_price"]) * 100.0
                     for t in trades if t["status"] == "closed"], dtype=float)


def stats_from_trades(trades, p, n_tested=0, n_bars=0):
    s = metrics.summarize(trades, p, n_tested, n_bars)
    r = _trade_returns(trades)
    s["exp_pct"] = float(r.mean()) if len(r) else 0.0
    s["ci_pct"] = float(1.96 * r.std(ddof=1) / math.sqrt(len(r))) if len(r) > 1 else float("nan")
    s["median_pct"] = float(np.median(r)) if len(r) else 0.0
    return s


def evaluate(frames, p, resampled=False):
    res = engine.run_universe(frames, p, resampled=resampled)
    s = stats_from_trades(res["trades"], p, len(res["tested"]), len(res["dates"]))
    s["tested"] = len(res["tested"])
    return s, res["trades"]


def split_date(frames, frac=TRAIN_FRAC):
    idx = pd.DatetimeIndex(sorted(set().union(*[set(f.index) for f in frames.values()])))
    return idx[int(len(idx) * frac)].strftime("%Y-%m-%d")


def prepare(frames):
    return {tf: ({s: resample_bars(d, tf) for s, d in frames.items()} if tf != "daily" else frames)
            for tf in TIMEFRAMES}


def three_way(tf_frames, p, split):
    full, trades = evaluate(tf_frames, p, resampled=True)
    train, _ = evaluate(tf_frames, {**p, "end_date": split}, resampled=True)
    test, _ = evaluate(tf_frames, {**p, "start_date": split}, resampled=True)
    return {"full": full, "train": train, "test": test}, trades


def verdict(row, min_trades=MIN_TRADES):
    tr, te = row["train"], row["test"]
    if tr["trades"] < min_trades or te["trades"] < min_trades:
        return "too few trades"
    if tr["exp_pct"] > 0 and te["exp_pct"] > 0:
        return "positive in both halves" if te["exp_pct"] - te["ci_pct"] <= 0 else "positive, test half clearly above zero"
    if tr["exp_pct"] <= 0 and te["exp_pct"] <= 0:
        return "negative in both halves"
    return "flips sign between halves"


# ---------------------------------------------------------------- grids
def grid_timeframes(frames, base, split):
    prepared = prepare(frames)
    rows = []
    for tf in TIMEFRAMES:
        for candle in ("HA", "regular"):
            for stop in STOPS[tf]:
                p = {**base, "timeframe": tf, "candle": candle, "warmup": DEFAULT_WARMUP[tf],
                     "stop_type": "none" if stop is None else "pct", "stop_pct": stop if stop else base["stop_pct"]}
                res, _ = three_way(prepared[tf], p, split)
                rows.append({"timeframe": tf, "candle": candle, "stop": stop, **res})
                rows[-1]["verdict"] = verdict(rows[-1])
    return rows


VARIANTS = [
    ("Baseline (as set)", {}),
    ("Original sell: always at the 3rd red candle", {"profit_exit": False}),
    ("Wait in profit for 4 reds or 5% below the EMA", {"profit_exit": True, "profit_reds": 4}),
    ("Wait in profit for 6 reds or 5% below the EMA", {"profit_exit": True, "profit_reds": 6}),
    ("Wait in profit for 5 reds only (no EMA condition)", {"profit_exit": True, "profit_below_ema_pct": 0.0}),
    ("No green-candle requirement", {"require_green": False}),
    ("Sell after 2 red candles", {"red_count": 2}),
    ("Sell after 4 red candles", {"red_count": 4}),
    ("Sell after 5 red candles", {"red_count": 5}),
    ("EMA 10 instead of 20", {"ema_len": 10}),
    ("EMA 30 instead of 20", {"ema_len": 30}),
    ("EMA 50 instead of 20", {"ema_len": 50}),
    ("Only if volume above 1.5x average", {"use_volume": True}),
    ("Only if RSI above 50", {"use_rsi": True}),
    ("Only if close above 50 EMA", {"use_trend": True}),
    ("Fill at same day's close (optimistic)", {"fill_mode": "same_close"}),
]


def grid_variants(frames, base, split):
    tf_frames = prepare(frames)[base["timeframe"]]
    rows = []
    for label, over in VARIANTS:
        res, _ = three_way(tf_frames, {**base, **over}, split)
        rows.append({"label": label, **res})
        rows[-1]["verdict"] = verdict(rows[-1])
    return rows


# ---------------------------------------------------------------- diagnostics
def breadth_series(tf_frames, ema_len=50):
    """Share of the universe (0..1) whose close is above its own EMA, per bar date."""
    cols = {}
    for s, df in tf_frames.items():
        e = ema(df["Close"], ema_len)
        cols[s] = (df["Close"] > e).astype(float).where(df["Close"].notna())
    return pd.concat(cols, axis=1).mean(axis=1).sort_index()


def trade_features(tf_frames, p, trades):
    """Add the state of the market at the signal bar to each trade (a copy)."""
    breadth = breadth_series(tf_frames)
    cache, out = {}, []
    for t in trades:
        s = t["symbol"]
        if s not in cache:
            df = tf_frames[s]
            cache[s] = (df, compute_signals(df, p), ema(df["Close"], 50))
        df, sig, e50 = cache[s]
        i = df.index.get_loc(pd.Timestamp(t["entry_signal_date"]))
        c = float(df["Close"].iloc[i])
        f = {
            "pct_above_ema": (c / sig["ema"].iloc[i] - 1) * 100,
            "volume_ratio": sig["vratio"].iloc[i],
            "rsi": sig["rsi"].iloc[i],
            "pct_above_50ema": (c / e50.iloc[i] - 1) * 100,
            "ema_slope_5": (sig["ema"].iloc[i] / sig["ema"].iloc[max(0, i - 5)] - 1) * 100,
            "atr_pct": sig["atr"].iloc[i] / c * 100,
            "candle_body_pct": (c - float(df["Open"].iloc[i])) / float(df["Open"].iloc[i]) * 100,
            "market_breadth": float(breadth.asof(pd.Timestamp(t["entry_signal_date"]))) * 100,
        }
        out.append({**t, **{k: (None if v != v else float(v)) for k, v in f.items()}})
    return out


def excursions(tf_frames, trades):
    """Max adverse / favourable move (percent of entry) while each CLOSED trade was open."""
    rows = []
    for t in trades:
        if t["status"] != "closed":
            continue
        df = tf_frames[t["symbol"]]
        a = df.index.get_loc(pd.Timestamp(t["entry_bar"]))
        b = df.index.get_loc(pd.Timestamp(t["exit_bar"]))
        lo, hi = float(df["Low"].iloc[a:b + 1].min()), float(df["High"].iloc[a:b + 1].max())
        e = t["entry_raw"]
        rows.append({"mae": (e - lo) / e * 100, "mfe": (hi - e) / e * 100, "net": t["net"],
                     "win": t["net"] > 0, "stopped": t["exit_reason"] == "stop_loss"})
    return rows


def bucket_table(trades, key, q=4, labels=None):
    """Split trades by quantiles of `key`; report count, win rate, average net %."""
    vals = [(t[key], t["net"] / (t["qty"] * t["entry_price"]) * 100) for t in trades
            if t["status"] == "closed" and t.get(key) is not None]
    if len(vals) < q * 8:
        return []
    df = pd.DataFrame(vals, columns=["x", "r"])
    df["b"] = pd.qcut(df["x"], q, duplicates="drop")
    rows = []
    for b, g in df.groupby("b", observed=True):
        n = len(g)
        rows.append({"range": f"{b.left:.1f} to {b.right:.1f}", "n": n, "win_rate": float((g["r"] > 0).mean() * 100),
                     "avg": float(g["r"].mean()),
                     "ci": float(1.96 * g["r"].std(ddof=1) / math.sqrt(n)) if n > 1 else float("nan")})
    return rows


def split_bucket_check(trades, key, split, q=4):
    """For each bucket edge from the FIRST half, show the same buckets in the SECOND half."""
    early = [t for t in trades if t["entry_date"] < split and t.get(key) is not None and t["status"] == "closed"]
    late = [t for t in trades if t["entry_date"] >= split and t.get(key) is not None and t["status"] == "closed"]
    if len(early) < q * 8 or len(late) < q * 8:
        return []
    ex = pd.Series([t[key] for t in early])
    edges = list(np.unique(np.quantile(ex, np.linspace(0, 1, q + 1))))
    if len(edges) < 3:
        return []
    edges[0], edges[-1] = -np.inf, np.inf
    rows = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        def rets(ts):
            return [t["net"] / (t["qty"] * t["entry_price"]) * 100 for t in ts if lo <= t[key] <= hi if True]
        a, b = rets(early), rets(late)
        rows.append({"lo": lo, "hi": hi, "n_early": len(a), "avg_early": float(np.mean(a)) if a else float("nan"),
                     "n_late": len(b), "avg_late": float(np.mean(b)) if b else float("nan")})
    return rows


def breakdowns(trades):
    closed = [t for t in trades if t["status"] == "closed"]
    ret = lambda t: t["net"] / (t["qty"] * t["entry_price"]) * 100
    by_reason = []
    for reason in sorted({t["exit_reason"] for t in closed}):
        g = [t for t in closed if t["exit_reason"] == reason]
        r = np.array([ret(t) for t in g])
        by_reason.append({"reason": reason, "n": len(g), "share": len(g) / len(closed) * 100,
                          "win_rate": float((r > 0).mean() * 100), "avg": float(r.mean()),
                          "avg_hold": float(np.mean([t["bars_held"] for t in g]))})
    by_year = []
    for y in sorted({t["exit_date"][:4] for t in closed}):
        g = [t for t in closed if t["exit_date"][:4] == y]
        r = np.array([ret(t) for t in g])
        by_year.append({"year": y, "n": len(g), "win_rate": float((r > 0).mean() * 100), "avg": float(r.mean()),
                        "net": float(sum(t["net"] for t in g))})
    nets = sorted((t["net"] for t in closed), reverse=True)
    pos_total = sum(x for x in nets if x > 0)
    top = max(1, int(len(nets) * 0.05))
    total = sum(nets)
    conc = {"top5pct_n": top, "top5pct_profit_share": (sum(nets[:top]) / pos_total * 100) if pos_total else float("nan"),
            "net_total": total, "net_without_top5pct": total - sum(nets[:top])}
    gross, slip, chg = (sum(t["gross"] for t in closed), sum(t["slippage"] for t in closed),
                        sum(t["charges"]["total"] for t in closed))
    cost = {"gross": gross, "slippage": slip, "charges": chg, "net": gross - slip - chg,
            "avg_cost_pct": float(np.mean([(t["slippage"] + t["charges"]["total"]) / (t["qty"] * t["entry_price"]) * 100
                                           for t in closed])) if closed else float("nan")}
    return {"by_reason": by_reason, "by_year": by_year, "concentration": conc, "cost": cost}


def mae_summary(exc):
    wins = [e for e in exc if e["win"]]
    losses = [e for e in exc if not e["win"]]
    q = lambda xs, k: float(np.percentile(xs, k)) if xs else float("nan")
    out = {"n": len(exc), "winners": len(wins), "losers": len(losses),
           "mae_winners": {k: q([e["mae"] for e in wins], k) for k in (50, 75, 90)},
           "mae_losers": {k: q([e["mae"] for e in losses], k) for k in (50, 75, 90)},
           "mfe_winners": {k: q([e["mfe"] for e in wins], k) for k in (25, 50, 75)},
           "mfe_losers": {k: q([e["mfe"] for e in losses], k) for k in (25, 50, 75)}}
    # share of eventual winners that dipped further than a given stop (they would have been stopped out)
    out["winners_hit_by_stop"] = {s: (sum(1 for e in wins if e["mae"] >= s) / len(wins) * 100 if wins else float("nan"))
                                  for s in (1.5, 2.5, 4, 6, 8)}
    return out


def drift_benchmark(tf_frames, hold_bars):
    """No signals at all: buy at the next bar's open on EVERY bar, sell at the open `hold_bars` later.
    Tells you what simply owning these stocks for the same length of time earned in this period."""
    hold_bars = max(1, int(round(hold_bars)))
    chunks = []
    for df in tf_frames.values():
        o = df["Open"].to_numpy(float)
        n = len(o)
        if n < hold_bars + 3:
            continue
        chunks.append(o[1 + hold_bars:] / o[1:n - hold_bars] - 1.0)
    if not chunks:
        return {"hold_bars": hold_bars, "n": 0, "mean": float("nan"), "median": float("nan"), "share_positive": float("nan")}
    r = np.concatenate(chunks) * 100.0
    return {"hold_bars": hold_bars, "n": int(len(r)), "mean": float(r.mean()), "median": float(np.median(r)),
            "share_positive": float((r > 0).mean() * 100)}


FEATURES = [("pct_above_ema", "Close above the 20 EMA at entry (%)"), ("volume_ratio", "Volume vs 20-bar average (x)"),
            ("rsi", "RSI(14)"), ("pct_above_50ema", "Close above the 50 EMA (%)"),
            ("ema_slope_5", "20 EMA slope over 5 bars (%)"), ("atr_pct", "ATR as % of price (volatility)"),
            ("candle_body_pct", "Size of the green candle (%)"), ("market_breadth", "Stocks above their 50 EMA (% of universe)")]


def diagnostics(frames, base, split):
    tf_frames = prepare(frames)[base["timeframe"]]
    _, trades = evaluate(tf_frames, base, resampled=True)
    nostop = {**base, "stop_type": "none"}
    _, trades_ns = evaluate(tf_frames, nostop, resampled=True)
    feats = trade_features(tf_frames, base, trades)
    exc = excursions(tf_frames, trades_ns)
    closed_ns = [t for t in trades_ns if t["status"] == "closed"]
    avg_hold = float(np.mean([t["bars_held"] for t in closed_ns])) if closed_ns else 1.0
    drift = drift_benchmark(tf_frames, avg_hold)
    return {
        "n_trades": len([t for t in trades if t["status"] == "closed"]),
        "drift": drift,
        "breakdown": breakdowns(trades), "breakdown_nostop": breakdowns(trades_ns),
        "mae": mae_summary(exc),
        "buckets": {k: {"label": lab, "all": bucket_table(feats, k), "halves": split_bucket_check(feats, k, split)}
                    for k, lab in FEATURES},
    }


# ---------------------------------------------------------------- run + report
def run_research(frames, base=None, frac=TRAIN_FRAC, progress=print):
    base = {**DEFAULTS, **(base or {})}
    split = split_date(frames, frac)
    progress(f"split date {split}; {len(frames)} stocks")
    progress("comparing time frames and stop-losses ...")
    tfrows = grid_timeframes(frames, base, split)
    progress("testing one change at a time on your settings ...")
    var = grid_variants(frames, base, split)
    progress("looking inside the trades ...")
    diag = diagnostics(frames, base, split)
    first = min(f.index.min() for f in frames.values()).strftime("%Y-%m-%d")
    last = max(f.index.max() for f in frames.values()).strftime("%Y-%m-%d")
    return {"base": base, "split": split, "n_stocks": len(frames), "first": first, "last": last,
            "timeframes": tfrows, "variants": var, "diagnostics": diag}


def _f(x, d=2):
    return "–" if x is None or (isinstance(x, float) and x != x) else f"{x:,.{d}f}"


def _row_cells(r):
    cells = []
    for k in ("full", "train", "test"):
        s = r[k]
        cells += [f"{s['trades']}", f"{_f(s['exp_pct'])} ± {_f(s['ci_pct'])}", f"{_f(s['win_rate'], 0)}%",
                  _f(s["profit_factor"]) if s["profit_factor"] is not None else "–"]
    return cells


def render_html(R, title="Time frame and settings research"):
    e = html.escape
    base = R["base"]
    parts = [f"""<!doctype html><html><head><meta charset="utf-8"><title>{e(title)}</title><style>
body{{font:14px/1.5 system-ui,Segoe UI,sans-serif;max-width:1280px;margin:24px auto;padding:0 16px;color:#18202b}}
h1{{font-size:22px}} h2{{margin-top:34px;font-size:17px;border-bottom:1px solid #d5dce5;padding-bottom:4px}}
table{{border-collapse:collapse;margin:8px 0 14px;font-size:13px}} th,td{{border:1px solid #d5dce5;padding:4px 8px;text-align:right;white-space:nowrap}}
th{{background:#f1f4f8}} td:first-child,th:first-child{{text-align:left}} .note{{background:#fff7e6;border:1px solid #f0c36d;padding:10px 14px;border-radius:6px}}
.good{{color:#1f7a5c;font-weight:600}} .bad{{color:#b3382c;font-weight:600}} .muted{{color:#5e6b7c}}
</style></head><body><h1>{e(title)}</h1>
<p class="muted">{R['n_stocks']} stocks, {e(R['first'])} to {e(R['last'])}. In-sample = before {e(R['split'])}, out-of-sample = from {e(R['split'])}.
Returns are % of the money put into each trade, after slippage and charges. "± " is a 95% confidence interval of the average.</p>
<div class="note"><b>Read this first.</b> A result is only believable if it holds in <i>both</i> halves, has at least {MIN_TRADES} trades in each,
and its interval is not wide around zero. The stock list is chosen today, so stocks that did well are over-represented
(survivorship and hindsight bias): real results will be lower than these. Many settings are tried here, so the best-looking
one is partly luck. Treat every "improvement" as an idea to confirm on new data.</div>"""]

    def table(head, rows, cls=None):
        h = "".join(f"<th>{e(x)}</th>" for x in head)
        b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
        return f"<table><tr>{h}</tr>{b}</table>"

    head = ["Setting"] + [f"{p} {m}" for p in ("All", "In-sample", "Out-of-sample") for m in ("trades", "avg % ± CI", "win", "PF")] + ["Verdict"]
    parts.append("<h2>1. Time frame, candle type and stop-loss</h2>")
    rows = []
    for r in R["timeframes"]:
        v = r["verdict"]
        cls = "good" if v.startswith("positive") else ("bad" if v.startswith("negative") else "")
        rows.append([f"{r['timeframe']}, {r['candle']}, stop {'none' if r['stop'] is None else str(r['stop']) + '%'}"] + _row_cells(r) + [f"<span class='{cls}'>{e(v)}</span>"])
    parts.append(table(head, rows))
    parts.append("<h2>2. One change at a time (on your current settings)</h2>")
    rows = []
    for r in R["variants"]:
        v = r["verdict"]
        cls = "good" if v.startswith("positive") else ("bad" if v.startswith("negative") else "")
        rows.append([e(r["label"])] + _row_cells(r) + [f"<span class='{cls}'>{e(v)}</span>"])
    parts.append(table(head, rows))

    d = R["diagnostics"]
    parts.append(f"<h2>3. Inside the trades ({d['n_trades']} closed trades on your settings)</h2>")
    for name, key in (("With your stop-loss", "breakdown"), ("Same strategy with no stop-loss", "breakdown_nostop")):
        b = d[key]
        parts.append(f"<h3>{name}</h3>")
        parts.append(table(["Exit reason", "Trades", "Share", "Win rate", "Avg %", "Avg bars held"],
                           [[x["reason"], x["n"], _f(x["share"], 0) + "%", _f(x["win_rate"], 0) + "%", _f(x["avg"]), _f(x["avg_hold"], 1)] for x in b["by_reason"]]))
        c, k = b["cost"], b["concentration"]
        parts.append(f"<p class='muted'>Gross ₹{_f(c['gross'], 0)}, slippage ₹{_f(c['slippage'], 0)}, charges ₹{_f(c['charges'], 0)}, net ₹{_f(c['net'], 0)}; "
                     f"friction takes about {_f(c['avg_cost_pct'])}% of every trade. The best {k['top5pct_n']} trades (top 5%) made {_f(k['top5pct_profit_share'], 0)}% of all profit; "
                     f"without them net is ₹{_f(k['net_without_top5pct'], 0)} instead of ₹{_f(k['net_total'], 0)}.</p>")
    dr, ns = d["drift"], d["breakdown_nostop"]
    ns_avg = np.mean([x["avg"] * x["n"] for x in ns["by_reason"]]) * len(ns["by_reason"]) / max(1, sum(x["n"] for x in ns["by_reason"]))
    parts.append(f"<h3>Compared with simply holding</h3><p>Buying <b>any</b> of these stocks on <b>any</b> day and selling {dr['hold_bars']} bars later (the average hold of the no-stop strategy) "
                 f"made {_f(dr['mean'])}% on average before costs ({_f(dr['median'])}% median, {_f(dr['share_positive'], 0)}% of the time positive), "
                 f"or about {_f(dr['mean'] - ns['cost']['avg_cost_pct'])}% after the strategy's usual costs ({_f(ns['cost']['avg_cost_pct'])}% per trade). "
                 f"The strategy's no-stop average was {_f(ns_avg)}%. If those two numbers are close, the entry signal adds little beyond owning a list that went up.</p>")
    m = d["mae"]
    parts.append("<h3>How far trades fall before they recover (no-stop version)</h3>")
    parts.append(table(["", "Median", "75th percentile", "90th percentile"],
                       [["Worst dip of eventual winners (%)"] + [_f(m["mae_winners"][k]) for k in (50, 75, 90)],
                        ["Worst dip of eventual losers (%)"] + [_f(m["mae_losers"][k]) for k in (50, 75, 90)]]))
    parts.append(table(["Stop distance", "Share of eventual winners that touched it first"],
                       [[f"{s}%", _f(v, 0) + "%"] for s, v in m["winners_hit_by_stop"].items()]))
    parts.append("<h3 class='x'>Does the market state at entry matter? (your settings)</h3><p class='muted'>Quarters of trades, lowest to highest value. 'First half' and 'Second half' use the buckets set by the first half, so you can see whether a pattern repeats.</p>")
    for k, info in d["buckets"].items():
        if not info["all"]:
            continue
        parts.append(f"<h3>{e(info['label'])}</h3>")
        parts.append(table(["Range", "Trades", "Win rate", "Avg % ± CI"],
                           [[x["range"], x["n"], _f(x["win_rate"], 0) + "%", f"{_f(x['avg'])} ± {_f(x['ci'])}"] for x in info["all"]]))
        if info["halves"]:
            parts.append(table(["First-half bucket", "Trades (1st)", "Avg % (1st)", "Trades (2nd)", "Avg % (2nd)"],
                               [[f"{_f(x['lo']) if x['lo'] > -1e18 else 'below'} to {_f(x['hi']) if x['hi'] < 1e18 else 'above'}", x["n_early"], _f(x["avg_early"]), x["n_late"], _f(x["avg_late"])] for x in info["halves"]]))
    parts.append("<h3>By year of exit</h3>")
    parts.append(table(["Year", "Trades", "Win rate", "Avg %", "Net ₹"], [[x["year"], x["n"], _f(x["win_rate"], 0) + "%", _f(x["avg"]), _f(x["net"], 0)] for x in d["breakdown"]["by_year"]]))
    parts.append("</body></html>")
    return "\n".join(parts)


def write_report(R, out_html, out_json=None):
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(render_html(R))
    if out_json:
        with open(out_json, "w") as f:
            json.dump(R, f, default=lambda o: (None if o != o else float(o)) if isinstance(o, float) else str(o), indent=1)
