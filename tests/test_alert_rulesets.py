import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(__file__))


def load(monkeypatch, rule_set=None):
    monkeypatch.setenv("BOT_TOKEN", "x"); monkeypatch.setenv("CHAT_ID", "y"); monkeypatch.syspath_prepend(ROOT)
    if rule_set is None:
        monkeypatch.delenv("RULE_SET", raising=False)
    else:
        monkeypatch.setenv("RULE_SET", rule_set)
    sys.modules.pop("daily_alert", None)
    import daily_alert
    return daily_alert


def test_rule_set_selects_weekly_original(monkeypatch):
    da = load(monkeypatch, "original_weekly")
    assert da.TIMEFRAME == "weekly" and da.PARAMS["ma_type"] == "ema" and da.PARAMS["entry_mode"] == "close"
    assert da.PARAMS["warmup"] == 40 and da.STOP_PCT is None


def test_rule_set_selects_weekly_sma_touch(monkeypatch):
    da = load(monkeypatch, "weekly_sma_touch")
    assert da.TIMEFRAME == "weekly" and da.PARAMS["ma_type"] == "sma" and da.PARAMS["entry_mode"] == "touch"
    assert da.PARAMS["exit_on_ma"] is True and da.PARAMS["ma_source"] == "ha"


def test_no_rule_set_means_original_daily_and_bad_name_is_refused(monkeypatch):
    da = load(monkeypatch)
    assert da.TIMEFRAME == "daily" and da.STOP_PCT == 2.5
    with pytest.raises(SystemExit) as e:
        load(monkeypatch, "nonsense")
    assert "Unknown RULE_SET" in str(e.value)
