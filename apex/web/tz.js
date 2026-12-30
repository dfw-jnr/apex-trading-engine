// The time zone the charts and the clock show. Candles keep their own times: only what is written changes.
const KEY = "apex-tz";
const CITIES = [
  ["Pacific/Honolulu", "Honolulu"], ["America/Los_Angeles", "Los Angeles"], ["America/Chicago", "Chicago"], ["America/New_York", "New York"],
  ["America/Argentina/Buenos_Aires", "Buenos Aires"], ["America/Sao_Paulo", "Sao Paulo"], ["Atlantic/Azores", "Azores"], ["UTC", "UTC"],
  ["Africa/Accra", "Accra"], ["Europe/London", "London"], ["Africa/Lagos", "Lagos"], ["Europe/Malta", "Malta"], ["Europe/Berlin", "Berlin"],
  ["Europe/Paris", "Paris"], ["Europe/Zurich", "Zurich"], ["Europe/Athens", "Athens"], ["Africa/Cairo", "Cairo"],
  ["Africa/Johannesburg", "Johannesburg"], ["Africa/Nairobi", "Nairobi"], ["Asia/Riyadh", "Riyadh"], ["Europe/Moscow", "Moscow"],
  ["Asia/Dubai", "Dubai"], ["Asia/Karachi", "Karachi"], ["Asia/Kolkata", "Mumbai"], ["Asia/Singapore", "Singapore"],
  ["Asia/Hong_Kong", "Hong Kong"], ["Asia/Tokyo", "Tokyo"], ["Australia/Sydney", "Sydney"], ["Pacific/Auckland", "Auckland"],
];
const valid = (z) => { try { new Intl.DateTimeFormat("en", { timeZone: z }); return true; } catch { return false; } };
let zone = [localStorage.getItem(KEY), Intl.DateTimeFormat().resolvedOptions().timeZone].find((z) => z && valid(z)) || "UTC";

