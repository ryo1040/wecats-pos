import json
from datetime import date, datetime
from decimal import Decimal

import pytest

from common.response import json_serial, response


def test_response_の形式():
    res = response(200, {"status": "success"})
    assert res["statusCode"] == 200
    assert res["headers"] == {"Content-Type": "application/json"}
    assert json.loads(res["body"]) == {"status": "success"}


def test_response_は日本語をエスケープしない():
    res = response(400, {"message": "日付が不正です"})
    assert "日付が不正です" in res["body"]


def test_response_は日付とDecimalを変換する():
    body = {
        "date": date(2026, 12, 1),
        "updated": datetime(2026, 12, 1, 9, 30, 0),
        "sum": Decimal("12000"),
        "rate": Decimal("1.5"),
    }
    assert json.loads(response(200, body)["body"]) == {
        "date": "2026-12-01",
        "updated": "2026-12-01T09:30:00",
        "sum": 12000,
        "rate": 1.5,
    }


def test_json_serial_の整数Decimalはintになる():
    value = json_serial(Decimal("100.00"))
    assert value == 100
    assert isinstance(value, int)


def test_json_serial_は未対応の型でTypeError():
    with pytest.raises(TypeError):
        json_serial(object())
