"""The Desk's news note says 'is due' before a release and 'came out' after it."""

import pandas as pd

from apex.desk import _news_opinion

EV = {
    "currency": "USD",
    "title": "Core PCE Price Index m/m",
    "time": pd.Timestamp("2026-12-23 13:30", tz="UTC"),
}


def test_before_the_release_it_is_due():
    o = _news_opinion([EV], EV, now=pd.Timestamp("2026-12-23 13:10", tz="UTC"))
    assert (
        o.stance == "veto"
        and "is due at" in o.argument
        and "in 20 minutes" in o.argument
        and "13:30 GMT" in o.argument
    )


def test_after_the_release_it_came_out():
    o = _news_opinion([EV], EV, now=pd.Timestamp("2026-12-23 13:45", tz="UTC"))
    assert o.stance == "veto" and "came out at" in o.argument and "15 minutes ago" in o.argument
    assert "is due" not in o.argument and "resume" in o.argument
