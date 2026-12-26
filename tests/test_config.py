from ema_backtester import config


def test_strategy_defaults():
    d = config.DEFAULTS
    assert d["stop_type"] == "pct" and d["stop_pct"] == 2.5
    assert d["require_green"] is True and d["ema_len"] == 20 and d["red_count"] == 3
    assert d["candle"] == "HA" and d["fill_mode"] == "next_open"


def test_weekly_alert_follows_the_backtester_signal_settings(monkeypatch):
    import os, sys
    monkeypatch.setenv("BOT_TOKEN", "x"); monkeypatch.setenv("CHAT_ID", "y")
    monkeypatch.syspath_prepend(os.path.dirname(os.path.dirname(__file__)))
    sys.modules.pop("weekly_alert", None)
    import weekly_alert as wa
    d = config.DEFAULTS
    for k in ("candle", "ema_len", "red_count", "require_green"):
        assert wa.PARAMS[k] == d[k]                              # same signal settings as the page
    for k in ("profit_exit", "profit_reds", "profit_below_ema_pct"):
        assert wa.BT[k] == d[k]                                  # same sell rule
    assert wa.TIMEFRAME == "weekly" and wa.BT["warmup"] == 40 and wa.STOP_PCT is None   # weekly: no stop, 40 warm-up bars
