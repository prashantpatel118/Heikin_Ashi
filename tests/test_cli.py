import pytest

from ema_backtester import cli, config, data
from .helpers import FakeFetcher, random_df, yahoo_frame


def test_research_command_writes_report(conn, dsn, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", dsn)
    syms = [f"R{i}" for i in range(5)]
    data.register_symbols(conn, syms)
    table = {}
    for i, s in enumerate(syms):
        d = random_df(1000, i)
        table[s + ".NS"] = yahoo_frame([tuple(r) for r in d[["Open", "High", "Low", "Close"]].to_numpy()], start="2022-01-03")
    import datetime as dt
    data.update_all(conn, fetcher=FakeFetcher(table), now=dt.datetime(2030, 1, 1, tzinfo=data.IST))
    out = tmp_path / "rep.html"
    assert cli.main(["research", "--out", str(out)]) == 0
    assert "Time frame, candle type and stop-loss" in out.read_text(encoding="utf-8")


def test_research_command_refuses_without_data(conn, dsn, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "DATABASE_URL", dsn)
    assert cli.main(["research", "--out", str(tmp_path / "x.html")]) == 1
    assert "at least 3 stocks" in capsys.readouterr().out
