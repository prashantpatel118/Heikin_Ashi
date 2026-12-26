"""Slippage, tick rounding and the Indian equity DELIVERY cost stack.

Rates below were checked on 19-Dec-2026 against Groww's pricing pages
(groww.in/p/pricing, groww.in/pricing/stocks and the Groww help pages for
delivery charges). Re-check them before trusting results; every rate lives in
COSTS so you can edit one place.
"""
import math

TICK = 0.05

COSTS = {
    "stt_pct": 0.1,            # delivery STT, charged on BOTH buy and sell
    "exch_pct": 0.00297,       # NSE transaction charge, both sides
    "sebi_pct": 0.0001,        # SEBI turnover fee (Rs 10 / crore), both sides
    "ipft_pct": 0.0001,        # NSE investor protection fund, both sides
    "stamp_buy_pct": 0.015,    # stamp duty, BUY side only
    "dp_depository": 3.5,      # depository charge per sell (per scrip per day)
    "dp_broker": 16.5,         # Groww DP charge per sell
    "dp_min_sell_value": 100.0,  # no DP charge when sell value is below this
    "gst_pct": 18.0,           # on brokerage, exchange, SEBI, IPFT and DP charges
    "brokerage_min": 2.0,
}


def round_up_tick(x):
    return round(math.ceil(round(x / TICK, 6)) * TICK, 2)


def round_down_tick(x):
    return round(math.floor(round(x / TICK, 6)) * TICK, 2)


def buy_fill(price, p):
    """Buy price after slippage, rounded UP to the 0.05 tick."""
    return round_up_tick(price * (1 + p["slip_pct"] / 100.0) + p["slip_paise"] / 100.0)


def sell_fill(price, p):
    """Sell price after slippage, rounded DOWN to the tick and floored at one tick."""
    return max(TICK, round_down_tick(price * (1 - p["slip_pct"] / 100.0) - p["slip_paise"] / 100.0))


def _r(x):
    return round(x + 1e-12, 2)


def brokerage(value, p):
    flat = p["brokerage_flat"]
    if flat <= 0:
        return 0.0
    return max(min(flat, value * p["brokerage_pct"] / 100.0), COSTS["brokerage_min"])


def charges(buy_value, sell_value, p):
    """Every component rounded to 2 decimals; total is the sum of the rounded
    parts so the card always adds up exactly."""
    c = COSTS
    turnover = buy_value + sell_value
    parts = {
        "brokerage": _r(brokerage(buy_value, p) + brokerage(sell_value, p)),
        "stt": _r(turnover * c["stt_pct"] / 100.0),
        "exchange": _r(turnover * c["exch_pct"] / 100.0),
        "sebi": _r(turnover * c["sebi_pct"] / 100.0),
        "ipft": _r(turnover * c["ipft_pct"] / 100.0),
        "stamp": _r(buy_value * c["stamp_buy_pct"] / 100.0),
        "dp": _r(c["dp_depository"] + c["dp_broker"]) if sell_value >= c["dp_min_sell_value"] else 0.0,
    }
    gst_base = parts["brokerage"] + parts["exchange"] + parts["sebi"] + parts["ipft"] + parts["dp"]
    parts["gst"] = _r(gst_base * c["gst_pct"] / 100.0)
    parts["total"] = _r(sum(parts.values()))
    return parts
