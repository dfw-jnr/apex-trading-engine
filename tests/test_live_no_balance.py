"""A real account with no money in it is skipped with a plain reason, not 'float division by zero'."""

from types import SimpleNamespace

from apex.live import LiveAccount


def test_an_empty_account_is_skipped_not_crashed(tmp_path):
    logs = []
    la = LiveAccount.__new__(LiveAccount)
    la._log = logs.append
    la.allowed = lambda a: True
    la._symbol = lambda s, m: s
    la.today_loss_pct = lambda m: 0.0
    la._adopt = lambda *a: False
    la.risk_for = lambda *a: (1.0, "")
    mt5 = SimpleNamespace(
        symbol_select=lambda s, on: True,
        symbol_info=lambda s: SimpleNamespace(volume_step=0.01, volume_min=0.01, volume_max=100, digits=2),
        symbol_info_tick=lambda s: SimpleNamespace(bid=100.0, ask=100.1),
        order_calc_profit=lambda *a: -50.0,
        ORDER_TYPE_BUY=0,
        ORDER_TYPE_SELL=1,
        order_send=lambda req: (_ for _ in ()).throw(AssertionError("must not trade")),
    )
    a = {"login": 1, "seen": {"balance": 0.0}, "tickets": {}}
    t = {"id": "x", "symbol": "XAUUSD", "dir": 1, "entry": 100.0, "stop": 95.0, "target": 110.0}
    la._open(a, t, mt5)
    assert any("no money" in m for m in logs)
