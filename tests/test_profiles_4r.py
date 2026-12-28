from apex.config import RiskSettings
from apex.profiles import risk_for


def test_gold_and_nas100_aim_for_4r_others_keep_3r():
    base = RiskSettings()
    assert risk_for(base, "XAUUSD").reward_risk_ratio == 4.0
    assert risk_for(base, "NAS100").reward_risk_ratio == 4.0
    assert risk_for(base, "NAS100").stop_atr_multiple == base.stop_atr_multiple
    assert risk_for(base, "EURUSD").reward_risk_ratio == base.reward_risk_ratio
