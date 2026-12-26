"""Settings, defaults and validation for every backtest parameter."""
import hashlib
import json
import os

from .signals import SIGNAL_DEFAULTS

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://postgres@localhost:5432/ema_bt")
SYMBOLS_FILE = os.environ.get("SYMBOLS_FILE", "my_stocks.txt")
SYMBOL_MAP_FILE = os.environ.get("SYMBOL_MAP_FILE", "symbol_map.csv")  # optional: symbol,yahoo_ticker

# name: (default, kind, min, max, choices)
SPEC = {
    "timeframe": ("daily", "choice", None, None, ["daily", "weekly", "monthly"]),
    "candle": ("HA", "choice", None, None, ["HA", "regular"]),
    "fill_mode": ("next_open", "choice", None, None, ["next_open", "same_close"]),
    "ema_len": (SIGNAL_DEFAULTS["ema_len"], "int", 2, 200, None),
    "red_count": (SIGNAL_DEFAULTS["red_count"], "int", 1, 10, None),
    "profit_exit": (True, "bool", None, None, None),          # profit-aware sell: see engine.py
    "profit_reds": (5, "int", 2, 30, None),
    "profit_below_ema_pct": (5.0, "float", 0, 50, None),
    "require_green": (SIGNAL_DEFAULTS["require_green"], "bool", None, None, None),
    "warmup": (SIGNAL_DEFAULTS["warmup"], "int", 20, 250, None),
    "ignore_buy_on_exit_bar": (True, "bool", None, None, None),
    "use_volume": (False, "bool", None, None, None),
    "vol_mult": (1.5, "float", 0.1, 20, None),
    "use_rsi": (False, "bool", None, None, None),
    "rsi_min": (50, "float", 1, 99, None),
    "use_trend": (False, "bool", None, None, None),
    "trend_len": (50, "int", 5, 400, None),
    "start_date": ("", "date", None, None, None),
    "end_date": ("", "date", None, None, None),
    "stop_type": ("pct", "choice", None, None, ["none", "pct", "atr"]),   # default: 2.5% stop-loss
    "stop_pct": (2.5, "float", 0.1, 50, None),
    "stop_atr": (2.0, "float", 0.1, 20, None),
    "sizing": ("amount", "choice", None, None, ["amount", "qty"]),
    "amount": (50000.0, "float", 1000, 1e8, None),
    "qty": (10, "int", 1, 1000000, None),
    "slip_pct": (0.1, "float", 0, 5, None),
    "slip_paise": (0.0, "float", 0, 500, None),
    "brokerage_flat": (20.0, "float", 0, 1000, None),
    "brokerage_pct": (0.1, "float", 0, 5, None),
    "start_capital": (1000000.0, "float", 1000, 1e10, None),
    "whipsaw_bars": (5, "int", 1, 60, None),
}

DEFAULTS = {k: v[0] for k, v in SPEC.items()}


def validate_params(raw):
    """Merge `raw` over defaults; raise ValueError with a plain message on bad input."""
    import datetime as dt
    out = dict(DEFAULTS)
    for k, v in (raw or {}).items():
        if k not in SPEC:
            continue
        default, kind, lo, hi, choices = SPEC[k]
        try:
            if kind == "bool":
                if isinstance(v, str):
                    v = v.lower() in ("1", "true", "yes", "on")
                v = bool(v)
            elif kind == "int":
                v = int(float(v))
            elif kind == "float":
                v = float(v)
            elif kind == "choice":
                v = str(v)
                if v not in choices:
                    raise ValueError(f"{k} must be one of {', '.join(choices)}")
            elif kind == "date":
                v = "" if v in (None, "") else dt.date.fromisoformat(str(v)).isoformat()
        except (TypeError, ValueError) as e:
            raise ValueError(f"Invalid value for {k}: {v!r} ({e})")
        if lo is not None and v < lo:
            raise ValueError(f"{k} must be at least {lo}")
        if hi is not None and v > hi:
            raise ValueError(f"{k} must be at most {hi}")
        out[k] = v
    if out["start_date"] and out["end_date"] and out["start_date"] > out["end_date"]:
        raise ValueError("start_date must be on or before end_date")
    return out


def params_hash(p):
    return hashlib.sha1(json.dumps(p, sort_keys=True, default=str).encode()).hexdigest()[:16]
