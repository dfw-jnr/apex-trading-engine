from types import SimpleNamespace as D

from apex.propwatch import day_split


def test_a_days_result_is_its_trades_and_fees_apart():
    t = 1798824032.0  # 2027-01-01 17:20:32 GMT, 19:20 server time
    deals = [D(time=t, type=1, entry=0, profit=0.0, commission=-17.5, swap=0.0, fee=0.0),
             D(time=t + 5, type=0, entry=1, profit=18.86, commission=0.0, swap=0.0, fee=0.0),
             D(time=t + 60, type=2, entry=0, profit=500.0, commission=0.0, swap=0.0, fee=0.0),  # a deposit
             D(time=t - 86400 * 9, type=0, entry=1, profit=99.0, commission=0.0, swap=0.0, fee=0.0)]  # fmt: skip
    assert day_split(deals, t - 86400, "Europe/Athens") == {"2027-01-01": [18.86, -17.5]}
