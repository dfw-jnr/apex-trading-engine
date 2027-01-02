// Is APEX on the PC still answering? Every request the page makes reports here. A single slow or lost one says
// nothing; when nothing has come through for a few seconds a strip says so, with the time the prices are from,
// and APEX is asked every 3 seconds until it's back. Then everything on the page is refreshed at once.

const GRACE = 5000, EVERY = 3000;
const clock = (t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function initLink({ back }) {
  const strip = document.createElement("div");
  strip.id = "link-strip"; strip.setAttribute("role", "status"); strip.hidden = true;
  strip.innerHTML = "<i></i><span></span>";
  document.body.append(strip);
  let good = Date.now(), since = 0, down = false, timer = null, hide = null;

  function say() {
    strip.lastElementChild.textContent = navigator.onLine === false
      ? `This device is offline. Prices are from ${clock(good)}.`
      : `No answer from APEX on the PC. Prices are from ${clock(good)}. Trying again…`;
  }
  async function probe() {
    clearTimeout(timer); timer = null;
    if (!since) return;
    if (!document.hidden) {
      try {
        const r = await fetch("/api/health", { cache: "no-store", signal: AbortSignal.timeout?.(8000) });
        if ((await r.json()).status) return ok();
      } catch { /* still gone */ }
      if (!since) return; // another request got through meanwhile
      if (Date.now() - since > GRACE) {
        down = true; clearTimeout(hide); say();
        strip.hidden = false; strip.className = "";
        document.body.classList.add("cut");
      }
    }
    timer = setTimeout(probe, EVERY);
  }
  function ok() {
    good = Date.now(); since = 0;
    if (!down) return;
    down = false; clearTimeout(timer); timer = null;
    document.body.classList.remove("cut");
    strip.className = "back"; strip.lastElementChild.textContent = "Connected again";
    hide = setTimeout(() => { strip.hidden = true; }, 2200);
    back();
  }
  function fail() {
    if (document.hidden) return; // a phone in a pocket drops its requests: that's no fault
    since ||= Date.now();
    if (!timer) timer = setTimeout(probe, 1000);
  }
  const soon = () => { if (since && !document.hidden) { if (down) say(); probe(); } };
  addEventListener("online", soon);
  addEventListener("offline", () => { fail(); if (down) say(); });
  document.addEventListener("visibilitychange", soon);
  return { ok, fail, down: () => down };
}
