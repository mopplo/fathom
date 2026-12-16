from fathom.exec.idempotency import client_order_id


def test_client_order_id_stable():
    a = client_order_id("cex_ma_paper", "cex_ma:BTCUSDT:long:60:100.0")
    b = client_order_id("cex_ma_paper", "cex_ma:BTCUSDT:long:60:100.0")
    assert a == b
    assert len(a) == 64


def test_client_order_id_differs_by_key():
    a = client_order_id("cex_ma_paper", "k1")
    b = client_order_id("cex_ma_paper", "k2")
    assert a != b