const readers = {}, days = {};
function measure(t, z) {
  const f = (readers[z] ??= new Intl.DateTimeFormat("en-US", { timeZone: z, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric" }));
  const p = Object.fromEntries(f.formatToParts(t * 1000).map((x) => [x.type, +x.value]));
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) / 1000 - t;
}
const kept = (t, z) => (days[`${z}|${t}`] ??= measure(t, z));
/** Seconds the zone is ahead of UTC at time t. Asked thousands of times, so it is worked out once a day,
 *  and by the quarter hour only on the two days a year the clocks change. */
export function offset(t, z = zone) {
  if (z === "UTC") return 0;
  const day = Math.floor(t / 86400) * 86400, a = kept(day, z);
  return a === kept(day + 86400, z) ? a : kept(Math.floor(t / 900) * 900, z);
}
const local = (t) => new Date((t + offset(t)) * 1000); // read with the getUTC… functions
const two = (x) => String(x).padStart(2, "0");
const month = (d) => d.toLocaleString("en-GB", { month: "short", timeZone: "UTC" });
export const hhmm = (t) => { const d = local(t); return `${two(d.getUTCHours())}:${two(d.getUTCMinutes())}`; };
/** "30 Dec 11:45" in the chosen zone. */
export function stamp(t, year = false) {
  const d = local(t);
  return `${d.getUTCDate()} ${month(d)}${year ? ` ${d.getUTCFullYear()}` : ""} ${hhmm(t)}`;
}
export const zoneTag = (t = Date.now() / 1000, z = zone) => {
  const m = Math.round(offset(t, z) / 60), a = Math.abs(m);
  return `UTC${m ? `${m > 0 ? "+" : "−"}${Math.floor(a / 60)}${a % 60 ? `:${two(a % 60)}` : ""}` : ""}`;
};

/** A chart whose time axis marks the days, hours and months of the chosen zone (the library only knows UTC). */
export function createChart(LW, el, options) {
  const Base = LW.defaultHorzScaleBehavior();
  class Zoned extends Base {
    fillWeightsForPoints(points, from) {
      // The library keeps times in its own form, so the moved time is made with its own converter.
      const own = points.length ? this.createConverterToInternalObj([{ time: points[0].originalTime }]) : null;
      const moved = points.map((p) => ({ ...p, time: own(p.originalTime + offset(p.originalTime)) }));
      super.fillWeightsForPoints(moved, from);
      for (let i = from; i < points.length; i++) points[i].timeWeight = moved[i].timeWeight;
    }
  }
  const chart = LW.createChartEx(el, new Zoned(), options);
  chart.applyOptions({
    localization: { timeFormatter: (t) => stamp(t, true) },
    timeScale: { tickMarkFormatter: (t, type) => {
      const d = local(t);
      return type === 0 ? String(d.getUTCFullYear()) : type === 1 ? month(d) : type === 2 ? String(d.getUTCDate()) : hhmm(t);
    } },
  });
  return chart;
}

/** The clock button and its menu. `leave(go)` is asked before the page draws again in another zone. */
export function initZone(button, leave) {
  const menu = document.createElement("div");
  menu.className = "tz-menu hidden";
  menu.setAttribute("role", "listbox");
  menu.setAttribute("aria-label", "Time zone");
  document.body.append(menu);
  const close = () => { menu.classList.add("hidden"); button.setAttribute("aria-expanded", "false"); };
  const open = () => {
    const now = Date.now() / 1000, list = CITIES.some(([z]) => z === zone) ? CITIES : [[zone, zone.split("/").pop().replaceAll("_", " ")], ...CITIES];
    menu.replaceChildren(...list.map(([z, name]) => ({ z, name, off: offset(now, z) })).sort((a, b) => a.off - b.off).map(({ z, name }) => {
      const b = document.createElement("button");
      b.type = "button"; b.dataset.z = z; b.setAttribute("role", "option"); b.setAttribute("aria-selected", z === zone);
      b.textContent = z === "UTC" ? "UTC" : `(${zoneTag(now, z)}) ${name}`;
      return b;
    }));
    menu.classList.remove("hidden");
    button.setAttribute("aria-expanded", "true");
    const r = button.getBoundingClientRect(), m = menu.getBoundingClientRect(), scale = m.width / menu.offsetWidth || 1;
    menu.style.left = `${Math.max(8, Math.min(r.left + r.width / 2 - m.width / 2, innerWidth - m.width - 8)) / scale}px`;
    menu.style.bottom = `${(innerHeight - r.top + 6) / scale}px`;
    menu.style.maxHeight = `${Math.min(620, Math.max(160, r.top - 20)) / scale}px`;
    const on = menu.querySelector('[aria-selected="true"]');
    on?.scrollIntoView({ block: "center" }); on?.focus({ preventScroll: true });
  };
  button.addEventListener("click", (e) => { e.stopPropagation(); if (menu.classList.contains("hidden")) open(); else close(); });
  document.addEventListener("click", (e) => { if (!menu.contains(e.target)) close(); });
  menu.addEventListener("keydown", (e) => {
    const step = { ArrowDown: "nextElementSibling", ArrowUp: "previousElementSibling" }[e.key];
    if (step) { e.preventDefault(); document.activeElement[step]?.focus(); }
    if (e.key === "Escape") { close(); button.focus(); }
  });
  menu.addEventListener("click", (e) => {
    const z = e.target.closest("[data-z]")?.dataset.z;
    if (!z) return;
    close();
    if (z === zone || !leave()) return;
    localStorage.setItem(KEY, z);
    location.reload(); // the page opens in well under a second, and every chart starts right in the new zone
  });
  return () => { const t = Math.floor(Date.now() / 1000), d = local(t), text = `${hhmm(t)}:${two(d.getUTCSeconds())}`; button.firstElementChild.textContent = text; button.lastElementChild.textContent = zoneTag(t); };
}
