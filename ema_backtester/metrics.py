"""Performance metrics. Definitions are printed in the UI "Rules" tab."""
from collections import defaultdict


def _pf(wins_sum, losses_sum):
    return None if losses_sum == 0 else wins_sum / abs(losses_sum)


def equity_curve(closed, start_capital):
    """Closed trades only, ordered by exit date. Returns [{date, equity, pnl}]."""
    eq = start_capital
    pts = [{"date": None, "equity": round(eq, 2), "pnl": 0.0}]
    for t in sorted(closed, key=lambda t: (t["exit_date"], t["entry_date"], t["symbol"])):
        eq += t["net"]
        pts.append({"date": t["exit_date"], "equity": round(eq, 2), "pnl": t["net"]})
    return pts


def max_drawdown(points):
    """(rupees, percent of the peak equity). The two maxima are independent."""
    peak = points[0]["equity"] if points else 0
    dd_amt = dd_pct = 0.0
    for pt in points:
        peak = max(peak, pt["equity"])
        d = peak - pt["equity"]
        dd_amt = max(dd_amt, d)
        if peak > 0:
            dd_pct = max(dd_pct, d / peak * 100.0)
    return round(dd_amt, 2), round(dd_pct, 2)


def summarize(trades, p, symbols_tested=0, bars_in_range=0):
    closed = [t for t in trades if t["status"] == "closed"]
    opened = [t for t in trades if t["status"] == "open"]
    nets = [t["net"] for t in closed]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x <= 0]
    gross_win = sum(wins)
    gross_loss = sum(x for x in nets if x < 0)
    n = len(closed)
    avg_win = gross_win / len(wins) if wins else 0.0
    avg_loss = abs(gross_loss) / len([x for x in nets if x < 0]) if gross_loss else 0.0
    curve = equity_curve(closed, p["start_capital"])
    dd_amt, dd_pct = max_drawdown(curve)
    net_pos = [x for x in nets if x > 0]
    net_neg = [x for x in nets if x < 0]
    gross_all = [t["gross"] for t in closed]
    g_pos = [x for x in gross_all if x > 0]
    g_neg = [x for x in gross_all if x < 0]
    held = sum(t["bars_held"] for t in closed)
    denom = symbols_tested * bars_in_range
    return {
        "trades": n, "open_trades": len(opened),
        "wins": len(wins), "losses": len(losses),
        "win_rate": round(len(wins) / n * 100, 2) if n else 0.0,
        "net_pnl": round(sum(nets), 2),
        "gross_pnl": round(sum(t["gross"] for t in closed), 2),
        # totals of winning and losing trades. "Net" classifies each trade by its result after costs,
        # "gross" by its result before costs, so a trade can be a gross winner and a net loser.
        "profit_total": round(sum(net_pos), 2), "loss_total": round(sum(net_neg), 2),
        "profit_trades": len(net_pos), "loss_trades": len(net_neg),
        "gross_profit_total": round(sum(g_pos), 2), "gross_loss_total": round(sum(g_neg), 2),
        "gross_profit_trades": len(g_pos), "gross_loss_trades": len(g_neg),
        "slippage": round(sum(t["slippage"] for t in closed), 2),
        "charges": round(sum(t["charges"]["total"] for t in closed), 2),
        "profit_factor": None if _pf(gross_win, gross_loss) is None else round(_pf(gross_win, gross_loss), 3),
        "payoff_ratio": None if avg_loss == 0 else round(avg_win / avg_loss, 3),
        "expectancy": round(sum(nets) / n, 2) if n else 0.0,
        "avg_win": round(avg_win, 2), "avg_loss": round(avg_loss, 2),
        "max_dd": dd_amt, "max_dd_pct": dd_pct,
        "avg_hold_days": round(sum(t["holding_days"] for t in closed) / n, 1) if n else 0.0,
        "best_trade": round(max(nets), 2) if nets else 0.0,
        "worst_trade": round(min(nets), 2) if nets else 0.0,
        "exposure_pct": round(held / denom * 100, 2) if denom else 0.0,
        "open_unrealised": round(sum(t["net"] for t in opened), 2),
    }


def by_symbol(trades):
    g = defaultdict(list)
    for t in trades:
        if t["status"] == "closed":
            g[t["symbol"]].append(t["net"])
    rows = []
    for s, v in g.items():
        w = [x for x in v if x > 0]
        rows.append({"symbol": s, "trades": len(v), "net_pnl": round(sum(v), 2),
                     "win_rate": round(len(w) / len(v) * 100, 1)})
    return sorted(rows, key=lambda r: -r["net_pnl"])


# ------------------------------------------------------------------ XIRR (money-weighted, annualised)
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402


