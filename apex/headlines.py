"""Headlines for the News page, from publishers' own public RSS feeds: title, one-line summary, link.

Only what each feed offers is shown, and every story links to its publisher. Each one is tagged with the
markets it mentions, by plain word matching. Nothing here feeds the signals or the bot.
"""

from __future__ import annotations

import html
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime

import pandas as pd

# (publisher, kind, feed)
FEEDS = [
    ("MarketWatch", "Stocks", "https://feeds.content.dowjones.io/public/rss/mw_bulletins"),
    ("MarketWatch", "Stocks", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("Wall Street Journal", "Stocks", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain"),
    ("investingLive", "Forex", "https://investinglive.com/feed/news"),
    ("Investing.com", "Forex", "https://www.investing.com/rss/news_1.rss"),
    ("Investing.com", "Forex", "https://www.investing.com/rss/news_11.rss"),
    ("Action Forex", "Forex", "https://www.actionforex.com/feed/"),
    ("Myfxbook", "Forex", "https://www.myfxbook.com/rss/latest-forex-news"),
    ("Cointelegraph", "Crypto", "https://cointelegraph.com/rss"),
    # Bing News searches: each story carries its own publisher's name and address
    (
        "Bing News",
        "Forex",
        "https://www.bing.com/news/search?q=Federal+Reserve+rates&format=rss&sortBy=Date&setmkt=en-US",
    ),
    (
        "Bing News",
        "Forex",
        "https://www.bing.com/news/search?q=gold+oil+prices&format=rss&sortBy=Date&setmkt=en-US",
    ),
    (
        "Bing News",
        "Stocks",
        "https://www.bing.com/news/search?q=stock+market&format=rss&sortBy=Date&setmkt=en-US",
    ),
]
KEEP, KEEP_DAYS = 160, 5
MAX_BYTES = 3_000_000

# What a story has to say for it to be about a market. Whole words; a tilde means capitals matter.
WORDS = {
    "XAUUSD": "gold|bullion|xau",
    "XAGUSD": "silver|xag",
    "XPTUSD": "platinum",
    "COPPER": "copper",
    "USOIL": "oil|crude|wti|opec",
    "UKOIL": "brent",
    "NATGAS": "natural gas",
    "US30": "dow jones|the dow|djia",
    "NAS100": "nasdaq",
    "SPX500": r"s&p 500|s&p",
    "GER40": "dax",
    "DXY": "dollar index|dxy|us dollar|greenback",
    "EURUSD": r"eur/usd|eurusd|euro",
    "GBPUSD": r"gbp/usd|gbpusd|pound sterling|british pound|sterling",
    "USDJPY": r"usd/jpy|usdjpy|yen",
    "USDCHF": r"usd/chf|usdchf|swiss franc",
    "AUDUSD": r"aud/usd|audusd|australian dollar|aussie dollar",
    "USDCAD": r"usd/cad|usdcad|canadian dollar|loonie",
    "NZDUSD": r"nzd/usd|nzdusd|new zealand dollar|kiwi dollar",
    "EURGBP": "eur/gbp",
    "EURJPY": "eur/jpy",
    "GBPJPY": "gbp/jpy",
    "AUDJPY": "aud/jpy",
    "EURCHF": "eur/chf",
    "BTCUSD": "bitcoin|btc",
    "ETHUSD": "ethereum|ether|eth",
    "SOLUSD": "solana",
    "XRPUSD": "xrp",
    "BNBUSD": "bnb",
    "DOGEUSD": "dogecoin|doge",
    "ADAUSD": "cardano",
    "LTCUSD": "litecoin",
    "AAPL": "apple",
    "MSFT": "microsoft",
    "NVDA": "nvidia",
    "TSLA": "tesla",
    "AMZN": "amazon",
    "GOOGL": "google|alphabet",
    "META": "meta platforms|facebook|instagram|~Meta",
    "NFLX": "netflix",
    "AMD": "~AMD",
    "INTC": "~Intel",
    "JPM": "jpmorgan|jp morgan",
    "DIS": "disney",
}


def _pattern(words: str) -> re.Pattern:
    parts = [re.escape(w[1:]) if w[0] == "~" else f"(?i:{w})" for w in words.split("|")]
    return re.compile(rf"(?<!\w)(?:{'|'.join(parts)})(?!\w)")


PATTERNS = {s: _pattern(w) for s, w in WORDS.items()}


def markets_in(text: str) -> list[str]:
    return [s for s, p in PATTERNS.items() if p.search(text)]


def _plain(text: str | None, limit: int) -> str:
    # twice: some feeds escape their HTML, some escape it again
    t = re.sub(r"<[^>]*>", " ", html.unescape(html.unescape(text or "")))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"


def _https(url: str | None) -> str | None:
    url = html.unescape((url or "").strip())
    return url if re.match(r"https://[^\s\"'<>]+$", url) else None


def _publisher(url: str | None) -> str | None:
    """Bing wraps each address in its own click counter: this is the publisher's address inside it."""
    url = html.unescape((url or "").strip())
    parts = urllib.parse.urlsplit(url)
    if parts.hostname in ("www.bing.com", "bing.com") and "apiclick" in parts.path:
        url = (urllib.parse.parse_qs(parts.query).get("url") or [""])[0]
    return _https(url)


def _when(text: str | None) -> pd.Timestamp | None:
    try:
        t = pd.Timestamp(parsedate_to_datetime((text or "").strip()))
    except (TypeError, ValueError):
        t = pd.to_datetime(text, errors="coerce")
    if t is None or pd.isna(t):
        return None
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def parse(raw: bytes, source: str, kind: str, now: pd.Timestamp, base: str = "") -> list[dict]:
    """The stories in one RSS file. A file that declares its own entities is refused: feeds don't need them,
    and they are how a hostile XML file blows up a reader."""
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValueError("unexpected document type")
    out = []
    for item in ET.fromstring(raw).iter("item"):  # noqa: S314 (entities refused above)
        title, link = (
            _plain(item.findtext("title"), 220),
            _publisher(urllib.parse.urljoin(base, (item.findtext("link") or "").strip())),
        )
        at = _when(item.findtext("pubDate"))
        if (
            not title
            or not link
            or at is None
            or not -1 / 24 <= (now - at) / pd.Timedelta(days=1) <= KEEP_DAYS
        ):
            continue
        text = _plain(item.findtext("description"), 240)
        picture, by = None, source
        for el in item.iter():
            tag = el.tag.rsplit("}", 1)[-1]
            if tag == "Source" and source == "Bing News" and el.text:
                by = _plain(el.text, 40)
            if tag == "Image" and source == "Bing News" and el.text:
                picture = _https(re.sub(r"^http:", "https:", el.text.strip()))
            image = el.get("medium") == "image" or (el.get("type") or "").startswith("image/")
            if tag == "thumbnail" or (tag in ("content", "enclosure") and image):
                picture = picture or _https(el.get("url"))
        out.append({"title": title, "text": "" if text == title else text, "url": link, "source": by,
                    "kind": kind, "image": picture, "time": min(at, now).isoformat(),
                    "markets": markets_in(f"{title} {text}")})  # fmt: skip
    return out


def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; apex-trading-engine)"})
    with urllib.request.urlopen(req, timeout=8) as res:  # noqa: S310 (fixed https hosts)
        return res.read(MAX_BYTES)


class Headlines:
    """The newest stories of all feeds. A feed that fails keeps its last good stories and is named."""

    def __init__(self, feeds=FEEDS, download=_download, ttl: float = 600):
        self.feeds, self.download, self.ttl = feeds, download, ttl
        self._by_feed: dict[str, list[dict]] = {}
        self._failed: list[str] = []
        self._at = 0.0
        self._lock = threading.Lock()

    def _read(self, feed) -> bool:
        source, kind, url = feed
        try:
            self._by_feed[url] = parse(self.download(url), source, kind, pd.Timestamp.now(tz="UTC"), url)
            return True
        except Exception:  # noqa: BLE001 - a publisher being down must not empty the page
            return False

    def get(self) -> dict:
        with self._lock:  # one visitor fetches, the others wait for that answer
            if time.time() - self._at > self.ttl:
                with ThreadPoolExecutor(len(self.feeds) or 1) as pool:
                    ok = list(pool.map(self._read, self.feeds))
                good = {f[0] for f, fine in zip(self.feeds, ok, strict=True) if fine}
                self._failed = sorted({f[0] for f in self.feeds} - good)
                # nothing at all came back: try again in a minute, not in ten
                self._at = time.time() - (0 if any(ok) else self.ttl - 60)
            seen, stories = set(), []
            every = [s for f in self.feeds for s in self._by_feed.get(f[2], [])]
            for s in sorted(every, key=lambda s: s["time"], reverse=True):
                key = re.sub(r"\W+", "", s["title"].lower())
                if key not in seen:
                    seen.add(key)
                    stories.append(s)
            return {"stories": stories[:KEEP], "failed": self._failed}


HEADLINES = Headlines()
