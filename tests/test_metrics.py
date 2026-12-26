import pytest

from ema_backtester import metrics as M
from .helpers import P


def T(net, exit_date, status="closed", gross=None, bars=3):
    return {"net": net, "gross": gross if gross is not None else net, "slippage": 0.0,
            "charges": {"total": 0.0}, "status": status, "exit_date": exit_date,
            "entry_date": "2026-01-01", "symbol": "A", "bars_held": bars, "holding_days": bars}


def test_drawdown_hand_checked():
    closed = [T(100, "2026-01-02"), T(-300, "2026-01-03"), T(50, "2026-01-04"), T(-100, "2026-01-05")]
    curve = M.equity_curve(closed, 1000)
    assert [p["equity"] for p in curve] == [1000, 1100, 800, 850, 750]
    amt, pct = M.max_drawdown(curve)
    assert amt == 350 and pct == pytest.approx(31.82, abs=0.01)


def test_summary_metrics():
    trades = [T(100, "2026-01-02"), T(-300, "2026-01-03"), T(50, "2026-01-04"), T(-100, "2026-01-05"),
              T(77, "2026-01-06", status="open")]
    s = M.summarize(trades, P(start_capital=1000), symbols_tested=1, bars_in_range=100)
    assert s["trades"] == 4 and s["open_trades"] == 1 and s["wins"] == 2 and s["losses"] == 2
    assert s["win_rate"] == 50.0 and s["net_pnl"] == -250.0
    assert s["profit_factor"] == pytest.approx(150 / 400, abs=1e-3)
    assert s["payoff_ratio"] == pytest.approx(75 / 200, abs=1e-3)
    assert s["expectancy"] == -62.5 and s["open_unrealised"] == 77.0
    assert s["best_trade"] == 100 and s["worst_trade"] == -300
    assert s["exposure_pct"] == pytest.approx(12 / 100 * 100, abs=0.01)


def test_empty_and_all_wins():
    s = M.summarize([], P(), 0, 0)
    assert s["trades"] == 0 and s["win_rate"] == 0 and s["profit_factor"] is None
    s = M.summarize([T(10, "2026-01-02")], P(), 1, 10)
    assert s["profit_factor"] is None and s["payoff_ratio"] is None   # no losses -> undefined, not infinity


def test_by_symbol_ignores_open():
    a = T(10, "2026-01-02"); b = dict(T(-5, "2026-01-03")); b["symbol"] = "B"
    c = T(99, "2026-01-04", status="open")
    rows = M.by_symbol([a, b, c])
    assert {r["symbol"]: r["net_pnl"] for r in rows} == {"A": 10, "B": -5}


# ---------------------------------------------------------------- XIRR
def test_xirr_exact_cases():
    assert M.xirr([("2021-01-01", -100), ("2022-01-01", 110)]) == pytest.approx(0.10, abs=1e-6)       # 365 days, +10%
    assert M.xirr([("2021-01-01", -100), ("2022-01-01", 90)]) == pytest.approx(-0.10, abs=1e-6)
    r = M.xirr([("2021-01-01", -100), ("2022-01-01", -100), ("2023-01-01", 231)])                      # solved by hand: 10%
    assert r == pytest.approx(0.10, abs=1e-6)
    assert M.xirr([("2021-01-01", -100), ("2021-07-02", 110)]) == pytest.approx(1.1 ** (365 / 182) - 1, abs=1e-6)


def test_xirr_undefined_cases():
    assert M.xirr([("2021-01-01", -100)]) is None
    assert M.xirr([("2021-01-01", 100), ("2022-01-01", 100)]) is None            # nothing paid in
    assert M.xirr([("2021-01-01", -100), ("2022-01-01", -50)]) is None


def full_trade(entry, exit_, qty, buy, sell, charges=0.0, status="closed"):
    return {"status": status, "entry_date": entry, "exit_date": exit_, "qty": qty, "entry_price": buy, "exit_price": sell,
            "charges": {"total": charges}, "net": (sell - buy) * qty - charges, "symbol": "A", "gross": 0, "slippage": 0,
            "bars_held": 1, "holding_days": 1}


