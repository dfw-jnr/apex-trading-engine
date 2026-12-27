import pytest

from apex.providers import typical_spread


def test_six_letter_crypto_is_not_priced_like_a_currency_pair():
    assert typical_spread("SOLUSD", 72.0) == pytest.approx(0.036)
    assert typical_spread("XRPUSD", 0.94) == pytest.approx(0.00047)


def test_currency_pairs_keep_their_spread():
    assert typical_spread("EURUSD", 1.1) == 0.00012
    assert typical_spread("USDJPY", 150.0) == 0.012
