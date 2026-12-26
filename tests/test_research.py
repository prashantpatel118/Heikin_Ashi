import math

import numpy as np
import pandas as pd
import pytest

from ema_backtester import research as R
from .helpers import P, random_df


def frames(n=8, bars=1100):
    return {f"S{i}": random_df(bars, i) for i in range(n)}


def trade(net_pct, **kw):
    t = {"status": "closed", "net": net_pct * 10.0, "qty": 10, "entry_price": 100.0, "entry_date": "2022-01-01",
         "exit_reason": "red_streak", "bars_held": 3, "holding_days": 3, "symbol": "A", "exit_date": "2022-02-01", "gross": net_pct * 10, "slippage": 0.0,
         "charges": {"total": 0.0}}
    t.update(kw)
    return t


def test_split_date_is_inside_range_and_ordered():
    fr = frames(3, 400)
    s = R.split_date(fr, 0.6)
    idx = sorted(set().union(*[set(f.index) for f in fr.values()]))
    assert idx[0] < pd.Timestamp(s) < idx[-1]
    assert R.split_date(fr, 0.3) < s


def test_expectancy_and_ci_hand_values():
    ts = [trade(1.0), trade(3.0), trade(-1.0), trade(5.0)]
    s = R.stats_from_trades(ts, P(), 1, 10)
    assert s["exp_pct"] == pytest.approx(2.0)
    sd = np.std([1, 3, -1, 5], ddof=1)
    assert s["ci_pct"] == pytest.approx(1.96 * sd / 2)
    assert s["median_pct"] == pytest.approx(2.0)


def test_verdicts():
    def row(tr_n, tr_e, te_n, te_e, te_ci=0.1):
        return {"train": {"trades": tr_n, "exp_pct": tr_e, "ci_pct": 0.1}, "test": {"trades": te_n, "exp_pct": te_e, "ci_pct": te_ci}}
    assert R.verdict(row(10, 1, 50, 1)) == "too few trades"
    assert R.verdict(row(50, 1, 50, 1)).startswith("positive")
    assert R.verdict(row(50, 1, 50, 0.05, te_ci=0.5)) == "positive in both halves"            # test half not clearly above zero
    assert R.verdict(row(50, -1, 50, -1)) == "negative in both halves"
    assert R.verdict(row(50, 1, 50, -1)) == "flips sign between halves"


def test_excursions_hand_values():
    idx = pd.bdate_range("2026-01-05", periods=6)
    df = pd.DataFrame({"Open": [100] * 6, "High": [101, 105, 108, 103, 102, 101], "Low": [99, 97, 98, 100, 99, 99],
                       "Close": [100] * 6, "Volume": 1.0}, index=idx, dtype=float)
    t = {"symbol": "A", "status": "closed", "entry_bar": idx[1].strftime("%Y-%m-%d"), "exit_bar": idx[3].strftime("%Y-%m-%d"),
         "entry_raw": 100.0, "net": 5.0, "exit_reason": "red_streak"}
    e = R.excursions({"A": df}, [t])[0]
    assert e["mae"] == pytest.approx(3.0) and e["mfe"] == pytest.approx(8.0) and e["win"] is True


def test_bucket_table_separates_a_planted_effect():
    rng = np.random.default_rng(0)
    ts = []
    for i in range(400):
        x = float(rng.uniform(0, 100))
        ts.append(trade(2.0 if x > 50 else -2.0, volume_ratio=x))      # high volume wins, low volume loses
    rows = R.bucket_table(ts, "volume_ratio")
    assert len(rows) == 4 and rows[0]["avg"] == pytest.approx(-2.0) and rows[-1]["avg"] == pytest.approx(2.0)
    assert sum(r["n"] for r in rows) == 400
    assert R.bucket_table(ts[:10], "volume_ratio") == []                   # too few trades -> no table


def test_split_bucket_check_uses_first_half_edges():
    rng = np.random.default_rng(1)
    ts = []
    for i in range(400):
        x = float(rng.uniform(0, 100))
        ts.append(trade(1.0 if x > 50 else -1.0, volume_ratio=x, entry_date="2021-06-01" if i < 200 else "2023-06-01"))
    rows = R.split_bucket_check(ts, "volume_ratio", "2022-06-01")
    assert rows and rows[0]["avg_early"] < 0 < rows[-1]["avg_early"] and rows[0]["avg_late"] < 0 < rows[-1]["avg_late"]


def test_breakdowns_concentration_and_costs():
    ts = [trade(10.0)] + [trade(-1.0) for _ in range(19)]
    b = R.breakdowns(ts)
    assert b["concentration"]["top5pct_n"] == 1 and b["concentration"]["top5pct_profit_share"] == pytest.approx(100.0)
    assert b["concentration"]["net_without_top5pct"] == pytest.approx(-190.0)
    assert b["by_reason"][0]["n"] == 20 and b["by_year"][0]["n"] == 20


def test_mae_summary_stop_survival():
    exc = [{"mae": m, "mfe": 5, "net": 1, "win": True, "stopped": False} for m in (1, 2, 3, 5, 9)]
    exc += [{"mae": 4, "mfe": 1, "net": -1, "win": False, "stopped": False}]
    s = R.mae_summary(exc)
    assert s["winners_hit_by_stop"][2.5] == pytest.approx(60.0)       # 3, 5, 9 of 5 winners dipped >= 2.5%
    assert s["winners_hit_by_stop"][8] == pytest.approx(20.0)


def test_breadth_series_in_unit_range():
    fr = frames(5, 300)
    b = R.breadth_series(fr)
    assert b.between(0, 1).all() and len(b) > 200


def test_full_research_runs_and_renders(tmp_path):
    fr = frames(12, 1400)
    base = P(stop_type="pct", stop_pct=2.5, require_green=True)
    out = R.run_research(fr, base=base, progress=lambda *_: None)
    assert len(out["timeframes"]) == 24 and len(out["variants"]) == len(R.VARIANTS)
    assert out["variants"][0]["label"].startswith("Baseline")
    for row in out["timeframes"]:
        assert set(row) >= {"timeframe", "candle", "stop", "full", "train", "test", "verdict"}
    d = out["diagnostics"]
    assert d["n_trades"] > 0 and d["mae"]["n"] > 0 and "pct_above_ema" in d["buckets"]
    path = tmp_path / "r.html"
    R.write_report(out, str(path), str(tmp_path / "r.json"))
    text = path.read_text(encoding="utf-8")
    assert "Time frame, candle type and stop-loss" in text and "survivorship" in text and "<table>" in text
    assert (tmp_path / "r.json").stat().st_size > 1000


def test_variants_do_not_mutate_base():
    base = P()
    before = dict(base)
    R.grid_variants(frames(4, 500), base, "2023-01-01")
    assert base == before


def test_drift_benchmark_exact_on_a_steady_climb():
    idx = pd.bdate_range("2024-01-01", periods=100)
    o = 100 * 1.01 ** np.arange(100)
    df = pd.DataFrame({"Open": o, "High": o, "Low": o, "Close": o, "Volume": 1.0}, index=idx)
    d = R.drift_benchmark({"A": df}, 5)
    assert d["mean"] == pytest.approx((1.01 ** 5 - 1) * 100, rel=1e-9) and d["share_positive"] == 100.0 and d["n"] == 100 - 6
    assert R.drift_benchmark({"A": df.iloc[:4]}, 5)["n"] == 0