def test_cashflows_add_up_to_net_and_skip_open():
    ts = [full_trade("2026-01-05", "2026-01-07", 10, 100, 110, 5.0), full_trade("2026-01-06", "2026-01-08", 5, 50, 40, 2.0),
          full_trade("2026-01-06", "2026-01-09", 1, 10, 11, 0.5, status="open")]
    fl = M.cashflows(ts)
    assert len(fl) == 4 and sum(a for _, a in fl) == pytest.approx(sum(t["net"] for t in ts[:2]))
    assert len(M.cashflows(ts, include_open=True)) == 6


def test_capital_series_hand_values():
    a = full_trade("2026-01-05", "2026-01-07", 10, 100, 100)       # Mon..Wed, Rs 1000
    b = full_trade("2026-01-06", "2026-01-08", 5, 100, 100)        # Tue..Thu, Rs 500
    cap, cnt = M.capital_series([a, b])
    assert list(cap) == [1000, 1500, 500, 0] and list(cnt) == [1, 2, 1, 0]


def test_xirr_summary_matches_a_hand_case():
    # one trade: pays 10,000 on 2022-01-03, receives 11,000 on 2023-01-03 (365 days) -> 10%
    t = full_trade("2022-01-03", "2023-01-03", 100, 100, 110)
    s = M.xirr_summary([t])
    assert s["xirr_closed"] == pytest.approx(10.0, abs=0.01) and s["net_closed"] == 1000
    assert s["peak_capital"] == 10000 and s["peak_positions"] == 1
    assert s["simple_annual"] == pytest.approx(10.0, abs=0.3)                 # net / average capital / years
    assert s["by_year"][0]["year"] == 2023 and s["by_year"][0]["net"] == 1000
    assert M.xirr_summary([])["has_data"] is False
    assert M.xirr_summary([full_trade("2026-01-05", "2026-01-07", 1, 1, 1, status="open")])["has_data"] is False


def test_xirr_with_open_position_uses_its_marked_value():
    closed = full_trade("2022-01-03", "2023-01-03", 100, 100, 110)
    still = full_trade("2022-06-01", "2023-06-01", 100, 100, 120, status="open")
    s = M.xirr_summary([closed, still])
    assert s["xirr_with_open"] > s["xirr_closed"]


# ---------------------------------------------------------------- profit and loss totals
def test_profit_and_loss_totals_hand_checked():
    # net results +100, -300, +50, -100 and a break-even 0; gross results differ because costs flip two trades
    nets = [100, -300, 50, -100, 0]
    grosses = [130, -250, 40, -60, 5]
    trades = [dict(T(n, f"2026-01-0{i + 2}", gross=g)) for i, (n, g) in enumerate(zip(nets, grosses))]
    s = M.summarize(trades, P(start_capital=1000), symbols_tested=1, bars_in_range=100)
    assert (s["profit_total"], s["profit_trades"]) == (150, 2) and (s["loss_total"], s["loss_trades"]) == (-400, 2)
    assert (s["gross_profit_total"], s["gross_profit_trades"]) == (175, 3) and (s["gross_loss_total"], s["gross_loss_trades"]) == (-310, 2)
    assert s["net_pnl"] == -250 == s["profit_total"] + s["loss_total"]            # the break-even trade is in neither total
    assert s["gross_pnl"] == -135 == s["gross_profit_total"] + s["gross_loss_total"]


def test_totals_ignore_open_trades_and_empty_runs():
    s = M.summarize([T(10, "2026-01-02"), T(-5, "2026-01-03"), T(999, "2026-01-04", status="open")], P(), 1, 10)
    assert s["profit_total"] == 10 and s["loss_total"] == -5
    e = M.summarize([], P(), 0, 0)
    assert e["profit_total"] == 0 and e["loss_total"] == 0 and e["gross_profit_trades"] == 0
