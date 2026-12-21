from __future__ import annotations

import pytest

from app.providers.eastmoney import DataFetchError, _parse_payload


def _payload(klines):
    return {"rc": 0, "data": {"code": "XAU", "name": "黄金/美元", "decimal": 2, "klines": klines}}


def test_parse_payload_field_order_is_time_open_close_high_low():
    rows, meta = _parse_payload(
        _payload(
            [
                "2026-12-21 19:00,3644.05,3644.32,3644.34,3643.11,0,0.00,0.03",
                "2026-12-21 19:05,3644.33,3644.99,3647.08,3642.60,0,0.00,0.12",
            ]
        )
    )
    assert len(rows) == 2
    assert rows[0]["time"] == "2026-12-21 19:00"
    assert rows[0]["open"] == 3644.05
    assert rows[0]["close"] == 3644.32
    assert rows[0]["high"] == 3644.34
    assert rows[0]["low"] == 3643.11
    assert meta["name"] == "黄金/美元"


def test_parse_payload_errors():
    with pytest.raises(DataFetchError):
        _parse_payload({"rc": 0, "data": None})
    with pytest.raises(DataFetchError):
        _parse_payload({"rc": 100, "data": None})
    with pytest.raises(DataFetchError):
        _parse_payload(_payload(["bad,row"]))
