from apex.desk import GROUPS, convene
from apex.signals import VOTES


def test_every_indicator_belongs_to_one_group():
    grouped = [name for names in GROUPS.values() for name in names]
    assert sorted(grouped) == sorted(VOTES)


def test_desk_bullish_in_uptrend(trending):
    from apex.signals import SignalEngine

    res = convene(trending, SignalEngine(("15min", "1h"), (0.6, 0.4)))
    trend = next(o for o in res["opinions"] if o["analyst"] == "Trend")
    assert trend["stance"] == "bullish"
    assert res["verdict"] in ("BUY", "STAND ASIDE")


def test_risk_manager_vetoes_without_history(sample):
    res = convene(sample.iloc[:10])
    risk = next(o for o in res["opinions"] if o["analyst"] == "Risk Manager")
    assert risk["stance"] == "veto" and res["verdict"] == "STAND ASIDE"


def test_plan_levels_are_consistent(trending):
    from apex.signals import SignalEngine

    res = convene(trending, SignalEngine(("15min", "1h"), (0.6, 0.4)))
    plan = res["plan"]
    assert plan is not None and plan["side"] == "BUY"
    assert plan["stop_loss"] < plan["entry"] < plan["take_profit"]
    assert plan["risk_cash"] > 0


def test_key_levels_bracket_price(sample):
    from apex.desk import key_levels

    lv = key_levels(sample)
    price = sample["close"].iloc[-1]
    assert all(r > price for r in lv["resistance"])
    assert all(s < price for s in lv["support"])
