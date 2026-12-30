import pytest

from ema_backtester import names as nm

SAMPLE = """SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE
AADHARHFC,Aadhar Housing Finance Limited,EQ,15-MAY-2024,10,1,INE883F01010,10
HDFCAMC,HDFC Asset Management Company Limited,EQ,06-AUG-2018,5,1,INE127D01025,5
ACC,ACC LIMITED,EQ,01-JAN-1996,10,1,INE012A01025,10
GVT&D,GE Vernova T&D India Ltd.,EQ,01-JAN-2000,2,1,INE200A01026,2
WAAREEENER,  Waaree   Energies   Limited ,EQ,28-OCT-2024,10,1,INE377N01017,10
BADROW,,EQ,01-JAN-2000,10,1,X,10
"""


def test_clean_name_removes_suffix_and_spaces():
    assert nm.clean_name("Aadhar Housing Finance Limited") == "Aadhar Housing Finance"
    assert nm.clean_name("GE Vernova T&D India Ltd.") == "GE Vernova T&D India"
    assert nm.clean_name("  Waaree   Energies   LIMITED ") == "Waaree Energies"
    assert nm.clean_name("Bajaj Housing Finance, Limited") == "Bajaj Housing Finance"
    assert nm.clean_name("Limited Brands India") == "Limited Brands India"           # only a TRAILING suffix is removed


def test_parse_equity_list_handles_the_nse_layout():
    out = nm.parse_equity_list(SAMPLE)
    assert out["AADHARHFC"] == "Aadhar Housing Finance" and out["HDFCAMC"] == "HDFC Asset Management Company"
    assert out["ACC"] == "ACC" and out["GVT&D"] == "GE Vernova T&D India" and out["WAAREEENER"] == "Waaree Energies"
    assert "BADROW" not in out and len(out) == 5


def test_names_file_roundtrip_and_comments(tmp_path):
    f = tmp_path / "company_names.csv"
    nm.save_names_file(str(f), {"B": "Beta Co", "A": "Alpha, Inc"})
    assert nm.load_names_file(str(f)) == {"A": "Alpha, Inc", "B": "Beta Co"}
    f.write_text("# my names\nsymbol,name\nxyz,Xyz Industries\n\n")
    assert nm.load_names_file(str(f)) == {"XYZ": "Xyz Industries"}
    assert nm.load_names_file(str(tmp_path / "missing.csv")) == {}


def test_norm_is_forgiving():
    assert nm.norm("Aadhar Housing Finance Ltd.") == nm.norm("AADHAR HOUSING FINANCE") == "aadharhousingfinance"
    assert nm.norm("L&T Finance") == nm.norm("L and T finance")


def test_resolve_symbol_or_name():
    names = {"AADHARHFC": "Aadhar Housing Finance", "LTF": "L&T Finance", "DUP1": "Same Name", "DUP2": "Same Name"}
    assert nm.resolve("aadharhfc", names) == ("AADHARHFC", True)
    assert nm.resolve("Aadhar Housing Finance Limited", names) == ("AADHARHFC", True)
    assert nm.resolve("L&T FINANCE", names) == ("LTF", True)
    assert nm.resolve("Same Name", names) == ("SAME NAME", False)                 # two matches: do not guess
    assert nm.resolve("Nothing Here", names) == ("NOTHING HERE", False)
    assert nm.resolve("XYZ", names, known={"XYZ"}) == ("XYZ", True)               # a symbol on the watchlist is accepted as is


def test_get_names_downloads_only_when_something_is_missing(tmp_path, monkeypatch):
    f = tmp_path / "n.csv"
    nm.save_names_file(str(f), {"AAA": "Alpha"})
    calls = []
    monkeypatch.setattr(nm, "fetch_nse_names", lambda *a, **k: calls.append(1) or {"AAA": "Wrong", "BBB": "Beta"})
    assert nm.get_names(["AAA"], str(f)) == {"AAA": "Alpha"} and calls == []       # everything known: no download
    got = nm.get_names(["AAA", "BBB"], str(f))
    assert got["AAA"] == "Alpha" and got["BBB"] == "Beta" and len(calls) == 1      # the file wins over the download
    assert nm.get_names(["AAA"], str(f), need_all=True)["BBB"] == "Beta" and len(calls) == 2
    assert nm.get_names(["ZZZ"], str(f), fetch=False) == {"AAA": "Alpha"}


class FakeResp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text


def test_fetch_nse_names_falls_back_and_never_raises(monkeypatch):
    import requests
    seen = []
    def get(url, headers=None, timeout=None):
        seen.append(url)
        if "nsearchives" in url:
            return FakeResp(403, "Access Denied")
        return FakeResp(200, SAMPLE)
    monkeypatch.setattr(requests, "get", get)
    assert nm.fetch_nse_names()["AADHARHFC"] == "Aadhar Housing Finance" and len(seen) == 2
    def boom(*a, **k): raise requests.ConnectionError("blocked")
    monkeypatch.setattr(requests, "get", boom)
    assert nm.fetch_nse_names() == {}
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResp(200, "<html>captcha</html>"))
    assert nm.fetch_nse_names() == {}


def test_yahoo_name_cleans_and_never_raises(monkeypatch):
    import types, sys
    class T:
        def __init__(self, ticker): self.ticker = ticker
        def get_info(self): return {"longName": "Aadhar Housing Finance Limited", "shortName": "AADHAR HOUSING"}
    fake = types.SimpleNamespace(Ticker=T)
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    assert nm.yahoo_name("AADHARHFC") == "Aadhar Housing Finance"
    class Broken:
        def __init__(self, ticker): raise RuntimeError("rate limited")
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Broken))
    assert nm.yahoo_name("AADHARHFC") == ""
    class Empty:
        def __init__(self, ticker): pass
        def get_info(self): return {}
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Empty))
    assert nm.yahoo_name("X") == ""
