/* EMA breakout audit: single-page viewer. Vanilla JS, no build step. */
(function () {
  "use strict";
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };

  var GROUPS = [
    ["Signals", ["timeframe", "candle", "ema_len", "require_green", "red_count", "warmup"]],
    ["Execution", ["fill_mode", "ignore_buy_on_exit_bar", "stop_type", "stop_pct", "stop_atr"]],
    ["Sell rule", ["profit_exit", "profit_reds", "profit_below_ema_pct"]],
    ["Optional buy filters", ["use_volume", "vol_mult", "use_rsi", "rsi_min", "use_trend", "trend_len"]],
    ["Position size", ["sizing", "amount", "qty"]],
    ["Slippage and brokerage", ["slip_pct", "slip_paise", "brokerage_flat", "brokerage_pct"]],
    ["Range and reporting", ["start_date", "end_date", "start_capital", "whipsaw_bars"]]
  ];
  var LABELS = {
    timeframe: ["Time frame", "Weekly and monthly bars are built from daily data. Percent stops and warm-up bars need rescaling; the warm-up resets when you switch."],
    candle: ["Candle type for the red-candle rule", "Heikin Ashi smooths noise; regular uses close below open."],
    ema_len: ["EMA length", "Buy when the close crosses above this EMA."],
    require_green: ["Entry candle must be green", "The candle that crosses above the EMA must also be green (same candle type)."],
    red_count: ["Red candles in a row to sell", "Fires once, on the day the last red forms."],
    warmup: ["Warm-up bars", "No signals during the first bars of history."],
    fill_mode: ["Fill price", "Next day's open avoids look-ahead. Same day's close is optimistic."],
    ignore_buy_on_exit_bar: ["Ignore a buy on the exit day", "Off means: exit, then re-enter at the same fill."],
    stop_type: ["Stop-loss", "Measured from the entry price before slippage."], stop_pct: ["Stop distance (%)", "Used when stop-loss is Percent. Default 2.5."],
    stop_atr: ["Stop distance (× ATR 14)", "Used when stop-loss is ATR."],
    profit_exit: ["Wait longer when the trade is in profit", "At the 3rd red candle: sell if the trade is at a loss (close at or below your buy price). If it is in profit, keep holding until one of the two limits below is reached. Off = always sell at the 3rd red."],
    profit_reds: ["...wait for this many red candles in a row", "Sell when the streak reaches this length."],
    profit_below_ema_pct: ["...or a close this far below the EMA (%)", "Whichever comes first. 0 switches this condition off."],
    use_volume: ["Require high volume", ""], vol_mult: ["Volume at least (× 20-day average)", ""],
    use_rsi: ["Require RSI above a level", ""], rsi_min: ["Minimum RSI (14)", ""],
    use_trend: ["Require close above a longer EMA", ""], trend_len: ["Longer EMA length", ""],
    sizing: ["Sizing", ""], amount: ["Rupees per trade", "Quantity = whole shares that fit."],
    qty: ["Shares per trade", "Used when sizing is Fixed quantity."],
    slip_pct: ["Slippage per side (%)", ""], slip_paise: ["Extra slippage (paise)", ""],
    brokerage_flat: ["Brokerage cap per order (₹)", "0 means no brokerage."],
    brokerage_pct: ["Brokerage rate (%)", "The lower of the cap and this rate applies."],
    start_date: ["Backtest from", "Leave empty for all history."], end_date: ["Backtest to", ""],
    start_capital: ["Starting capital (₹)", "Used for drawdown percent and the equity curve."],
    whipsaw_bars: ["Whipsaw: exit within (bars)", "A losing trade that ends this fast gets a badge."]
  };
  var TF_WARM = { daily: 60, weekly: 40, monthly: 24 };
  var TF_WORD = { daily: "daily", weekly: "weekly", monthly: "monthly" };
  var CHOICE_TEXT = {
    daily: "Daily", weekly: "Weekly", monthly: "Monthly",
    HA: "Heikin Ashi", regular: "Regular", next_open: "Next day's open", same_close: "Same day's close",
    none: "None", pct: "Percent", atr: "ATR", amount: "Rupee amount", qty: "Fixed quantity"
  };
  var REASON_TEXT = { red_streak: "Red candles", red_streak_profit: "Red candles (waited while in profit)", below_ema: "Below the EMA (waited while in profit)", stop_loss: "Stop-loss", open: "Still open" };

  var S = {
    meta: null, params: {}, run: null, filtered: [], selectedId: null, mode: "ha",
    chart: null, chartData: null, charts: {}, loading: false, pollTimer: null, sort: { key: "net_pnl", dir: -1 }
  };
  var LS = window.localStorage;

  /* ---------- helpers ---------- */
  var nfInt = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
  var nf2 = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  function rs(n, dec) {
    if (n === null || n === undefined || isNaN(n)) return "–";
    var s = (dec ? nf2 : nfInt).format(Math.abs(n));
    return (n < 0 ? "−" : "") + "₹" + s;
  }
  function rsSigned(n) { return (n > 0 ? "+" : "") + rs(n); }
  function px(n) { return nf2.format(n); }
  function cls(n) { return n > 0 ? "gain" : n < 0 ? "loss" : ""; }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function dmy(iso) { if (!iso) return "–"; var d = new Date(iso + "T00:00:00"); return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }); }
  function dm(iso) { var d = new Date(iso + "T00:00:00"); return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short" }); }
  function cssv(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

  function api(path, opts) {
    return fetch(path, opts).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(j.error || ("Request failed (" + r.status + ")"));
        return j;
      }, function () {
        throw new Error(r.ok ? "The server sent an answer the page could not read." : "Request failed (" + r.status + ")");
      });
    });
  }
  function showBanner(msg, kind, retry) {
    var b = $("#banner");
    b.className = "banner" + (kind === "info" ? " info" : "");
    b.innerHTML = "<span>" + esc(msg) + "</span>" + (retry ? '<button class="btn ghost small" id="bannerRetry" type="button">Try again</button>' : "");
    b.hidden = false;
    if (retry) $("#bannerRetry").addEventListener("click", retry);
  }
  function hideBanner() { $("#banner").hidden = true; }

  /* ---------- theme ---------- */
  function setTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    try { LS.setItem("ema_theme", t); } catch (e) {}
    var b = $("#btnTheme");
    b.setAttribute("aria-label", t === "dark" ? "Switch to light theme" : "Switch to dark theme");
    if (S.run) { drawChart(); drawEquity(); if (!$("#panel-xirr").hidden) renderXirr(); }
  }

  /* ---------- params ---------- */
  function loadParams() {
    var saved = {};
    try { saved = JSON.parse(LS.getItem("ema_params") || "{}"); } catch (e) {}
    S.params = Object.assign({}, S.meta.defaults, saved);
  }
  function saveParams() { try { LS.setItem("ema_params", JSON.stringify(S.params)); } catch (e) {} }
  function syncFilterBarFromParams() { $("#fTimeframe").value = S.params.timeframe; $("#fCandle").value = S.params.candle; $("#fFill").value = S.params.fill_mode; }

  /* ---------- run ---------- */
  function setBusy(on) {
    S.loading = on;
    ["#btnRun", "#btnApply"].forEach(function (id) {
      var b = $(id); b.disabled = on;
      b.innerHTML = on ? '<span class="spinner"></span>Running…' : "Run backtest";
    });
    if (on) {
      $("#tradeList").innerHTML = '<li class="skeleton" aria-hidden="true"></li><li class="skeleton" aria-hidden="true"></li><li class="skeleton" aria-hidden="true"></li><li class="skeleton" aria-hidden="true"></li>';
      $("#listCount").textContent = "Running backtest…";
    }
  }
  function runBacktest(force) {
    if (S.loading) return Promise.resolve();
    hideBanner(); setBusy(true);
    return api("/api/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ params: S.params, force: !!force }) })
      .then(function (run) {
        S.run = run; setBusy(false);
        populateSymbols(); renderNotes(); applyFilters(true); renderEquityTab(); renderRules();
        if ($("#panel-xirr").hidden === false) renderXirr();
        if ($("#panel-compare").hidden === false) loadCompare();
      })
      .catch(function (e) {
        setBusy(false); S.run = null;
        $("#tradeList").innerHTML = '<li class="empty"><strong>The backtest did not run</strong>' + esc(e.message) + "</li>";
        $("#listCount").textContent = "–";
        showBanner(e.message, "error", function () { runBacktest(); });
      });
  }

  /* ---------- filters ---------- */
  function filterState() {
    return {
      symbol: $("#fSymbol").value, outcome: $("#fOutcome").value, reason: $("#fReason").value, cross: $("#fCross").value,
      from: $("#fFrom").value, to: $("#fTo").value, minDays: $("#fMinDays").value, maxDays: $("#fMaxDays").value
    };
  }
  function passes(t, f) {
    if (f.symbol && t.symbol !== f.symbol) return false;
    if (f.reason && t.exit_reason !== f.reason) return false;
    if (f.outcome === "win" && !(t.status === "closed" && t.net > 0)) return false;
    if (f.outcome === "loss" && !(t.status === "closed" && t.net <= 0)) return false;
    if (f.outcome === "open" && t.status !== "open") return false;
    if (f.outcome === "whipsaw" && !t.whipsaw) return false;
    if (f.cross) { var c = parseInt(f.cross, 10); if (c === 4 ? t.trade_no < 4 : t.trade_no !== c) return false; }
    if (f.from && t.entry_date < f.from) return false;
    if (f.to && t.entry_date > f.to) return false;
    if (f.minDays !== "" && t.holding_days < parseInt(f.minDays, 10)) return false;
    if (f.maxDays !== "" && t.holding_days > parseInt(f.maxDays, 10)) return false;
    return true;
  }
  function anyFilter() { var f = filterState(); return Object.keys(f).some(function (k) { return f[k] !== ""; }); }
  function applyFilters(keepSelection) {
    if (!S.run) return;
    var f = filterState();
    S.filtered = S.run.trades.filter(function (t) { return passes(t, f); });
    renderKpis(); renderList();
    var ids = S.filtered.map(function (t) { return t.id; });
    if (!ids.length) { S.selectedId = null; renderDetailEmpty(); return; }
    if (!(keepSelection && ids.indexOf(S.selectedId) >= 0)) S.selectedId = ids[0];
    select(S.selectedId, true);
  }
  function populateSymbols() {
    var cur = $("#fSymbol").value;
    var syms = Array.from(new Set(S.run.trades.map(function (t) { return t.symbol; }))).sort();
    $("#fSymbol").innerHTML = '<option value="">All symbols</option>' + syms.map(function (s) { return '<option value="' + esc(s) + '">' + esc(s) + "</option>"; }).join("");
    if (syms.indexOf(cur) >= 0) $("#fSymbol").value = cur;
  }

  /* ---------- KPIs ---------- */
  function dayNum(iso) { var p = iso.split("-"); return Date.UTC(+p[0], +p[1] - 1, +p[2]) / 86400000; }
  /* XIRR as a percent per year (null if undefined). Buys are money paid in, sells money received, on their real dates;
     all charges are booked on the exit day. Same method as the server (metrics.xirr). */
  function xirrOf(trades, includeOpen) {
    var fl = [];
    trades.forEach(function (t) {
      if (t.status !== "closed" && !includeOpen) return;
      fl.push([dayNum(t.entry_date), -t.qty * t.entry_price]);
      fl.push([dayNum(t.exit_date), t.qty * t.exit_price - t.charges.total]);
    });
    fl = fl.filter(function (f) { return f[1] !== 0; });
    if (fl.length < 2) return null;
    var t0 = Math.min.apply(null, fl.map(function (f) { return f[0]; }));
    var ts = fl.map(function (f) { return (f[0] - t0) / 365; }), cf = fl.map(function (f) { return f[1]; });
    if (!cf.some(function (x) { return x > 0; }) || !cf.some(function (x) { return x < 0; })) return null;
    var npv = function (r) { var s = 0; for (var i = 0; i < cf.length; i++) s += cf[i] / Math.pow(1 + r, ts[i]); return s; };
    var lo = -0.9999, hi = 1, fLo = npv(lo), fHi = npv(hi);
    while (fLo * fHi > 0 && hi < 1e6) { hi *= 4; fHi = npv(hi); }
    if (fLo * fHi > 0) return null;
    for (var k = 0; k < 300; k++) {
      var mid = (lo + hi) / 2, fm = npv(mid);
      if (fLo * fm <= 0) hi = mid; else { lo = mid; fLo = fm; }
    }
    return (lo + hi) / 2 * 100;
  }
  function barWord(p) { return { daily: "day", weekly: "week", monthly: "month" }[p.timeframe || "daily"]; }
  function ordinal(n) { var v = n % 100; return n + (v >= 11 && v <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th")); }
  function kpiStats(trades) {
    var closed = trades.filter(function (t) { return t.status === "closed"; });
    var wins = closed.filter(function (t) { return t.net > 0; });
    var losers = closed.filter(function (t) { return t.net < 0; });
    var gw = wins.reduce(function (a, t) { return a + t.net; }, 0);
    var gl = losers.reduce(function (a, t) { return a + t.net; }, 0);
    return {
      profit: gw, loss: gl, nProfit: wins.length, nLoss: losers.length, xirr: xirrOf(closed, false),
      n: closed.length, open: trades.length - closed.length, wins: wins.length,
      win: closed.length ? wins.length / closed.length * 100 : 0,
      net: closed.reduce(function (a, t) { return a + t.net; }, 0),
      gross: closed.reduce(function (a, t) { return a + t.gross; }, 0),
      charges: closed.reduce(function (a, t) { return a + t.charges.total + t.slippage; }, 0),
      pf: gl === 0 ? null : gw / Math.abs(gl)
    };
  }
  function renderKpis() {
    var k = kpiStats(S.filtered);
    var set = function (id, v, cl) { var e = $(id); e.textContent = v; e.className = "k-value" + (cl ? " " + cl : ""); };
    set("#kTrades", nfInt.format(k.n)); $("#kTradesSub").textContent = k.open ? "+ " + k.open + " still open" : (anyFilter() ? "after filters" : "closed trades");
    set("#kWin", k.n ? k.win.toFixed(1) + "%" : "–"); $("#kWinSub").textContent = k.n ? k.wins + " won, " + (k.n - k.wins) + " lost" : "";
    set("#kProfit", k.n ? rs(k.profit) : "–", cls(k.profit)); $("#kProfitSub").textContent = k.n ? "from " + k.nProfit + " winning trades" : "";
    set("#kLoss", k.n ? rs(k.loss) : "–", cls(k.loss)); $("#kLossSub").textContent = k.n ? "from " + k.nLoss + " losing trades" : "";
    set("#kXirr", k.xirr === null ? "–" : (k.xirr > 0 ? "+" : "") + k.xirr.toFixed(1) + "%", k.xirr === null ? "" : cls(k.xirr)); $("#kXirrSub").textContent = k.xirr === null ? "" : "a year, on money put to work";
    set("#kNet", k.n ? rs(k.net) : "–", cls(k.net)); $("#kNetSub").textContent = k.n ? "profit + loss, after all costs" : "";
    set("#kGross", k.n ? rs(k.gross) : "–", cls(k.gross)); $("#kGrossSub").textContent = k.n ? "before " + rs(k.charges) + " slippage and charges" : "";
    set("#kPF", k.pf === null ? (k.n ? "No losses" : "–") : k.pf.toFixed(2)); $("#kPFSub").textContent = k.pf === null ? "" : "profits ÷ losses";
    updateSelectedKpi();
  }
  function updateSelectedKpi() {
    var t = S.run && S.run.trades.find(function (x) { return x.id === S.selectedId; });
    var e = $("#kSel");
    if (!t) { e.textContent = "–"; e.className = "k-value"; $("#kSelSub").textContent = ""; return; }
    e.textContent = rsSigned(t.net); e.className = "k-value " + cls(t.net);
    $("#kSelSub").textContent = t.symbol + (t.status === "open" ? ", still open" : "");
  }

  /* ---------- list ---------- */
  function renderList() {
    var ul = $("#tradeList");
    var max = Math.max.apply(null, S.filtered.map(function (t) { return Math.abs(t.net); }).concat([1]));
    $("#listCount").textContent = S.filtered.length + (S.filtered.length === 1 ? " trade" : " trades") + (anyFilter() ? " of " + S.run.trades.length : "");
    if (!S.filtered.length) {
      ul.innerHTML = '<li class="empty" role="presentation"><strong>' + (S.run.trades.length ? "No trades match these filters" : "No trades in this backtest") + "</strong>" +
        (S.run.trades.length ? '<button class="btn ghost" type="button" id="emptyClear">Clear filters</button>' : "Try a longer date range, a shorter EMA, or switch off the optional filters in Settings.") + "</li>";
      var c = $("#emptyClear"); if (c) c.addEventListener("click", clearFilters);
      return;
    }
    ul.innerHTML = S.filtered.map(function (t) {
      var tone = t.status === "open" ? "open" : t.net >= 0 ? "gain" : "loss";
      var w = Math.max(3, Math.abs(t.net) / max * 100).toFixed(1);
      return '<li role="option" data-id="' + t.id + '" aria-selected="' + (t.id === S.selectedId) + '">' +
        '<span class="t-sym">' + esc(t.symbol) + (t.whipsaw ? '<span class="badge warn">Whipsaw</span>' : "") + (t.status === "open" ? '<span class="badge">Open</span>' : "") + "</span>" +
        '<span class="t-pnl ' + cls(t.net) + '">' + rsSigned(t.net) + "</span>" +
        '<span class="t-dates">' + dm(t.entry_date) + " → " + dm(t.exit_date) + "</span>" +
        '<span class="t-tags">' + t.holding_days + "d · cross " + t.trade_no + "</span>" +
        '<span class="t-bar ' + tone + '"><i style="width:' + w + '%"></i></span></li>';
    }).join("");
  }
  function select(id, scroll) {
    S.selectedId = id;
    $$("#tradeList li[data-id]").forEach(function (li) {
      var on = Number(li.dataset.id) === id;
      li.setAttribute("aria-selected", on ? "true" : "false");
      if (on && scroll && li.scrollIntoView) li.scrollIntoView({ block: "nearest" });
    });
    updateSelectedKpi();
    var t = S.run.trades.find(function (x) { return x.id === id; });
    renderMeta(t); renderCost(t); renderWhy(t);
    loadChart(t);
  }
  function move(delta) {
    if (!S.filtered.length) return;
    var i = S.filtered.findIndex(function (t) { return t.id === S.selectedId; });
    i = Math.min(S.filtered.length - 1, Math.max(0, (i < 0 ? 0 : i) + delta));
    select(S.filtered[i].id, true);
  }

  /* ---------- detail ---------- */
  function renderDetailEmpty() {
    $("#meta").innerHTML = '<div class="empty"><strong>Nothing selected</strong>Pick a trade from the list to see its chart and costs.</div>';
    $("#cost").innerHTML = ""; $("#why").innerHTML = ""; destroyChart();
    $("#chartState").hidden = false; $("#chartState").textContent = "No trade to show.";
    $("#chartCaption").textContent = ""; updateSelectedKpi();
  }
  function renderMeta(t) {
    var m = function (l, v, sub, c) { return '<div><span class="m-label">' + l + '</span><span class="m-value ' + (c || "") + '">' + v + "</span>" + (sub ? '<span class="m-sub">' + sub + "</span>" : "") + "</div>"; };
    var exitTxt = t.status === "open" ? "Still open" : (REASON_TEXT[t.exit_reason] || t.exit_reason);
    $("#meta").innerHTML =
      m("Stock", esc(t.symbol), "Long, delivery") +
      m("Entry", dmy(t.entry_date), "₹" + px(t.entry_price) + " (signal " + dm(t.entry_signal_date) + ")") +
      m(t.status === "open" ? "Marked at" : "Exit", dmy(t.exit_date), "₹" + px(t.exit_price)) +
      m("Held", t.holding_days + " days", t.bars_held + " trading days · cross " + t.trade_no) +
      m("Quantity", nfInt.format(t.qty), "₹" + nfInt.format(t.qty * t.entry_price) + " bought") +
      m("Exit reason", exitTxt, t.stop ? "stop was ₹" + px(t.stop) : "") +
      m("Net P&L", rsSigned(t.net) + (t.whipsaw ? '<span class="badge warn">Whipsaw</span>' : ""), (t.net / (t.qty * t.entry_price) * 100).toFixed(2) + "% of cost", cls(t.net));
  }
  function renderCost(t) {
    var c = t.charges;
    var row = function (l, v, c2) { return "<tr><td>" + l + "</td><td class='" + (c2 || "") + "'>" + v + "</td></tr>"; };
    $("#cost").innerHTML = "<h3>Cost breakdown</h3><table>" +
      row("Gross P&amp;L", rs(t.gross, true), cls(t.gross)) +
      row("Slippage", rs(-t.slippage, true), "loss") +
      row("Brokerage", rs(-c.brokerage, true)) + row("Securities transaction tax", rs(-c.stt, true)) +
      row("Exchange charges", rs(-c.exchange, true)) + row("SEBI fee", rs(-c.sebi, true)) +
      row("Investor protection fund", rs(-c.ipft, true)) + row("Stamp duty", rs(-c.stamp, true)) +
      row("Depository charges", rs(-c.dp, true)) + row("GST", rs(-c.gst, true)) +
      '<tr class="sub"><td>Total charges</td><td>' + rs(-c.total, true) + "</td></tr>" +
      '<tr class="total"><td>Net P&amp;L' + (t.status === "open" ? " (if sold now)" : "") + "</td><td class='" + cls(t.net) + "'>" + rs(t.net, true) + "</td></tr></table>";
  }
  function renderWhy(t) {
    var p = S.run.params, n = p.red_count;
    var items = ["<li><b>" + dmy(t.entry_signal_date) + ":</b> close crossed above the " + p.ema_len + " EMA.</li>",
      "<li><b>" + dmy(t.entry_date) + ":</b> bought at ₹" + px(t.entry_price) + (p.fill_mode === "next_open" ? " (open of the next day)." : " (that day's close).") + "</li>"];
    var nRed = (t.trigger_dates || []).length;
    if (t.exit_reason === "red_streak_profit") items.push("<li><b>" + dm(t.trigger_dates[0]) + " to " + dm(t.trigger_dates[nRed - 1]) + ":</b> the " + ordinal(p.red_count) + " red candle came while the trade was in profit, so the sell waited. It was sold when the streak reached " + nRed + " red candles (R1 to R" + nRed + " on the chart).</li>");
    if (t.exit_reason === "below_ema") items.push("<li><b>" + dmy(t.exit_signal_date) + ":</b> after " + nRed + " red candles in profit, the close fell more than " + p.profit_below_ema_pct + "% below the " + p.ema_len + " EMA, which ended the wait.</li>");
    if (t.exit_reason === "red_streak" && p.profit_exit && nRed > p.red_count) items.push("<li><b>" + dm(t.trigger_dates[0]) + " to " + dm(t.trigger_dates[nRed - 1]) + ":</b> the trade was in profit at the " + ordinal(p.red_count) + " red candle, so the sell waited, then it slipped to a loss on red candle " + nRed + " and was sold (R1 to R" + nRed + " on the chart).</li>");
    else if (t.exit_reason === "red_streak") items.push("<li><b>" + dm(t.trigger_dates[0]) + " to " + dm(t.trigger_dates[t.trigger_dates.length - 1]) + ":</b> " + n + " red " + (p.candle === "HA" ? "Heikin Ashi " : "") + "candles in a row (marked R1 to R" + n + " on the chart).</li>");
    if (t.exit_reason === "stop_loss") items.push("<li><b>" + dmy(t.exit_date) + ":</b> price fell to the stop at ₹" + px(t.stop) + (t.exit_raw < t.stop ? ", gapping lower, so the fill was the open." : ".") + "</li>");
    if (t.exit_reason === "open") items.push("<li>No exit signal yet. The result uses the latest close and estimated selling costs.</li>");
    else items.push("<li><b>" + dmy(t.exit_date) + ":</b> sold at ₹" + px(t.exit_price) + ".</li>");
    $("#why").innerHTML = "<h3>How this trade happened</h3><ol>" + items.join("") + "</ol>";
  }

  /* ---------- chart ---------- */
  function chartColors() {
    return { bg: cssv("--panel"), text: cssv("--chart-text"), grid: cssv("--chart-grid"), up: cssv("--up"), down: cssv("--down"), ema: cssv("--ema"), accent: cssv("--accent"), line: cssv("--line") };
  }
  function makeChart(el, height) {
    var c = chartColors(), LW = window.LightweightCharts;
    var ch = LW.createChart(el, {
      width: el.clientWidth || 600, height: height || el.clientHeight || 400,
      layout: { background: { type: "solid", color: c.bg }, textColor: c.text, fontFamily: "IBM Plex Sans, system-ui, sans-serif" },
      grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
      rightPriceScale: { borderColor: c.line }, timeScale: { borderColor: c.line, timeVisible: false },
      crosshair: { mode: 0 }
    });
    return ch;
  }
  function destroyChart() { if (S.chart) { try { S.chart.remove(); } catch (e) {} S.chart = null; } }
  function loadChart(t) {
    var st = $("#chartState");
    st.hidden = false; st.innerHTML = '<span><span class="spinner"></span>Loading chart…</span>';
    var wanted = t.id;
    api("/api/chart/" + S.run.run_id + "/" + t.id).then(function (d) {
      if (wanted !== S.selectedId) return;           // user already moved on
      S.chartData = d; S.mode = S.mode || (d.candle === "HA" ? "ha" : "regular");
      st.hidden = true; drawChart();
    }).catch(function (e) {
      if (wanted !== S.selectedId) return;
      destroyChart(); st.hidden = false; st.textContent = "Could not load the chart: " + e.message;
    });
  }
  function drawChart() {
    var d = S.chartData; if (!d || !window.LightweightCharts) return;
    destroyChart();
    var el = $("#chart"), c = chartColors(), t = d.trade;
    S.chart = makeChart(el);
    var bars = (S.mode === "ha" ? d.ha : d.regular).map(function (b) { return Object.assign({}, b); });
    var trig = {}; (t.trigger_dates || []).forEach(function (x, i) { trig[x] = i + 1; });
    bars.forEach(function (b) { if (trig[b.time]) { b.borderColor = c.accent; b.wickColor = c.accent; } });
    var cs = S.chart.addCandlestickSeries({ upColor: c.up, downColor: c.down, borderUpColor: c.up, borderDownColor: c.down, wickUpColor: c.up, wickDownColor: c.down });
    cs.setData(bars);
    var ema = S.chart.addLineSeries({ color: c.ema, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, title: "EMA " + d.ema_len });
    ema.setData(d.ema);
    var mk = [];
    mk.push({ time: t.entry_signal_date, position: "belowBar", color: c.ema, shape: "circle", text: "Cross" });
    mk.push({ time: t.entry_bar || t.entry_date, position: "belowBar", color: c.up, shape: "arrowUp", text: "Buy " + px(t.entry_price) });
    (t.trigger_dates || []).forEach(function (x, i) { mk.push({ time: x, position: "aboveBar", color: c.accent, shape: "circle", text: "R" + (i + 1) }); });
    mk.push({ time: t.exit_bar || t.exit_date, position: "aboveBar", color: c.down, shape: "arrowDown", text: (t.exit_reason === "stop_loss" ? "Stop " : t.status === "open" ? "Now " : "Sell ") + px(t.exit_price) });
    mk.sort(function (a, b) { return a.time < b.time ? -1 : a.time > b.time ? 1 : 0; });
    cs.setMarkers(mk);
    if (t.stop && cs.createPriceLine) cs.createPriceLine({ price: t.stop, color: c.down, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "Stop" });
    S.chart.timeScale().fitContent();
    $("#segHA").setAttribute("aria-pressed", S.mode === "ha");
    $("#segReg").setAttribute("aria-pressed", S.mode === "regular");
    $("#chartCaption").textContent = (S.mode === "ha" ? "Heikin Ashi" : "Regular") + " " + (TF_WORD[d.timeframe] || "daily") + " candles · " + d.ema_len + " EMA of regular closes · amber outline = candles that triggered the exit" + (t.stop ? " · dashed line = stop" : "");
  }
  window.addEventListener("resize", function () {
    if (S.chart) S.chart.applyOptions({ width: $("#chart").clientWidth });
    if (S.charts.equity) S.charts.equity.applyOptions({ width: $("#equityChart").clientWidth });
    if (S.charts.xirr) S.charts.xirr.applyOptions({ width: $("#xirrChart").clientWidth });
  });

  /* ---------- equity / stocks tab ---------- */
  function renderEquityTab() {
    if (!S.run) return;
    var s = S.run.summary;
    $("#extraStats").innerHTML = [
      ["Max drawdown", rs(-s.max_dd) + " (" + s.max_dd_pct.toFixed(1) + "%)"], ["Payoff ratio", s.payoff_ratio === null ? "–" : s.payoff_ratio.toFixed(2)],
      ["Expectancy per trade", rsSigned(s.expectancy)], ["Average hold", s.avg_hold_days + " days"],
      ["Best trade", rsSigned(s.best_trade)], ["Worst trade", rsSigned(s.worst_trade)],
      ["Stopped out", stoppedOut(S.run.trades)], ["Time in market", s.exposure_pct.toFixed(1) + "%"], ["Open now", s.open_trades + " (" + rsSigned(s.open_unrealised) + ")"],
      ["Gross P&L", rs(s.gross_pnl)], ["Slippage", rs(-s.slippage)], ["Charges", rs(-s.charges)], ["Net P&L", rs(s.net_pnl)]
    ].map(function (r) { return "<div><dt>" + r[0] + "</dt><dd>" + r[1] + "</dd></div>"; }).join("");
    drawEquity(); renderSymTable();
  }
  function stoppedOut(trades) {
    var closed = trades.filter(function (t) { return t.status === "closed"; });
    var n = closed.filter(function (t) { return t.exit_reason === "stop_loss"; }).length;
    return n + (closed.length ? " (" + (n / closed.length * 100).toFixed(0) + "%)" : "");
  }
  function drawEquity() {
    if (!S.run || !window.LightweightCharts) return;
    var el = $("#equityChart"); if (S.charts.equity) { try { S.charts.equity.remove(); } catch (e) {} S.charts.equity = null; }
    var pts = S.run.equity_curve.filter(function (p) { return p.date; });
    if (!pts.length) { el.innerHTML = '<div class="empty">No closed trades yet.</div>'; return; }
    el.innerHTML = "";
    var c = chartColors(); var ch = makeChart(el, 300); S.charts.equity = ch;
    var seen = {}, data = [];
    pts.forEach(function (p) { if (seen[p.date] !== undefined) data[seen[p.date]].value = p.equity; else { seen[p.date] = data.length; data.push({ time: p.date, value: p.equity }); } });
    var line = ch.addAreaSeries ? ch.addAreaSeries({ lineColor: c.accent, topColor: "rgba(233,162,59,.25)", bottomColor: "rgba(233,162,59,0)", lineWidth: 2 }) : ch.addLineSeries({ color: c.accent });
    line.setData(data); ch.timeScale().fitContent();
  }
  function renderSymTable() {
    var rows = S.run.by_symbol.slice(), k = S.sort.key, d = S.sort.dir;
    rows.sort(function (a, b) { return (a[k] < b[k] ? -1 : a[k] > b[k] ? 1 : 0) * d; });
    var body = $("#symTable tbody");
    body.innerHTML = rows.length ? rows.map(function (r) {
      return '<tr data-symbol="' + esc(r.symbol) + '" style="cursor:pointer"><td>' + esc(r.symbol) + '</td><td class="num">' + r.trades + '</td><td class="num">' + r.win_rate.toFixed(0) + '%</td><td class="num ' + cls(r.net_pnl) + '">' + rsSigned(r.net_pnl) + "</td></tr>";
    }).join("") : '<tr><td colspan="4" class="empty">No closed trades.</td></tr>';
  }

  /* ---------- XIRR and profit and loss tab ---------- */
  function renderXirr() {
    var x = S.run && S.run.xirr, s = S.run && S.run.summary, head = $("#xirrHeadline");
    if (!x || !x.has_data) {
      head.innerHTML = '<div class="empty"><strong>No closed trades yet</strong>XIRR needs at least one finished trade.</div>';
      $("#xirrStats").innerHTML = ""; $("#xirrNote").textContent = ""; $("#plNote").textContent = "";
      $("#plTable").querySelector("tbody").innerHTML = ""; $("#xirrYears").querySelector("tbody").innerHTML = "";
      if (S.charts.xirr) { try { S.charts.xirr.remove(); } catch (e) {} S.charts.xirr = null; }
      $("#xirrChart").innerHTML = ""; return;
    }
    var pct = function (v) { return v === null || v === undefined ? "–" : (v > 0 ? "+" : "") + v.toFixed(1) + "%"; };
    head.innerHTML = '<span class="big ' + cls(x.xirr_closed) + '">' + pct(x.xirr_closed) + '</span><span class="sub">a year (XIRR, closed trades)</span>' +
      (x.xirr_with_open !== null ? '<span class="sub">' + pct(x.xirr_with_open) + " counting open positions at the latest close</span>" : "");
    var diff = (x.xirr_closed !== null && x.simple_annual !== null) ? Math.abs(x.xirr_closed - x.simple_annual) : null;
    $("#xirrNote").textContent = "XIRR counts every buy as money you put in and every sell as money you get back, on their real dates, and returns one yearly rate. " +
      "Cross-check: net profit ÷ average money in the market ÷ years = " + pct(x.simple_annual) + " a year" +
      (diff !== null && diff > 0.5 * Math.max(Math.abs(x.xirr_closed), 1) ? " (these two normally agree roughly; a big gap means returns were uneven over time)." : ". The two agree roughly, as they should.") +
      " It assumes you could fund every signal: there is no cap on how many positions are open at once.";
    var row = function (label, g, n, tone) { return "<tr><td>" + label + '</td><td class="num ' + (tone || "") + '">' + g + '</td><td class="num ' + (tone || "") + '">' + n + "</td></tr>"; };
    $("#plTable").querySelector("tbody").innerHTML =
      row("Winning trades", s.gross_profit_trades, s.profit_trades) +
      row("Total profit on the winning trades", rs(s.gross_profit_total, true), rs(s.profit_total, true), "gain") +
      row("Losing trades", s.gross_loss_trades, s.loss_trades) +
      row("Total loss on the losing trades", rs(s.gross_loss_total, true), rs(s.loss_total, true), "loss") +
      '<tr class="total"><td>Result (profit + loss)</td><td class="num ' + cls(s.gross_pnl) + '">' + rs(s.gross_pnl, true) + '</td><td class="num ' + cls(s.net_pnl) + '">' + rs(s.net_pnl, true) + "</td></tr>";
    $("#plNote").textContent = "Gross P&L " + rs(s.gross_pnl, true) + " − slippage " + rs(s.slippage, true) + " − charges " + rs(s.charges, true) + " = net P&L " + rs(s.net_pnl, true) +
      ". Each column sorts the trades by its own result, so a trade that gained before costs but lost after them is a winner on the left and a loser on the right. Open positions are not counted.";
    $("#xirrStats").innerHTML = [
      ["Period", dmy(x.first_date) + " to " + dmy(x.last_date) + " (" + x.years + " years)"], ["Cash flows used", nfInt.format(x.flows)],
      ["Average money in the market", rs(x.avg_capital)], ["Peak money in the market", rs(x.peak_capital)],
      ["Open positions, average / peak", x.avg_positions + " / " + x.peak_positions]
    ].map(function (r) { return "<div><dt>" + r[0] + "</dt><dd>" + r[1] + "</dd></div>"; }).join("");
    $("#xirrYears").querySelector("tbody").innerHTML = x.by_year.map(function (y) {
      return "<tr><td>" + y.year + '</td><td class="num">' + y.trades + '</td><td class="num ' + cls(y.net) + '">' + rsSigned(y.net) + '</td><td class="num">' + rs(y.avg_capital) + '</td><td class="num ' + cls(y.return_on_avg_capital) + '">' + pct(y.return_on_avg_capital) + "</td></tr>";
    }).join("");
    drawXirrChart(x);
  }
  function drawXirrChart(x) {
    if (!window.LightweightCharts) return;
    var el = $("#xirrChart"); if (S.charts.xirr) { try { S.charts.xirr.remove(); } catch (e) {} S.charts.xirr = null; }
    el.innerHTML = ""; var c = chartColors(), ch = makeChart(el, 300); S.charts.xirr = ch;
    var s = ch.addAreaSeries ? ch.addAreaSeries({ lineColor: c.ema, topColor: "rgba(111,168,220,.25)", bottomColor: "rgba(111,168,220,0)", lineWidth: 2 }) : ch.addLineSeries({ color: c.ema });
    s.setData(x.capital_curve.map(function (p) { return { time: p.date, value: p.capital }; })); ch.timeScale().fitContent();
  }

  /* ---------- compare tab ---------- */
  function loadCompare() {
    var box = $("#compareBody");
    box.innerHTML = '<div class="empty"><span class="spinner"></span>Running four backtests…</div>';
    api("/api/compare", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ params: S.params }) }).then(function (j) {
      var pf = function (v) { return v === null ? "–" : v.toFixed(2); };
      box.innerHTML = '<table class="grid"><thead><tr><th>Candle type</th><th>Fill price</th><th class="num">Trades</th><th class="num">Win rate</th><th class="num">Net P&amp;L</th><th class="num">Gross P&amp;L</th><th class="num">Profit factor</th><th class="num">Payoff</th><th class="num">Expectancy</th><th class="num">Max drawdown</th><th class="num">Avg hold</th></tr></thead><tbody>' +
        j.rows.map(function (r) {
          var cur = r.candle === S.params.candle && r.fill_mode === S.params.fill_mode;
          return "<tr" + (cur ? ' class="current"' : "") + "><td>" + CHOICE_TEXT[r.candle] + (cur ? '<span class="badge">In use</span>' : "") + "</td><td>" + CHOICE_TEXT[r.fill_mode] + (r.fill_mode === "same_close" ? '<span class="badge warn">Optimistic</span>' : "") + '</td><td class="num">' + r.trades + '</td><td class="num">' + r.win_rate.toFixed(1) + '%</td><td class="num ' + cls(r.net_pnl) + '">' + rs(r.net_pnl) + '</td><td class="num">' + rs(r.gross_pnl) + '</td><td class="num">' + pf(r.profit_factor) + '</td><td class="num">' + pf(r.payoff_ratio) + '</td><td class="num">' + rsSigned(r.expectancy) + '</td><td class="num">' + rs(-r.max_dd) + " (" + r.max_dd_pct.toFixed(1) + '%)</td><td class="num">' + r.avg_hold_days + " d</td></tr>";
        }).join("") + "</tbody></table>";
    }).catch(function (e) { box.innerHTML = '<div class="empty"><strong>Comparison failed</strong>' + esc(e.message) + "</div>"; });
    loadStops();
    loadSells();
  }
  function loadSells() {
    var box = $("#compareSells");
    box.innerHTML = '<div class="empty"><span class="spinner"></span>Running sell-rule variants…</div>';
    api("/api/compare", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ params: S.params, mode: "sell" }) }).then(function (j) {
      var pf = function (v) { return v === null || v === undefined ? "–" : v.toFixed(2); };
      var cur = function (r) {
        if (!S.params.profit_exit) return !r.profit_exit;
        return r.profit_exit && r.profit_reds === S.params.profit_reds && r.below_pct === S.params.profit_below_ema_pct;
      };
      box.innerHTML = '<table class="grid"><thead><tr><th>Sell rule</th><th class="num">Trades</th><th class="num">Win rate</th><th class="num">Total profit</th><th class="num">Total loss</th><th class="num">Net P&amp;L</th><th class="num">XIRR</th><th class="num">Profit factor</th><th class="num">Avg hold</th></tr></thead><tbody>' +
        j.rows.map(function (r) {
          return "<tr" + (cur(r) ? ' class="current"' : "") + "><td>" + esc(r.label) + (cur(r) ? '<span class="badge">In use</span>' : "") + '</td><td class="num">' + r.trades + '</td><td class="num">' + r.win_rate.toFixed(1) + '%</td><td class="num gain">' + rs(r.profit_total) + '</td><td class="num loss">' + rs(r.loss_total) + '</td><td class="num ' + cls(r.net_pnl) + '">' + rs(r.net_pnl) + '</td><td class="num ' + cls(r.xirr) + '">' + (r.xirr === null ? "–" : (r.xirr > 0 ? "+" : "") + r.xirr.toFixed(1) + "%") + '</td><td class="num">' + pf(r.profit_factor) + '</td><td class="num">' + r.avg_hold_days + " d</td></tr>";
        }).join("") + "</tbody></table>";
    }).catch(function (e) { box.innerHTML = '<div class="empty"><strong>Comparison failed</strong>' + esc(e.message) + "</div>"; });
  }
  function loadStops() {
    var box = $("#compareStops");
    box.innerHTML = '<div class="empty"><span class="spinner"></span>Running stop-loss variants…</div>';
    api("/api/compare", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ params: S.params, mode: "stop" }) }).then(function (j) {
      var pf = function (v) { return v === null ? "–" : v.toFixed(2); };
      box.innerHTML = '<table class="grid"><thead><tr><th>Stop-loss</th><th class="num">Trades</th><th class="num">Stopped out</th><th class="num">Win rate</th><th class="num">Net P&amp;L</th><th class="num">Profit factor</th><th class="num">Expectancy</th><th class="num">Max drawdown</th><th class="num">Avg hold</th></tr></thead><tbody>' +
        j.rows.map(function (r) {
          var cur = r.stop_pct === null ? S.params.stop_type === "none" : (S.params.stop_type === "pct" && r.stop_pct === S.params.stop_pct);
          return "<tr" + (cur ? ' class="current"' : "") + "><td>" + (r.stop_pct === null ? "No stop" : r.stop_pct + "%") + (cur ? '<span class="badge">In use</span>' : "") + '</td><td class="num">' + r.trades + '</td><td class="num">' + r.stopped + " (" + r.stopped_pct + '%)</td><td class="num">' + r.win_rate.toFixed(1) + '%</td><td class="num ' + cls(r.net_pnl) + '">' + rs(r.net_pnl) + '</td><td class="num">' + pf(r.profit_factor) + '</td><td class="num">' + rsSigned(r.expectancy) + '</td><td class="num">' + rs(-r.max_dd) + " (" + r.max_dd_pct.toFixed(1) + '%)</td><td class="num">' + r.avg_hold_days + " d</td></tr>";
        }).join("") + "</tbody></table>";
    }).catch(function (e) { box.innerHTML = '<div class="empty"><strong>Comparison failed</strong>' + esc(e.message) + "</div>"; });
  }

  /* ---------- rules tab ---------- */
  function renderRules() {
    var p = S.params, c = (S.meta && S.meta.costs) || {};
    var li = function (a) { return a.map(function (x) { return "<li>" + x + "</li>"; }).join(""); };
    $("#panel-rules").innerHTML =
      "<h2>The strategy</h2><ul>" + li([
        "<b>Buy</b> when a day's close finishes above the " + p.ema_len + " EMA after the previous close was at or below it" + (p.require_green ? ", and that same candle is green" : "") + ". It fires once per cross. The order is taken at the next day's open (default).",
        "<b>Stop-loss:</b> " + (p.stop_type === "pct" ? p.stop_pct + "% below the entry price" : p.stop_type === "atr" ? p.stop_atr + " × ATR(14) below the entry price" : "none") + ". It is checked every day from the entry day on; if the day's low touches it, you are out at the stop, or at the open if the stock gapped below it.",
        (p.profit_exit
          ? "<b>Sell</b> (at the next " + barWord(p) + "'s open) once " + p.red_count + " red candles in a row have formed: if the trade is NOT in profit (the close is at or below your buy price) sell straight away; if it IS in profit, keep holding until " + p.profit_reds + " red candles in a row" + (p.profit_below_ema_pct > 0 ? " OR a close more than " + p.profit_below_ema_pct + "% below the " + p.ema_len + " EMA, whichever comes first" : "") + ". A trade that slips into loss during the streak is sold at once. A green candle ends the streak. A stop-loss, if set, can end the trade first."
          : "<b>Sell</b> when the " + ordinal(p.red_count) + " red candle in a row forms (next " + barWord(p) + "'s open), unless the stop-loss got you out first. It does not fire again on the next red."),
        "<b>Red candle</b> means Heikin Ashi (HA close below HA open) or regular (close below open), as chosen in Settings. A doji, where the two are equal, is not red.",
        "Long only, one position per stock, delivery trades (held overnight).",
        "<b>Time frame:</b> " + (p.timeframe === "daily" ? "daily bars." : p.timeframe + " bars built from the daily data. Each bar is labelled by its last trading day; a fill at the next bar's open happens on that bar's first trading day. A bar still forming is ignored. A stop-loss inside a bar is dated to that bar's last day because the day it touched is unknown.")]) +
      "</ul><h2>Choices made where the rules could be read two ways</h2><ul>" + li([
        "<b>Which bar triggers and which fills:</b> signals are read on a finished daily bar. With 'Next day's open' the order fills at the open of the following day, so nothing is known in advance. 'Same day's close' fills at the signal bar's close and is optimistic.",
        "<b>Exit and a fresh cross on the same day:</b> by default the exit is taken and the buy is ignored. Turn the setting off to exit and re-enter at the same price.",
        "<b>Buy while already in a trade, sell while flat:</b> ignored.",
        "<b>Gaps:</b> a stop-loss that is gapped through fills at the open, not at the stop price.",
        "<b>Signal on the very last day of data:</b> it cannot be filled yet, so it is listed as pending and is not counted as a trade.",
        "<b>Position still open at the end:</b> shown as open, valued at the last close, and charged estimated selling costs. It is left out of win rate and the other closed-trade figures.",
        "<b>Warm-up:</b> the first " + p.warmup + " " + p.timeframe + " bars of each stock never produce signals, so the averages settle first.",
        "<b>Splits, bonuses and dividends:</b> prices are adjusted (Yahoo's adjusted close is used to rescale open, high, low and close). Volume is not adjusted.",
        "<b>Market holidays and missing days:</b> there are no candles for them, so they are simply skipped. Nothing is filled in.",
        "<b>Circuit-limit days:</b> treated like any other day. A fill at the open or close is assumed possible, which may not hold when a stock is locked at its limit.",
        "<b>Too little history or a failed download:</b> the stock is left out and listed under 'Not tested'.",
        "<b>Order too small:</b> if the rupee amount cannot buy one share, the signal is skipped and noted.",
        "<b>Whipsaw:</b> a losing trade that ended within " + p.whipsaw_bars + " trading days of entry."]) +
      "</ul><h2>Metrics</h2><ul>" + li([
        "<b>Win rate, net and gross P&amp;L, profit factor, payoff ratio, expectancy:</b> closed trades only, net of costs. Profit factor is total profit divided by total loss; payoff ratio is the average win divided by the average loss.",
        "<b>Max drawdown:</b> the largest fall from a peak of the equity curve, in rupees and as a percent of that peak. The two maxima are measured separately.",
        "<b>Time in market:</b> days held across all trades divided by (stocks tested × trading days in the range)."]) +
      "</ul><h2>Costs used</h2><p class='hint'>Delivery trades. Checked against Groww's pricing pages on 19 Dec 2026. Rates change: edit them in costs.py and confirm on your contract notes.</p>" +
      '<div class="table-scroll"><table class="grid"><tbody>' + [
        ["Brokerage", "Lower of ₹" + p.brokerage_flat + " and " + p.brokerage_pct + "% per order, at least ₹" + (c.brokerage_min || 2)],
        ["Securities transaction tax", (c.stt_pct || 0.1) + "% on buy and sell"], ["Exchange transaction charge (NSE)", (c.exch_pct || 0) + "% on buy and sell"],
        ["SEBI turnover fee", (c.sebi_pct || 0) + "% on buy and sell"], ["Investor protection fund (NSE)", (c.ipft_pct || 0) + "% on buy and sell"],
        ["Stamp duty", (c.stamp_buy_pct || 0) + "% on buy only"], ["Depository charges", "₹" + ((c.dp_depository || 0) + (c.dp_broker || 0)).toFixed(2) + " per sale (none under ₹" + (c.dp_min_sell_value || 100) + ")"],
        ["GST", (c.gst_pct || 18) + "% on brokerage, exchange, SEBI, investor protection and depository charges"],
        ["Slippage", p.slip_pct + "% of price per side plus " + p.slip_paise + " paise; buys round up and sells round down to the ₹0.05 tick"]
      ].map(function (r) { return "<tr><td>" + r[0] + "</td><td>" + r[1] + "</td></tr>"; }).join("") + "</tbody></table></div>";
  }

  /* ---------- notes (not tested / pending) ---------- */
  function renderNotes() {
    var r = S.run, a = $("#btnNotTested"), b = $("#btnPending");
    var miss = r.missing || [], pend = r.pending || [];
    a.hidden = !miss.length; a.textContent = "Not tested (" + miss.length + ")";
    b.hidden = !pend.length; b.textContent = "Pending signals (" + pend.length + ")";
  }
  function dialog(title, html) {
    $("#dlgTitle").textContent = title; $("#dlgContent").innerHTML = html;
    var d = $("#dlg"); if (d.showModal) d.showModal(); else d.setAttribute("open", "");
  }

  /* ---------- settings drawer ---------- */
  function buildForm() {
    var f = $("#settingsForm"), spec = S.meta.spec, html = "";
    GROUPS.forEach(function (g) {
      html += "<fieldset><legend>" + g[0] + "</legend>";
      g[1].forEach(function (k) {
        var s = spec[k], lab = LABELS[k] || [k, ""], v = S.params[k], inp;
        if (s.kind === "bool") inp = '<input type="checkbox" name="' + k + '"' + (v ? " checked" : "") + ">";
        else if (s.kind === "choice") inp = '<select name="' + k + '">' + s.choices.map(function (c) { return '<option value="' + c + '"' + (c === v ? " selected" : "") + ">" + (CHOICE_TEXT[c] || c) + "</option>"; }).join("") + "</select>";
        else if (s.kind === "date") inp = '<input type="date" name="' + k + '" value="' + esc(v || "") + '">';
        else inp = '<input type="number" name="' + k + '" value="' + esc(v) + '" step="' + (s.kind === "int" ? "1" : "any") + '"' + (s.min !== null ? ' min="' + s.min + '"' : "") + (s.max !== null ? ' max="' + s.max + '"' : "") + ">";
        html += '<label class="field" data-k="' + k + '"><span>' + lab[0] + "</span>" + inp + (lab[1] ? "<small>" + lab[1] + "</small>" : "") + "</label>";
      });
      html += "</fieldset>";
    });
    f.innerHTML = html;
  }
  function readForm() {
    var out = {}, bad = [];
    $$("#settingsForm .field").forEach(function (row) { row.classList.remove("bad"); });
    $$("#settingsForm [name]").forEach(function (el) {
      var k = el.name, s = S.meta.spec[k];
      if (el.type === "checkbox") out[k] = el.checked;
      else if (s.kind === "int" || s.kind === "float") {
        var n = Number(el.value);
        if (el.value === "" || isNaN(n) || (s.min !== null && n < s.min) || (s.max !== null && n > s.max)) bad.push(k); else out[k] = s.kind === "int" ? Math.round(n) : n;
      } else out[k] = el.value;
    });
    if (bad.length) {
      bad.forEach(function (k) { $('#settingsForm [data-k="' + k + '"]').classList.add("bad"); });
      var first = bad[0], sp = S.meta.spec[first];
      throw new Error("Check " + (LABELS[first] ? LABELS[first][0].toLowerCase() : first) + ": it must be a number" + (sp.min !== null ? " from " + sp.min : "") + (sp.max !== null ? " to " + sp.max : "") + ".");
    }
    return out;
  }
  function openDrawer() { buildForm(); $("#drawer").classList.add("open"); $("#drawer").setAttribute("aria-hidden", "false"); $("#scrim").hidden = false; var f = $("#settingsForm [name]"); if (f) f.focus(); }
  function closeDrawer() { $("#drawer").classList.remove("open"); $("#drawer").setAttribute("aria-hidden", "true"); $("#scrim").hidden = true; $("#btnSettings").focus(); }
  function applyForm() {
    try { S.params = Object.assign({}, S.params, readForm()); } catch (e) { showBanner(e.message, "error"); return; }
    saveParams(); syncFilterBarFromParams(); closeDrawer(); runBacktest();
  }

  /* ---------- data status / update ---------- */
  function renderDataChip() {
    var m = S.meta, chip = $("#dataChip");
    if (!m.n_ok) { chip.textContent = "No price data yet"; chip.className = "chip warn"; return; }
    chip.className = "chip" + (m.n_error ? " warn" : "");
    chip.textContent = "Data to " + dmy(m.last_data_date) + " · " + m.n_ok + " stocks" + (m.n_error ? " · " + m.n_error + " failed" : "");
  }
  function startUpdate() {
    api("/api/update", { method: "POST" }).then(function () { showBanner("Downloading prices…", "info"); pollUpdate(); })
      .catch(function (e) { showBanner(e.message, "error"); });
  }
  function pollUpdate() {
    clearTimeout(S.pollTimer);
    api("/api/update/status").then(function (s) {
      if (s.running) {
        showBanner("Downloading prices… " + s.done + " of " + (s.total || "?") + (s.current ? " (" + s.current + ")" : ""), "info");
        S.pollTimer = setTimeout(pollUpdate, 1200);
      } else {
        showBanner(s.message + (s.errors && s.errors.length ? ". Failed: " + s.errors.slice(0, 6).map(function (e) { return e.symbol; }).join(", ") + (s.errors.length > 6 ? "…" : "") : ""), "info");
        loadMeta().then(function () { if (S.meta.n_ok) runBacktest(); });
      }
    }).catch(function (e) { showBanner(e.message, "error"); });
  }

  /* ---------- misc wiring ---------- */
  function clearFilters() {
    ["#fSymbol", "#fOutcome", "#fReason", "#fCross", "#fFrom", "#fTo", "#fMinDays", "#fMaxDays"].forEach(function (id) { $(id).value = ""; });
    applyFilters(true);
  }
  function showTab(name) {
    $$("[role=tab]").forEach(function (b) { var on = b.dataset.tab === name; b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
    ["trades", "equity", "xirr", "compare", "rules"].forEach(function (n) { $("#panel-" + n).hidden = n !== name; });
    if (name === "compare" && S.run) loadCompare();
    if (name === "equity") { renderEquityTab(); }
    if (name === "xirr") renderXirr();
    if (name === "trades" && S.chartData) drawChart();
  }
  function loadMeta() {
    return api("/api/meta").then(function (m) { S.meta = m; renderDataChip(); });
  }
  function noDataState() {
    $("#tradeList").innerHTML = '<li class="empty"><strong>No price data yet</strong>Press <b>Update data</b> to download daily prices for your stocks, or run <code>python -m ema_backtester update</code>.<br><button class="btn primary" type="button" id="emptyUpdate">Update data</button></li>';
    $("#listCount").textContent = "–"; renderDetailEmpty();
    var b = $("#emptyUpdate"); if (b) b.addEventListener("click", startUpdate);
  }

  function wire() {
    $("#btnRun").addEventListener("click", function () { runBacktest(); });
    $("#btnApply").addEventListener("click", applyForm);
    $("#btnSettings").addEventListener("click", openDrawer);
    $("#btnCloseDrawer").addEventListener("click", closeDrawer);
    $("#scrim").addEventListener("click", closeDrawer);
    $("#btnReset").addEventListener("click", function () { S.params = Object.assign({}, S.meta.defaults); buildForm(); });
    $("#btnUpdate").addEventListener("click", startUpdate);
    $("#btnTheme").addEventListener("click", function () { setTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"); });
    $("#btnClear").addEventListener("click", clearFilters);
    $("#fTimeframe").addEventListener("change", function (e) {
      S.params.timeframe = e.target.value; S.params.warmup = TF_WARM[e.target.value];
      if (e.target.value !== "daily" && S.params.stop_type === "pct" && S.params.stop_pct <= 3) showBanner("A " + S.params.stop_pct + "% stop on " + e.target.value + " bars is very tight: a single bar usually moves more than that. Widen it in Settings (for example 8% weekly, 15% monthly).", "info");
      saveParams(); runBacktest();
    });
    $("#fCandle").addEventListener("change", function (e) { S.params.candle = e.target.value; saveParams(); runBacktest(); });
    $("#fFill").addEventListener("change", function (e) { S.params.fill_mode = e.target.value; saveParams(); runBacktest(); });
    ["#fSymbol", "#fOutcome", "#fReason", "#fCross", "#fFrom", "#fTo", "#fMinDays", "#fMaxDays"].forEach(function (id) {
      $(id).addEventListener("change", function () { applyFilters(true); });
      $(id).addEventListener("input", function () { if (id.indexOf("Days") > 0) applyFilters(true); });
    });
    $("#tradeList").addEventListener("click", function (e) { var li = e.target.closest("li[data-id]"); if (li) { select(Number(li.dataset.id), false); $("#tradeList").focus(); } });
    $$("[role=tab]").forEach(function (b) { b.addEventListener("click", function () { showTab(b.dataset.tab); }); });
    $("#segHA").addEventListener("click", function () { S.mode = "ha"; drawChart(); });
    $("#segReg").addEventListener("click", function () { S.mode = "regular"; drawChart(); });
    $("#symTable thead").addEventListener("click", function (e) {
      var th = e.target.closest("th"); if (!th) return; var k = th.dataset.sort;
      S.sort = { key: k, dir: S.sort.key === k ? -S.sort.dir : (k === "symbol" ? 1 : -1) }; renderSymTable();
    });
    $("#symTable tbody").addEventListener("click", function (e) {
      var tr = e.target.closest("tr[data-symbol]"); if (!tr) return;
      $("#fSymbol").value = tr.dataset.symbol; showTab("trades"); applyFilters(false);
    });
    $("#btnNotTested").addEventListener("click", function () {
      dialog("Stocks not tested", "<ul>" + S.run.missing.map(function (m) { return "<li><b>" + esc(m.symbol) + "</b>: " + esc(m.reason) + "</li>"; }).join("") + "</ul><p class='hint'>Fix the ticker in symbol_map.csv or press Update data to retry.</p>");
    });
    $("#btnPending").addEventListener("click", function () {
      dialog("Signals on the latest day", "<p class='hint'>These formed on the last candle in the database. With next-day-open fills they cannot be filled yet, so they are not counted as trades.</p><ul>" + S.run.pending.map(function (x) { return "<li><b>" + x.side + "</b> " + esc(x.symbol) + " on " + dmy(x.signal_date) + "</li>"; }).join("") + "</ul>");
    });
    $("#dlgClose").addEventListener("click", function () { var d = $("#dlg"); if (d.close) d.close(); else d.removeAttribute("open"); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && $("#drawer").classList.contains("open")) { closeDrawer(); return; }
      var tag = (e.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "select" || tag === "textarea" || $("#panel-trades").hidden) return;
      if (e.key === "ArrowDown") { e.preventDefault(); move(1); } else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
    });
  }

  function init() {
    var theme = "dark"; try { theme = LS.getItem("ema_theme") || "dark"; } catch (e) {}
    document.documentElement.setAttribute("data-theme", theme);
    wire();
    loadMeta().then(function () {
      loadParams(); syncFilterBarFromParams(); renderRules();
      if (!S.meta.n_ok) { noDataState(); return; }
      runBacktest();
    }).catch(function (e) {
      showBanner("Could not reach the server: " + e.message, "error", init);
      $("#dataChip").textContent = "Offline";
    });
  }
  window.__EMA = { S: S, init: init, select: select, kpiStats: kpiStats, passes: passes, xirrOf: xirrOf };   // exposed for tests
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
