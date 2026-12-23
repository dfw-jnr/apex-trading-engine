// Page check: opens APEX in a headless Edge/Chrome and goes through every look, every chart layout and every
// candle size, at PC and phone size, plus switching market, indicators, colours and the camera picture.
// It fails on any page error, any chart that ends up with no size or no candles, or a camera picture that fails.
//
// Run it ONLY against a test copy with no broker (never the live APEX), for example:
//   node tools/pagecheck.mjs http://127.0.0.1:8011/
// Optional: BROWSER=<path to msedge.exe or chrome.exe>, SHOTS=<folder> to save a picture of each step.
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const URL_ = process.argv[2] || "http://127.0.0.1:8011/";
const SHOTS = process.env.SHOTS || "";
const PORT = 9300 + Math.floor(Math.random() * 500);
const candidates = [
  process.env.BROWSER,
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "/usr/bin/chromium", "/usr/bin/google-chrome", "/opt/pw-browsers/chromium",
].filter(Boolean);
const browser = candidates.find((p) => existsSync(p));
if (!browser) { console.error("No Edge or Chrome found: set BROWSER=<path>"); process.exit(2); }
if (/:8000\b/.test(URL_)) { console.error("Refusing to test the live APEX (port 8000). Use a test copy."); process.exit(2); }
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const sleep = (t) => new Promise((r) => setTimeout(r, t));
const proc = spawn(browser, ["--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox", `--remote-debugging-port=${PORT}`,
  `--user-data-dir=${mkdtempSync(join(tmpdir(), "apex-pagecheck-"))}`, "about:blank"]);
const problems = [];
let step = "start";
const fail = (what) => { problems.push(`${step}: ${what}`); console.log(`  ✗ ${what}`); };

