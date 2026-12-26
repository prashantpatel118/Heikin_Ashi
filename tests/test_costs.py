import pytest

from ema_backtester import costs
from .helpers import P


def test_tick_rounding():
    assert costs.round_up_tick(100.01) == 100.05
    assert costs.round_up_tick(100.05) == 100.05
    assert costs.round_up_tick(100.05000000000001) == 100.05   # float noise is not a new tick
    assert costs.round_down_tick(100.04999999999998) == 100.05
    assert costs.round_down_tick(100.04) == 100.00
    assert costs.round_down_tick(100.05) == 100.05
    assert costs.round_down_tick(100.099) == 100.05


def test_buy_up_sell_down_and_floor():
    p = P()
    assert costs.buy_fill(500, p) == 500.5                 # 500*1.001 = 500.5
    assert costs.sell_fill(520, p) == 519.45               # 519.48 -> down to tick
    assert costs.sell_fill(0.06, P(slip_pct=50)) == 0.05   # floored at one tick


def test_fixed_paise_slippage():
    p = P(slip_pct=0, slip_paise=7)
    assert costs.buy_fill(100, p) == 100.10                # 100.07 -> up
    assert costs.sell_fill(100, p) == 99.90                # 99.93 -> down


def test_cost_stack_hand_checked():
    """Buy 100 @ 500 = 50,000; sell 100 @ 520 = 52,000 (hand calculation)."""
    ch = costs.charges(50000, 52000, P())
    assert ch["brokerage"] == 40.00          # min(20, 0.1% of 50,000=50) + min(20, 52) = 20 + 20
    assert ch["stt"] == 102.00               # 0.1% of 102,000
    assert ch["exchange"] == 3.03            # 0.00297% of 102,000 = 3.0294
    assert ch["sebi"] == 0.10
    assert ch["ipft"] == 0.10
    assert ch["stamp"] == 7.50               # 0.015% of the BUY value only
    assert ch["dp"] == 20.00                 # 3.50 depository + 16.50 broker
    assert ch["gst"] == 11.38                # 18% of (40 + 3.03 + 0.10 + 0.10 + 20) = 11.3814
    assert ch["total"] == 184.11
    parts = [ch[k] for k in ("brokerage", "stt", "exchange", "sebi", "ipft", "stamp", "dp", "gst")]
    assert round(sum(parts), 2) == ch["total"]


def test_small_order_brokerage_is_percent_with_floor():
    ch = costs.charges(1000, 1000, P())       # 0.1% = 1.00 -> floor Rs 2 per order
    assert ch["brokerage"] == 4.00


def test_no_dp_charge_under_100():
    assert costs.charges(90, 90, P())["dp"] == 0.0


def test_zero_brokerage_setting():
    assert costs.charges(50000, 50000, P(brokerage_flat=0))["brokerage"] == 0.0
