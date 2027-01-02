"""The packed candles the page opens a market with, and the files the page is made of."""

import json
import re

import numpy as np
import pytest

from apex.api import STATIC_DIR, create_app, pack_candles
from apex.config import Settings
from apex.data import generate_sample


def unpack(doc: dict) -> list[dict]:
    """The same steps as unpack() in app.js."""
    doc = dict(doc)
    n, cols = doc.pop("n"), {}
    for name, c in doc.items():
        if "d" not in c:
            cols[name] = c["v"]
            continue
        total, out = 0, []
        for step in c["v"]:
            total += step
            out.append(total / 10 ** c["d"])
        cols[name] = out
    return [{k: v[i] for k, v in cols.items()} for i in range(n)]


@pytest.mark.parametrize(("price", "digits"), [(2650, 2), (1.1, 5), (157, 3), (97000, 2)])
def test_packed_candles_are_exact_and_smaller(price, digits):
    df = generate_sample(1500, start_price=price).round(digits)
    sent = json.dumps(pack_candles(df))
    rows = unpack(json.loads(sent))
    plain = [{"time": int(t.timestamp()), **r} for t, r in zip(df.index, df.to_dict("records"), strict=True)]
    assert rows == plain
    assert len(sent) < len(json.dumps(plain)) / 2


def test_odd_numbers_and_empty_frames_survive():
    df = generate_sample(40)  # 16 digits: sent as they are
    assert unpack(pack_candles(df))[7]["close"] == df["close"].iloc[7]
    gap = df.copy()
    gap.iloc[3, gap.columns.get_loc("volume")] = np.nan
    assert np.isnan(unpack(pack_candles(gap))[3]["volume"])
    assert pack_candles(df.iloc[:0])["n"] == 0


def test_the_page_can_ask_for_either_form(tmp_path):
    c = create_app(Settings(data_dir=str(tmp_path))).test_client()
    plain = c.get("/api/candles?symbol=DEMO:EURUSD&limit=50").get_json()
    packed = c.get("/api/candles?symbol=DEMO:EURUSD&limit=50&cols=1").get_json()
    assert "candles" not in packed and packed["meta"] == plain["meta"]
    assert unpack(packed["cols"]) == plain["candles"]


def test_every_file_the_page_names_exists_under_one_version(tmp_path):
    """A file named with two different ?v= is downloaded and run twice, with two copies of its state."""
    c = create_app(Settings(data_dir=str(tmp_path))).test_client()
    names: dict[str, set[str]] = {}
    for f in [*STATIC_DIR.glob("*.js"), *STATIC_DIR.glob("*.css"), STATIC_DIR / "index.html"]:
        for name, v in re.findall(r"/static/([\w./-]+)\?v=(\w+)", f.read_text(encoding="utf-8")):
            names.setdefault(name, set()).add(v)
    assert {n: v for n, v in names.items() if len(v) > 1} == {}
    assert all(c.get(f"/static/{n}").status_code == 200 for n in names)