def xirr(flows):
    """Annualised rate r such that sum(amount / (1 + r) ** (days / 365)) = 0.
    `flows` = [(date, amount)], money paid in is negative. Returns a fraction (0.12 = 12%) or None
    when there is no solution (all flows one sign, or fewer than two)."""
    fl = [(pd.Timestamp(d), float(a)) for d, a in flows if a]
    if len(fl) < 2:
        return None
    t0 = min(d for d, _ in fl)
    ts = np.array([(d - t0).days / 365.0 for d, _ in fl])
    cf = np.array([a for _, a in fl])
    if not ((cf > 0).any() and (cf < 0).any()):
        return None

    def npv(r):
        return float(np.sum(cf / np.power(1.0 + r, ts)))

    lo, hi = -0.9999, 1.0
    f_lo, f_hi = npv(lo), npv(hi)
    while f_lo * f_hi > 0 and hi < 1e6:
        hi *= 4
        f_hi = npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(300):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if f_lo * f_mid <= 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def cashflows(trades, include_open=False):
    """Money paid and received per trade. Buying costs price x qty on the entry day; selling returns
    price x qty minus ALL charges on the exit day (buy-side charges are booked at the exit: a tiny timing
    simplification). The flows of a trade add up to its net P&L."""
    out = []
    for t in trades:
        if t["status"] != "closed" and not include_open:
            continue
        out.append((t["entry_date"], -t["qty"] * t["entry_price"]))
        out.append((t["exit_date"], t["qty"] * t["exit_price"] - t["charges"]["total"]))
    return out


def capital_series(trades):
    """Money tied up in open positions on each business day (exit day excluded) and the number of positions."""
    if not trades:
        return pd.Series(dtype=float), pd.Series(dtype=float)
    lo = min(pd.Timestamp(t["entry_date"]) for t in trades)
    hi = max(pd.Timestamp(t["exit_date"]) for t in trades)
    idx = pd.bdate_range(lo, hi)
    cap, cnt = np.zeros(len(idx)), np.zeros(len(idx))
    for t in trades:
        a = idx.searchsorted(pd.Timestamp(t["entry_date"]))
        b = idx.searchsorted(pd.Timestamp(t["exit_date"]))
        if b <= a:
            b = a + 1                                  # in and out the same day still occupies that day
        cap[a:b] += t["qty"] * t["entry_price"]
        cnt[a:b] += 1
    return pd.Series(cap, index=idx), pd.Series(cnt, index=idx)


def _none(x):
    return None if x is None or (isinstance(x, float) and x != x) else x


def xirr_summary(trades, p=None):
    closed = [t for t in trades if t["status"] == "closed"]
    if not closed:
        return {"has_data": False}
    x_closed = xirr(cashflows(closed))
    x_all = xirr(cashflows(trades, include_open=True))
    cap, cnt = capital_series(trades)
    first = min(pd.Timestamp(t["entry_date"]) for t in closed)
    last = max(pd.Timestamp(t["exit_date"]) for t in closed)
    years = max((last - first).days / 365.25, 1e-9)
    net = sum(t["net"] for t in closed)
    avg_cap = float(cap.mean()) if len(cap) else 0.0
    simple = net / avg_cap / years * 100 if avg_cap > 0 else None
    by_year = []
    for y in sorted({pd.Timestamp(t["exit_date"]).year for t in closed}):
        pnl = sum(t["net"] for t in closed if pd.Timestamp(t["exit_date"]).year == y)
        c = cap[cap.index.year == y]
        by_year.append({"year": y, "net": round(pnl, 2), "trades": sum(1 for t in closed if pd.Timestamp(t["exit_date"]).year == y),
                        "avg_capital": round(float(c.mean()), 2) if len(c) else 0.0,
                        "return_on_avg_capital": round(pnl / float(c.mean()) * 100, 2) if len(c) and c.mean() > 0 else None})
    step = max(1, len(cap) // 150)
    curve = [{"date": d.strftime("%Y-%m-%d"), "capital": round(float(v), 2), "positions": int(cnt.loc[d])}
             for d, v in cap.iloc[::step].items()]
    return {
        "has_data": True,
        "xirr_closed": None if x_closed is None else round(x_closed * 100, 2),
        "xirr_with_open": None if x_all is None else round(x_all * 100, 2),
        "net_closed": round(net, 2), "years": round(years, 2),
        "first_date": first.strftime("%Y-%m-%d"), "last_date": last.strftime("%Y-%m-%d"),
        "avg_capital": round(avg_cap, 2), "peak_capital": round(float(cap.max()), 2),
        "peak_positions": int(cnt.max()), "avg_positions": round(float(cnt.mean()), 1),
        "simple_annual": None if simple is None else round(simple, 2),
        "by_year": by_year, "capital_curve": curve, "flows": len(cashflows(closed)),
    }
