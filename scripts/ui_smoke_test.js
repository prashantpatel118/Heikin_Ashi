const { JSDOM } = require("jsdom");
const BASE = "http://127.0.0.1:5055";
const sleep = ms => new Promise(r => setTimeout(r, ms));
let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log("  FAIL:", m); } else console.log("  ok:", m); };

function stubCharts(win) {
  const log = { charts: 0, removed: 0, markers: [], candles: [], lines: 0 };
  const series = (kind) => ({ setData(d) { if (kind === "candle") log.candles = d; }, setMarkers(m) { log.markers = m; } });
  win.LightweightCharts = { createChart() {
    log.charts++;
    return { addCandlestickSeries: () => series("candle"), addLineSeries: () => { log.lines++; return series("line"); },
      addAreaSeries: () => series("area"), applyOptions() {}, timeScale: () => ({ fitContent() {} }), remove() { log.removed++; } };
  } };
  return log;
}

async function boot(path = "/", fetchOverride) {
  let html = await (await fetch(BASE + path)).text();
  html = html.replace(/<script src="[^"]*lightweight-charts[^"]*"><\/script>/, "");
  const errors = [];
  let log;
  const dom = new JSDOM(html, { url: BASE + "/", runScripts: "dangerously", resources: "usable", pretendToBeVisual: true,
    beforeParse(win) {
      log = stubCharts(win);
      win.fetch = fetchOverride || ((u, o) => fetch(new URL(u, BASE), o));
      win.HTMLElement.prototype.scrollIntoView = function () {};
      win.addEventListener("error", e => errors.push(e.message));
    } });
  return { dom, win: dom.window, doc: dom.window.document, log, errors };
}
const $ = (d, s) => d.querySelector(s);
const key = (win, k) => win.document.dispatchEvent(new win.KeyboardEvent("keydown", { key: k, bubbles: true }));

