"""The News page's headlines: reading publishers' feeds, tagging markets, and surviving bad ones."""

import pandas as pd
import pytest

from apex import headlines, news, plainnews

NOW = pd.Timestamp("2026-12-30 15:00", tz="UTC")


def feed(*items):
    rows = "".join(
        f"<item><title>{t}</title><link>{u}</link><pubDate>{d}</pubDate><description>{x}</description>{m}</item>"
        for t, u, d, x, m in items
    )
    return (
        '<?xml version="1.0"?><rss xmlns:media="http://search.yahoo.com/mrss/"><channel>'
        f"{rows}</channel></rss>"
    ).encode()


GOLD = (
    "Gold rises as the euro slips",
    "https://x.test/1",
    "Wed, 30 Dec 2026 14:30:00 GMT",
    "&lt;p&gt;Bullion &amp;amp; more&lt;/p&gt;",
    '<media:content url="https://x.test/a.jpg" medium="image"/>',
)


def test_a_story_is_cleaned_and_tagged():
    (s,) = headlines.parse(feed(GOLD), "X", "Forex", NOW)
    assert s["text"] == "Bullion & more" and s["image"] == "https://x.test/a.jpg"
    assert set(s["markets"]) == {"XAUUSD", "EURUSD"} and s["time"] == "2026-12-30T14:30:00+00:00"


def test_unsafe_links_and_files_are_refused():
    bad = ("A", "javascript:alert(1)", GOLD[2], "", "")
    assert headlines.parse(feed(bad), "X", "Forex", NOW) == []
    with pytest.raises(ValueError):
        headlines.parse(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>', "X", "Forex", NOW)


def test_tags_need_whole_words():
    assert headlines.markets_in("Golden eurozone methods, metal and a seth") == []
    assert headlines.markets_in("Meta and S&P 500 up, Intel flat") == ["SPX500", "META", "INTC"]


def test_a_failing_feed_keeps_its_last_stories_and_is_named():
    down = set()

    def download(url):
        if url in down:
            raise OSError("down")
        return feed(GOLD)

    h = headlines.Headlines([("A", "Forex", "a"), ("B", "Crypto", "b")], download, ttl=-1)
    assert len(h.get()["stories"]) == 1  # the same title from both is shown once
    down.update("ab")
    got = h.get()
    assert len(got["stories"]) == 1 and got["failed"] == ["A", "B"]


def test_the_week_keeps_small_reports_and_numbers():
    e = {"title": "CPI m/m", "currency": "USD", "impact": "Low", "time": NOW, "forecast": "0.2%"}
    (w,) = plainnews.week([e], NOW)
    assert w["forecast"] == "0.2%" and w["previous"] == "" and "Inflation" in w["what"]
    assert plainnews.week([{**e, "title": "Bank Holiday"}], NOW)[0]["what"] == ""


def test_a_failed_calendar_is_asked_again_soon(monkeypatch):
    monkeypatch.undo()  # the real events(), with a dead network
    calls = []

    def dead(*a, **k):
        calls.append(1)
        raise OSError("down")

    monkeypatch.setattr(news.urllib.request, "urlopen", dead)
    g = news.NewsGuard(retry_seconds=60)
    assert g.events() == [] and g.failed and g.events() == [] and len(calls) == 1
    g._at -= 61  # a minute later, not an hour
    g.events()
    assert len(calls) == 2


def test_a_bing_story_names_and_links_its_own_publisher():
    raw = (
        b'<rss xmlns:News="https://www.bing.com/news/search"><channel><item><title>Dollar firms</title>'
        b"<link>http://www.bing.com/news/apiclick.aspx?ref=x&amp;url=https%3a%2f%2fpub.test%2fa&amp;c=1</link>"
        b"<pubDate>Wed, 30 Dec 2026 14:30:00 GMT</pubDate><News:Source>Reuters on MSN</News:Source>"
        b"<News:Image>http://www.bing.com/th?id=1</News:Image></item></channel></rss>"
    )
    (s,) = headlines.parse(raw, "Bing News", "Forex", NOW)
    assert s["url"] == "https://pub.test/a" and s["source"] == "Reuters on MSN"
    assert s["image"] == "https://www.bing.com/th?id=1"


def test_a_short_link_gets_its_site():
    short = ("Yen up", " /news/a/1", *GOLD[2:])
    (s,) = headlines.parse(feed(short), "X", "Forex", NOW, "https://x.test/rss/news")
    assert s["url"] == "https://x.test/news/a/1"