try {
  let target;
  for (let i = 0; i < 50 && !target; i++) {
    await sleep(300);
    try { target = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find((x) => x.type === "page"); } catch { /* not up yet */ }
  }
  if (!target) throw new Error("the browser didn't start");
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  let n = 0;
  const waiting = new Map();
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id) waiting.get(d.id)?.(d.result ?? d.error);
    if (d.method === "Runtime.exceptionThrown") fail(`page error: ${(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text || "").split("\n")[0]}`);
    if (d.method === "Runtime.consoleAPICalled" && d.params.type === "error") {
      const text = d.params.args.map((a) => a.value ?? a.description).join(" ");
      if (!/catcher test|Failed to load resource/i.test(text)) fail(`console error: ${text.slice(0, 160)}`);
    }
  };
  const cmd = (method, params = {}) => new Promise((r) => { waiting.set(++n, r); ws.send(JSON.stringify({ id: n, method, params })); });
  const ev = async (expression) => {
    const r = await cmd("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) { fail(`check script failed: ${r.exceptionDetails.exception?.description?.split("\n")[0]}`); return null; }
    return r.result?.value;
  };
  const shot = async (name) => {
    if (!SHOTS) return;
    const r = await cmd("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(SHOTS, `${name}.png`), Buffer.from(r.data, "base64"));
  };
  await cmd("Runtime.enable");
  await cmd("Page.enable");
  let preset = null;

  // every chart on the screen must have a size and candles drawn
  const checkCharts = async (want) => {
    const s = await ev(`(() => {
      const cells = [...document.querySelectorAll('#chart, .pane-light .pane-chart')].filter((e) => e.offsetParent !== null);
      return cells.map((e) => ({ w: e.clientWidth, h: e.clientHeight, canvas: !!e.querySelector('canvas'),
        note: e.parentElement.querySelector('.pane-note')?.textContent || '' }));
    })()`);
    if (!s) return;
    if (want && s.length < want) fail(`expected ${want} charts, found ${s.length}`);
    s.forEach((c, i) => {
      if (c.w < 80 || c.h < 80) fail(`chart ${i + 1} has no room (${c.w}×${c.h})`);
      if (!c.canvas) fail(`chart ${i + 1} has nothing drawn`);
    });
    const blank = await ev(`(() => {
      const out = [];
      for (const e of [...document.querySelectorAll('#chart, .pane-light .pane-chart')].filter((e) => e.offsetParent !== null)) {
        const cv = [...e.querySelectorAll('canvas')].sort((a, b) => b.width * b.height - a.width * a.height)[0];
        if (!cv) { out.push(true); continue; }
        const g = cv.getContext('2d'); if (!g) { out.push(false); continue; }
        const d = g.getImageData(0, 0, cv.width, cv.height).data, seen = new Set();
        for (let i = 0; i < d.length && seen.size < 4; i += 4 * 997) seen.add(d[i] + ',' + d[i + 1] + ',' + d[i + 2]);
        out.push(seen.size < 2);
      }
      return out;
    })()`);
    (blank || []).forEach((b, i) => { if (b) fail(`chart ${i + 1} looks empty`); });
    return s.length;
  };

  const LOOKS = [
    { theme: "dark", up: null, down: null, accent: null, candles: null },
    { theme: "light", up: null, down: null, accent: null, candles: null },
    { theme: "minimal", up: null, down: null, accent: null, candles: "classic" },
  ];
  const LAYOUTS = [["1", 1], ["2h", 2], ["2v", 2], ["3", 3], ["4", 4], ["4c", 4]];
  const IND = ["volume", "ema20", "smc_bos", "smc_liq", "smc_fvg", "smc_ob"];

  for (const size of ["pc", "phone"]) {
    await cmd("Emulation.setDeviceMetricsOverride", size === "pc"
      ? { width: 1440, height: 860, deviceScaleFactor: 1, mobile: false }
      : { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
    for (const look of LOOKS) {
      for (const [layout, count] of size === "pc" ? LAYOUTS : [["3", 1]]) {
        step = `${size} · ${look.theme} · layout ${layout}`;
        console.log(step);
        // set the look and layout before the page's own code runs, so nothing it saves can race the test
        if (preset) await cmd("Page.removeScriptToEvaluateOnNewDocument", { identifier: preset });
        preset = (await cmd("Page.addScriptToEvaluateOnNewDocument", { source: `try {
          localStorage.setItem('apex-look', ${JSON.stringify(JSON.stringify(look))});
          localStorage.setItem('apex-panes', JSON.stringify({ layout: '${layout}', active: 0, max: false, cross: true, tf: false, list: [] }));
          localStorage.setItem('apex-indicators', ${JSON.stringify(JSON.stringify(IND))}); localStorage.setItem('apex-symbol', 'XAUUSD');
        } catch {}` })).identifier;
        await cmd("Page.navigate", { url: URL_ });
        await sleep(layout === "1" ? 7000 : 9000);
        await ev(`document.querySelector('.panel-close')?.click(); true`);
        await sleep(600);
        await checkCharts(count);
        const marks = await ev(`document.querySelectorAll('.apex-mark').length`);
        if (!marks) fail("APEX mark missing");
        await shot(`${size}-${look.theme}-${layout}`);
      }
    }
  }

  // candle sizes, markets, indicators, colours and the camera picture (PC, Minimal look, 1 big + 2 small)
  await cmd("Emulation.setDeviceMetricsOverride", { width: 1440, height: 860, deviceScaleFactor: 2, mobile: false });
  step = "candle sizes";
  console.log(step);
  for (const tf of ["5", "15", "30", "60", "240"]) {
    await ev(`document.querySelector('#tf button[data-tf="${tf}"]').click(); true`);
    await sleep(2500);
    await checkCharts(3);
  }
  step = "markets";
  console.log(step);
  const markets = (await ev(`[...document.getElementById('symbol').options].map((o) => o.value)`)) || [];
  for (const m of markets.slice(0, 8)) {
    await ev(`{ const s = document.getElementById('symbol'); s.value = ${JSON.stringify(m)}; s.dispatchEvent(new Event('change')); true }`);
    await sleep(2500);
    await checkCharts(3);
  }
  step = "indicators and colours";
  console.log(step);
  await ev(`document.getElementById('ind-btn')?.click(); true`);
  await sleep(600);
  await ev(`(() => { for (const b of document.querySelectorAll('.ind-menu input[data-ind]')) b.click(); return true; })()`);
  await sleep(1500);
  await ev(`(() => { for (const b of document.querySelectorAll('.ind-menu input[data-ind]')) b.click(); return true; })()`);
  await ev(`(() => { const c = document.querySelector('.ind-colors input[type=color]'); if (c) { c.value = '#ff8800'; c.dispatchEvent(new Event('input', { bubbles: true })); c.dispatchEvent(new Event('change', { bubbles: true })); } return true; })()`);
  await sleep(1200);
  await ev(`document.body.click(); true`);
  await checkCharts(3);
  step = "camera picture";
  console.log(step);
  await ev(`HTMLAnchorElement.prototype.click = function () { window.__pic = this.href || ''; }; true`);
  await ev(`document.querySelector('[data-cb=shot]')?.click(); true`);
  await sleep(3000);
  const pic = await ev(`(window.__pic || '').length`);
  if (!(pic > 5000)) fail(`the camera picture didn't come out (${pic} bytes)`);
  step = "after a reload";
  if (preset) await cmd("Page.removeScriptToEvaluateOnNewDocument", { identifier: preset });
  console.log(step);
  await cmd("Page.reload", { ignoreCache: true });
  await sleep(9000);
  await checkCharts(3);
  await shot("after-reload");
} catch (e) {
  problems.push(`${step}: the check itself broke: ${e.message || e}`);
} finally {
  proc.kill();
}
console.log(problems.length ? `\nFAILED: ${problems.length} problem(s)\n${[...new Set(problems)].join("\n")}` : "\nAll page checks passed.");
process.exit(problems.length ? 1 : 0);
