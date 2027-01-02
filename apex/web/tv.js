// TradingView's own chart, in place of APEX's, for looking around with their tools. It is their free widget
// (https://www.tradingview.com/widget/advanced-chart/): their prices, not the broker's, and nothing drawn in
// it is saved in APEX. Loaded only when the button is pressed.

const MAP = {
  XAUUSD: "OANDA:XAUUSD", XAGUSD: "OANDA:XAGUSD", XPTUSD: "OANDA:XPTUSD",
  EURUSD: "OANDA:EURUSD", GBPUSD: "OANDA:GBPUSD", USDJPY: "OANDA:USDJPY", USDCHF: "OANDA:USDCHF", AUDUSD: "OANDA:AUDUSD",
  USDCAD: "OANDA:USDCAD", NZDUSD: "OANDA:NZDUSD", EURGBP: "OANDA:EURGBP", EURJPY: "OANDA:EURJPY", GBPJPY: "OANDA:GBPJPY",
  AUDJPY: "OANDA:AUDJPY", EURCHF: "OANDA:EURCHF",
  USOIL: "TVC:USOIL", UKOIL: "TVC:UKOIL", NATGAS: "OANDA:NATGASUSD", COPPER: "OANDA:XCUUSD",
  US30: "OANDA:US30USD", NAS100: "OANDA:NAS100USD", SPX500: "OANDA:SPX500USD", GER40: "OANDA:DE30EUR", DXY: "TVC:DXY",
  BTCUSD: "BITSTAMP:BTCUSD", ETHUSD: "BITSTAMP:ETHUSD", SOLUSD: "COINBASE:SOLUSD", XRPUSD: "BITSTAMP:XRPUSD",
  BNBUSD: "BINANCE:BNBUSDT", DOGEUSD: "BINANCE:DOGEUSDT", ADAUSD: "COINBASE:ADAUSD", LTCUSD: "BITSTAMP:LTCUSD",
  AAPL: "NASDAQ:AAPL", MSFT: "NASDAQ:MSFT", NVDA: "NASDAQ:NVDA", TSLA: "NASDAQ:TSLA", AMZN: "NASDAQ:AMZN", GOOGL: "NASDAQ:GOOGL",
  META: "NASDAQ:META", NFLX: "NASDAQ:NFLX", AMD: "NASDAQ:AMD", INTC: "NASDAQ:INTC", JPM: "NYSE:JPM", DIS: "NYSE:DIS",
};
const tvSymbol = (s) => MAP[String(s).replace(/^DEMO:/, "")] || null;

let box = null, script = null, shownFor = "";
const loadScript = () => (script ??= new Promise((ok, no) => {
  const s = Object.assign(document.createElement("script"), { src: "https://s3.tradingview.com/tv.js", async: true });
  s.onload = ok; s.onerror = () => { script = null; no(new Error("TradingView didn't load. Check the internet connection.")); };
  document.head.append(s);
}));

export function isOpen() { return !!box && !box.classList.contains("hidden"); }

export async function toggle(A, button) {
  const wrap = document.querySelector(".chart-wrap");
  if (!box) {
    box = document.createElement("div");
    box.className = "tv-box hidden";
    box.innerHTML = `<div class="tv-note">TradingView's prices, not your broker's. Drawings here aren't saved to APEX.</div><div class="tv-frame" id="tv-frame"></div>
      <div class="tv-credit"><a href="https://www.tradingview.com/" rel="noopener nofollow" target="_blank">Chart by TradingView</a></div>`;
    wrap.append(box);
    document.getElementById("symbol").addEventListener("change", () => isOpen() && show(A));
    document.getElementById("tf").addEventListener("click", (e) => { if (e.target.closest("button") && isOpen()) setTimeout(() => show(A), 0); });
    new MutationObserver(() => isOpen() && show(A)).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }
  const open = !isOpen();
  box.classList.toggle("hidden", !open);
  wrap.classList.toggle("tv-on", open);
  button.classList.toggle("on", open);
  button.setAttribute("aria-pressed", String(open));
  if (open) await show(A);
}

async function show(A) {
  const sym = A.state.symbol, tf = A.state.displayMin, theme = document.documentElement.dataset.theme === "light" ? "light" : "dark";
  const key = `${sym}|${tf}|${theme}`, frame = box.querySelector("#tv-frame");
  if (key === shownFor && frame.firstChild) return;
  shownFor = key;
  const t = tvSymbol(sym);
  if (!t) { frame.innerHTML = `<p class="tv-none">${A.escapeHtml(String(sym).replace(/^DEMO:/, ""))} isn't on TradingView (it's your broker's own market). Pick another market, or press the TradingView button again to go back to APEX's chart.</p>`; return; }
  frame.innerHTML = `<p class="tv-none">Loading TradingView…</p>`;
  try { await loadScript(); } catch (e) { frame.innerHTML = `<p class="tv-none">${e.message}</p>`; shownFor = ""; return; }
  if (shownFor !== key) return; // changed again meanwhile
  frame.innerHTML = "";
  new window.TradingView.widget({
    container_id: "tv-frame", autosize: true, symbol: t, interval: String(tf), timezone: "Etc/UTC", theme, style: "1", locale: "en",
    hide_side_toolbar: false, allow_symbol_change: true, withdateranges: true, details: false, save_image: true,
  });
}