(async () => {
  console.log("1) normal load with 1.5k trades");
  let { win, doc, log, errors } = await boot();
  for (let i = 0; i < 60 && !doc.querySelectorAll("#tradeList li[data-id]").length; i++) await sleep(100);
  const rows = doc.querySelectorAll("#tradeList li[data-id]");
  ok(rows.length > 1000, `trade list rendered ${rows.length} rows`);
  ok(/Data to/.test($(doc, "#dataChip").textContent), "data chip: " + $(doc, "#dataChip").textContent);
  ok(/^\d/.test($(doc, "#kTrades").textContent), "KPI trades = " + $(doc, "#kTrades").textContent);
  ok(/%/.test($(doc, "#kWin").textContent), "KPI win rate = " + $(doc, "#kWin").textContent);
  ok(doc.querySelectorAll("#kpis > div").length === 9, "KPI strip has 9 figures incl. profit, loss and XIRR");
  ok(/^₹/.test($(doc, "#kProfit").textContent) && /^−₹/.test($(doc, "#kLoss").textContent), `total profit ${$(doc, "#kProfit").textContent}, total loss ${$(doc, "#kLoss").textContent}`);
  ok(/%$/.test($(doc, "#kXirr").textContent), "KPI XIRR = " + $(doc, "#kXirr").textContent);
  { const k = win.__EMA.kpiStats(win.__EMA.S.filtered);
    ok(Math.abs(k.profit + k.loss - k.net) < 0.011, `profit ${k.profit.toFixed(2)} + loss ${k.loss.toFixed(2)} = net ${k.net.toFixed(2)}`);
    const sm = win.__EMA.S.run.summary;
    ok(Math.abs(k.profit - sm.profit_total) < 0.011 && Math.abs(k.loss - sm.loss_total) < 0.011, "page totals equal the server's totals");
    ok(Math.abs(k.xirr - win.__EMA.S.run.xirr.xirr_closed) < 0.01, `page XIRR ${k.xirr.toFixed(2)} equals server XIRR ${win.__EMA.S.run.xirr.xirr_closed}`); }
  ok(/₹/.test($(doc, "#kNet").textContent), "KPI net = " + $(doc, "#kNet").textContent);
  await sleep(500);
  ok(doc.querySelector('#tradeList li[aria-selected="true"]'), "first trade is selected");
  ok($(doc, "#meta").textContent.includes("Entry") && $(doc, "#meta").textContent.includes("Net P&L"), "metadata bar filled");
  ok($(doc, "#cost").textContent.includes("Securities transaction tax") && $(doc, "#cost").textContent.includes("GST"), "cost card filled");
  ok(log.candles.length > 10 && log.markers.length >= 4, `chart got ${log.candles.length} candles and ${log.markers.length} markers`);
  const mt = log.markers.map(m => m.text).join(" ");
  ok(/Cross/.test(mt) && /Buy/.test(mt) && /Sell|Stop|Now/.test(mt), "markers: " + mt);
  const times = log.markers.map(m => m.time); ok(times.every((t, i) => !i || times[i - 1] <= t), "markers sorted by time");
  ok(log.candles.some(c => c.borderColor) || !/R1/.test(mt), "trigger candles outlined");

  console.log("2) arrow keys");
  const first = doc.querySelector('#tradeList li[aria-selected="true"]').dataset.id;
  key(win, "ArrowDown"); await sleep(300);
  const second = doc.querySelector('#tradeList li[aria-selected="true"]').dataset.id;
  ok(second !== first, `ArrowDown moved ${first} -> ${second}`);
  key(win, "ArrowUp"); await sleep(300);
  ok(doc.querySelector('#tradeList li[aria-selected="true"]').dataset.id === first, "ArrowUp moved back");
  for (let i = 0; i < 3; i++) key(win, "ArrowUp");
  ok(doc.querySelector('#tradeList li[aria-selected="true"]').dataset.id === first, "ArrowUp stops at the top");
  ok($(doc, "#kSel").textContent !== "–", "selected-trade KPI = " + $(doc, "#kSel").textContent);

  console.log("3) filters");
  const total = rows.length;
  const fo = $(doc, "#fOutcome"); fo.value = "win"; fo.dispatchEvent(new win.Event("change"));
  await sleep(300);
  const wins = doc.querySelectorAll("#tradeList li[data-id]");
  ok(wins.length > 0 && wins.length < total, `winners only: ${wins.length} of ${total}`);
  ok([...wins].every(li => li.querySelector(".t-pnl").classList.contains("gain")), "every listed trade is a winner");
  ok($(doc, "#kWin").textContent.startsWith("100"), "win rate KPI = " + $(doc, "#kWin").textContent + " for winners-only");
  ok($(doc, "#kLoss").textContent === "₹0" && /^₹/.test($(doc, "#kProfit").textContent), "winners only: total loss is ₹0, total profit " + $(doc, "#kProfit").textContent);
  ok(/of \d+/.test($(doc, "#listCount").textContent), "list count shows 'x of y': " + $(doc, "#listCount").textContent);
  const sym = $(doc, "#fSymbol"); sym.value = sym.options[3].value; sym.dispatchEvent(new win.Event("change")); await sleep(300);
  ok([...doc.querySelectorAll("#tradeList li[data-id] .t-sym")].every(e => e.textContent.startsWith(sym.value)), "symbol filter " + sym.value);
  const cr = $(doc, "#fCross"); cr.value = "4"; cr.dispatchEvent(new win.Event("change")); await sleep(200);
  const md = $(doc, "#fMinDays"); md.value = "9999"; md.dispatchEvent(new win.Event("input")); await sleep(200);
  ok(!!doc.querySelector("#tradeList .empty"), "empty state when nothing matches");
  ok(/No trades match/.test($(doc, "#tradeList").textContent), "empty-state message");
  ok($(doc, "#meta").textContent.includes("Nothing selected"), "detail pane shows nothing-selected state");
  $(doc, "#emptyClear").click(); await sleep(400);
  ok(doc.querySelectorAll("#tradeList li[data-id]").length === total, "Clear filters restores all trades");

  console.log("4) theme, tabs, drawer");
  $(doc, "#btnTheme").click(); ok(doc.documentElement.dataset.theme === "light", "toggled to light theme");
  $(doc, "#btnTheme").click(); ok(doc.documentElement.dataset.theme === "dark", "back to dark");
  $(doc, "#tab-equity").click(); await sleep(200);
  ok(!$(doc, "#panel-equity").hidden && $(doc, "#panel-trades").hidden, "equity tab opens");
  ok(doc.querySelectorAll("#symTable tbody tr").length > 10, "by-stock table rows: " + doc.querySelectorAll("#symTable tbody tr").length);
  ok(/Max drawdown/.test($(doc, "#extraStats").textContent), "equity stats shown");
  $(doc, "#tab-compare").click();
  for (let i = 0; i < 200 && doc.querySelectorAll("#compareBody tbody tr").length !== 4; i++) await sleep(100);
  ok(doc.querySelectorAll("#compareBody tbody tr").length === 4, "compare tab shows 4 rows");
  ok(!!doc.querySelector("#compareBody tr.current"), "current variant is marked");
  for (let i = 0; i < 250 && doc.querySelectorAll("#compareStops tbody tr").length !== 6; i++) await sleep(100);
  ok(doc.querySelectorAll("#compareStops tbody tr").length === 6, "stop-loss table shows 6 rows");
  ok(/No stop/.test($(doc, "#compareStops").textContent) && !!doc.querySelector("#compareStops tr.current"), "stop table marks the 2.5% row in use");
  for (let i = 0; i < 250 && doc.querySelectorAll("#compareSells tbody tr").length !== 7; i++) await sleep(100);
  ok(doc.querySelectorAll("#compareSells tbody tr").length === 7, "sell-rule table shows 7 rows");
  ok(/Original: sell after 3 red candles/.test($(doc, "#compareSells").textContent) && /Profit-aware/.test($(doc, "#compareSells").textContent), "sell table lists the original and the profit-aware rule");
  ok(!!doc.querySelector("#compareSells tr.current") && /XIRR/.test($(doc, "#compareSells").textContent), "sell table marks the rule in use and shows XIRR");
  $(doc, "#tab-rules").click(); await sleep(100);
  ok(/that same candle is green/.test($(doc, "#panel-rules").textContent) && /2\.5% below the entry price/.test($(doc, "#panel-rules").textContent), "rules tab states the green-candle entry and the 2.5% stop");
  ok(/Splits, bonuses and dividends/.test($(doc, "#panel-rules").textContent) && /Securities transaction tax/.test($(doc, "#panel-rules").textContent), "rules tab lists assumptions and costs");
  $(doc, "#tab-trades").click();
  $(doc, "#btnSettings").click();
  ok($(doc, "#drawer").classList.contains("open") && doc.querySelectorAll("#settingsForm [name]").length >= 25, "settings drawer has " + doc.querySelectorAll("#settingsForm [name]").length + " fields");
  const ema = $(doc, '#settingsForm [name="ema_len"]'); ema.value = "0";
  $(doc, "#btnApply").click(); await sleep(100);
  ok(!$(doc, "#banner").hidden && /ema length/i.test($(doc, "#banner").textContent), "invalid field shows a plain message: " + $(doc, "#banner").textContent);
  ok($(doc, '#settingsForm [data-k="ema_len"]').classList.contains("bad"), "invalid field is highlighted");
  ema.value = "10"; $(doc, "#btnApply").click();
  for (let i = 0; i < 60 && $(doc, "#btnRun").disabled; i++) await sleep(100);
  await sleep(300);
  ok(!$(doc, "#drawer").classList.contains("open"), "drawer closed after run");
  ok(win.__EMA.S.run.params.ema_len === 10, "backtest re-ran with EMA 10");
  ok(win.__EMA.S.run.params.profit_exit === true && win.__EMA.S.run.params.profit_reds === 5 && win.__EMA.S.run.params.profit_below_ema_pct === 5, "profit-aware sell is on by default (5 reds / 5% below EMA)");
  ok(/IF it is in profit, keep holding until 5 red candles in a row OR a close more than 5% below/.test($(doc, "#panel-rules").innerHTML.replace(/<[^>]+>/g, "")) || /in profit/.test($(doc, "#panel-rules").textContent), "rules tab explains the profit-aware sell");
  ok(!!$(doc, "#fReason option[value=red_streak_profit]") && !!$(doc, "#fReason option[value=below_ema]"), "exit-reason filter offers the two new reasons");
  { const reasons = new Set(win.__EMA.S.run.trades.map(t => t.exit_reason)); ok(reasons.has("red_streak_profit") || reasons.has("below_ema") || reasons.has("red_streak"), "engine produced sell reasons: " + [...reasons].join(",")); }
  ok(/10 EMA/.test($(doc, "#why").textContent), "trade explanation uses EMA 10");
  ok(errors.length === 0, "no uncaught script errors" + (errors.length ? ": " + errors.join("; ") : ""));

  console.log("4b) time frame switch");
  const tf = $(doc, "#fTimeframe"); tf.value = "weekly"; tf.dispatchEvent(new win.Event("change"));
  for (let i = 0; i < 60 && ($(doc, "#btnRun").disabled || win.__EMA.S.run.params.timeframe !== "weekly"); i++) await sleep(100);
  await sleep(500);
  ok(win.__EMA.S.run.params.timeframe === "weekly" && win.__EMA.S.run.params.warmup === 40, "weekly run with warm-up reset to 40");
  ok(doc.querySelectorAll("#tradeList li[data-id]").length > 0, "weekly trades listed: " + doc.querySelectorAll("#tradeList li[data-id]").length);
  ok(/very tight/.test($(doc, "#banner").textContent) || win.__EMA.S.params.stop_pct > 3, "tight-stop hint shown for weekly bars");
  ok(/weekly candles/.test($(doc, "#chartCaption").textContent), "chart caption says weekly: " + $(doc, "#chartCaption").textContent);
  const wt = win.__EMA.S.run.trades[0]; ok(!!wt.entry_bar && !!wt.exit_bar, "trades carry bar labels for the chart");
  tf.value = "daily"; tf.dispatchEvent(new win.Event("change"));
  for (let i = 0; i < 60 && win.__EMA.S.run.params.timeframe !== "daily"; i++) await sleep(100);
  await sleep(400);

  console.log("4c) XIRR and profit and loss tab");
  $(doc, "#tab-xirr").click(); await sleep(300);
  ok(!$(doc, "#panel-xirr").hidden && /a year/.test($(doc, "#xirrHeadline").textContent), "XIRR headline: " + $(doc, "#xirrHeadline").textContent.slice(0, 70));
  ok(doc.querySelectorAll("#plTable tbody tr").length === 5, "profit and loss table has 5 rows");
  ok(/Gross P&L .* − slippage .* − charges .* = net P&L/.test($(doc, "#plNote").textContent), "identity line: " + $(doc, "#plNote").textContent.slice(0, 110));
  ok(doc.querySelectorAll("#xirrYears tbody tr").length >= 1 && /Average money in the market/.test($(doc, "#xirrStats").textContent), "by-year table and stats filled");
  ok(/Cross-check/.test($(doc, "#xirrNote").textContent), "XIRR cross-check note shown");
  $(doc, "#tab-trades").click(); await sleep(100);

  console.log("5) error and empty states");
  let r = await boot("/", (u, o) => String(u).includes("/api/run") ? Promise.resolve(new Response(JSON.stringify({ error: "Boom: ema_len must be at least 2" }), { status: 400 })) : fetch(new URL(u, BASE), o));
  await sleep(1200);
  ok(!r.doc.getElementById("banner").hidden && /Boom/.test(r.doc.getElementById("banner").textContent), "server error shown in banner");
  ok(!!r.doc.getElementById("bannerRetry"), "banner offers Try again");
  ok(!r.doc.getElementById("btnRun").disabled, "Run button re-enabled after error");
  r = await boot("/", (u, o) => String(u).includes("/api/meta") ? Promise.reject(new Error("fetch failed")) : fetch(new URL(u, BASE), o));
  await sleep(600);
  ok(/Could not reach the server/.test(r.doc.getElementById("banner").textContent), "offline state shown");
  r = await boot("/", (u, o) => String(u).includes("/api/meta") ? fetch(new URL(u, BASE), o).then(async x => { const j = await x.json(); j.n_ok = 0; j.n_error = 0; return new Response(JSON.stringify(j)); }) : fetch(new URL(u, BASE), o));
  await sleep(800);
  ok(/No price data yet/.test(r.doc.getElementById("tradeList").textContent), "no-data empty state with Update data action");
  r = await boot("/", (u, o) => String(u).includes("/api/run") ? fetch(new URL(u, BASE), o).then(async x => { const j = await x.json(); j.trades = []; j.summary.trades = 0; return new Response(JSON.stringify(j)); }) : fetch(new URL(u, BASE), o));
  await sleep(1500);
  ok(/No trades in this backtest/.test(r.doc.getElementById("tradeList").textContent), "zero-trade empty state");

  console.log(fails ? `\n${fails} UI CHECK(S) FAILED` : "\nall UI checks passed");
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error("CRASH", e); process.exit(2); });
