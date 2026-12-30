"""Big economic reports in plain words, and a heads-up before they hit.

Each report on the calendar gets a one-line explanation of what it is and how it usually moves the
dollar and gold. The explanation is general knowledge, not a forecast: the real move depends on how far
the number lands from what was expected.
"""

from __future__ import annotations

import pandas as pd

# keyword in the title -> (what it is, what a higher-than-expected number usually does)
PLAIN = [
    (
        "non-farm",
        "Jobs report: how many jobs the US added last month.",
        "More jobs than expected usually lifts the dollar and pushes gold down.",
    ),
    (
        "unemployment rate",
        "The share of people looking for work.",
        "A higher rate usually weakens the currency.",
    ),
    (
        "cpi",
        "Inflation: how fast prices are rising.",
        "Higher inflation than expected usually lifts the currency (rates stay high) and weighs on gold.",
    ),
    (
        "ppi",
        "Factory-gate inflation: prices producers charge.",
        "Higher than expected usually lifts the currency a little.",
    ),
    (
        "pce",
        "The Fed's favourite inflation number.",
        "Higher than expected usually lifts the dollar and weighs on gold.",
    ),
    (
        "fomc",
        "US central bank (Fed) meeting or minutes: interest rates.",
        "A tougher tone (rates higher for longer) lifts the dollar; a softer one helps gold.",
    ),
    (
        "federal funds rate",
        "The Fed's interest-rate decision.",
        "A hike or a tough tone lifts the dollar; a cut helps gold.",
    ),
    ("powell", "The Fed chair speaking.", "Hints about rates can move the dollar and gold fast."),
    (
        "interest rate",
        "A central bank's interest-rate decision.",
        "Higher rates than expected usually lift that currency.",
    ),
    (
        "cash rate",
        "A central bank's interest-rate decision.",
        "Higher rates than expected usually lift that currency.",
    ),
    (
        "gdp",
        "Growth: how much the economy grew.",
        "Stronger growth than expected usually lifts the currency.",
    ),
    (
        "retail sales",
        "How much people spent in shops.",
        "Stronger spending than expected usually lifts the currency.",
    ),
    (
        "pmi",
        "A survey of business managers: is business getting better?",
        "Above 50 means growing; better than expected usually lifts the currency.",
    ),
    ("ism", "A US survey of business managers.", "Better than expected usually lifts the dollar."),
    (
        "jobless claims",
        "How many people asked for unemployment money last week.",
        "More claims than expected usually weakens the dollar and helps gold.",
    ),
    (
        "employment change",
        "How many jobs the country added.",
        "More jobs than expected usually lifts the currency.",
    ),
    (
        "consumer confidence",
        "How confident shoppers feel.",
        "More confident than expected usually lifts the currency a little.",
    ),
    (
        "crude oil inventories",
        "How much oil is stored in the US.",
        "Bigger stocks than expected usually push oil down.",
    ),
    (
        "press conference",
        "A central bank explaining its decision.",
        "The tone can move the currency more than the decision itself.",
    ),
]


def explain(title: str) -> dict:
    t = (title or "").lower()
    for key, what, move in PLAIN:
        if key in t:
            return {"what": what, "move": move}
    return {
        "what": "An economic report.",
        "move": "A number far from what was expected can move the currency fast.",
    }


def week(events: list[dict], now: pd.Timestamp) -> list[dict]:
    """Every report and bank holiday on this week's calendar, past ones too, for the News page."""
    known = [k for k, _, _ in PLAIN]
    out = []
    for e in events:
        title = e["title"]
        plain = explain(title) if any(k in title.lower() for k in known) else {"what": "", "move": ""}
        out.append({"title": title, "currency": e["currency"], "impact": e["impact"], "time": e["time"].isoformat(),
                    "forecast": e.get("forecast", ""), "previous": e.get("previous", ""), **plain})  # fmt: skip
    return sorted(out, key=lambda x: x["time"])


def calendar(
    events: list[dict], now: pd.Timestamp, days: float = 7, impacts=("High", "Medium")
) -> list[dict]:
    """This week's reports (from 2 hours ago), each with plain words and how long until it hits."""
    out = []
    for e in events:
        if e.get("impact") not in impacts:
            continue
        when = e["time"]
        if not (now - pd.Timedelta(hours=2) <= when <= now + pd.Timedelta(days=days)):
            continue
        mins = (when - now).total_seconds() / 60
        out.append({"title": e["title"], "currency": e["currency"], "impact": e["impact"], "time": when.isoformat(),
                    "minutes": round(mins), "done": mins < 0, **explain(e["title"])})  # fmt: skip
    return sorted(out, key=lambda x: x["time"])


def heads_up(
    events: list[dict], now: pd.Timestamp, currencies: set[str], within_min: float = 30
) -> list[dict]:
    """High-impact reports for these currencies that start within the next `within_min` minutes."""
    return [e for e in calendar(events, now, days=1, impacts=("High",))
            if e["currency"] in currencies and 0 <= e["minutes"] <= within_min]  # fmt: skip
