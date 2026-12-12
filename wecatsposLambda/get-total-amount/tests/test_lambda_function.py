"""get-total-amount のテスト

フリーにゃんタイムの設定は conftest.py のテスト用の値(19:00〜21:00、1,500円)を使う。
Windows で実行する場合、ZoneInfo("Asia/Tokyo") のために tzdata が必要(pip install tzdata)。
"""

import json
import logging
from datetime import date, datetime, timezone
from unittest import mock

import pytest

import lambda_function

MONDAY = date(2026, 12, 14)
SATURDAY = date(2026, 12, 12)
NEW_YEAR_SATURDAY = date(2027, 1, 2)


@pytest.fixture
def today(monkeypatch):
    """「今日」を固定する。既定は祝日でない月曜日"""

    def set_today(d, holiday=False):
        monkeypatch.setattr(lambda_function, "get_today", lambda: d)
        monkeypatch.setattr(lambda_function.jpholiday, "is_holiday", lambda _: holiday)

    set_today(MONDAY)
    return set_today


@pytest.mark.parametrize(
    "utc_now, expected",
    [
        # UTC 土曜 15:00 = 日本時間 土曜 24:00(日曜 0:00)
        (datetime(2026, 12, 12, 15, 0, tzinfo=timezone.utc), date(2026, 12, 13)),
        # UTC 土曜 14:59 = 日本時間 土曜 23:59
        (datetime(2026, 12, 12, 14, 59, tzinfo=timezone.utc), date(2026, 12, 12)),
    ],
)
def test_今日は日本時間で判定する(monkeypatch, utc_now, expected):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return utc_now.astimezone(tz)

    monkeypatch.setattr(lambda_function, "datetime", FixedDatetime)

    assert lambda_function.get_today() == expected


def _request(**overrides):
    """アプリ(GetCalcTotalAmountRequestParam)と同じ形のリクエスト。割引額・物販額は文字列"""
    body = {
        "enterTime": "10:00",
        "leftTime": "10:45",
        "adultCount": 2,
        "childCount": 1,
        "discountAmount": "0",
        "freeNyanTime": False,
        "salesAmount": "0",
    }
    body.update(overrides)
    return {"body": json.dumps(body)}


def _call(**overrides):
    res = lambda_function.lambda_handler(_request(**overrides), None)
    assert res["statusCode"] == 200
    return json.loads(res["body"])


def test_平日の60分以内の料金(today):
    body = _call(discountAmount="500")

    assert body == {
        "status": 0,
        "stayTime": 45,
        "kidsDayFlg": False,
        "adultUnitPrice": 1500,
        "adultCount": 2,
        "childUnitPrice": 1500,
        "childCount": 1,
        # 1,500円 × 3人 - 割引500円
        "totalAmount": 4000,
    }


@pytest.mark.parametrize(
    "left_time, unit_price",
    [
        ("10:30", 1000),  # 30分以内
        ("10:31", 1500),  # 60分以内
        ("11:00", 1500),
        ("11:01", 2000),  # 以降30分ごとに500円
        ("11:30", 2000),
        ("11:31", 2500),
    ],
)
def test_平日の滞在時間ごとの料金(today, left_time, unit_price):
    body = _call(leftTime=left_time, adultCount=1, childCount=0)
    assert body["adultUnitPrice"] == unit_price
    assert body["totalAmount"] == unit_price


def test_祝日は休日料金(today):
    today(MONDAY, holiday=True)
    assert _call(adultCount=1, childCount=0)["adultUnitPrice"] == 1800


def test_土曜日はキッズデーで子どもは半額(today):
    today(SATURDAY)

    res = lambda_function.lambda_handler(_request(leftTime="11:30", adultCount=1, childCount=1), None)
    body = json.loads(res["body"])

    assert body["kidsDayFlg"] is True
    assert body["adultUnitPrice"] == 2300
    assert body["childUnitPrice"] == 1150
    # 元のコードと同じく、半額の単価は小数(1150.0)のまま返す
    assert '"childUnitPrice": 1150.0' in res["body"]
    assert body["totalAmount"] == 3450


def test_キッズデーでも30分以内は子どもも同じ料金(today):
    today(SATURDAY)
    body = _call(leftTime="10:30", adultCount=1, childCount=1)
    assert body["adultUnitPrice"] == 1200
    assert body["childUnitPrice"] == 1200


def test_正月三が日の土曜日は休日料金でキッズデーではない(today):
    today(NEW_YEAR_SATURDAY)
    body = _call(adultCount=1, childCount=1)
    assert body["kidsDayFlg"] is False
    assert body["adultUnitPrice"] == 1800
    assert body["childUnitPrice"] == 1800


@pytest.mark.parametrize(
    "enter_time, left_time, unit_price",
    [
        ("19:30", "20:30", 1500),  # 時間内に入店・退店
        ("19:30", "21:20", 2500),  # 終了後20分 → +1,000円
        ("18:30", "20:50", 1500),  # 開始前の入店分は取らない
        ("18:30", "21:45", 3000),  # 開始前は取らず、終了後45分 → +1,500円
    ],
)
def test_フリーにゃんタイムの料金(today, enter_time, left_time, unit_price):
    body = _call(enterTime=enter_time, leftTime=left_time, adultCount=1, childCount=1, freeNyanTime=True,
                 discountAmount="100", salesAmount="200")
    assert body["adultUnitPrice"] == unit_price
    assert body["childUnitPrice"] == unit_price
    assert body["totalAmount"] == unit_price * 2 - 100 + 200


def test_割引額と物販額は省略できて数値でもよい(today):
    req = json.loads(_request()["body"])
    del req["discountAmount"]
    del req["salesAmount"]
    del req["freeNyanTime"]
    res = lambda_function.lambda_handler({"body": json.dumps(req)}, None)
    assert json.loads(res["body"])["totalAmount"] == 4500

    assert _call(discountAmount=500)["totalAmount"] == 4000


@pytest.mark.parametrize(
    "event, message",
    [
        ({"body": "{invalid"}, "リクエストの JSON が不正です"),
        ({"body": "[]"}, "リクエストの形式が不正です"),
        (_request(enterTime="25:00"), "時刻の形式が不正です（25:00）"),
        (_request(leftTime=""), "時刻の形式が不正です（）"),
        (_request(leftTime=None), "時刻の形式が不正です（None）"),
        (_request(adultCount="a"), "数値の形式が不正です（adultCount）"),
        (_request(childCount=True), "数値の形式が不正です（childCount）"),
        (_request(discountAmount=""), "数値の形式が不正です（discountAmount）"),
        (_request(discountAmount="1,000"), "数値の形式が不正です（discountAmount）"),
        (_request(salesAmount=1.5), "数値の形式が不正です（salesAmount）"),
        (_request(freeNyanTime="false"), "フラグの形式が不正です（freeNyanTime）"),
    ],
)
def test_入力不正は400(today, event, message, caplog):
    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(event, None)

    assert res["statusCode"] == 400
    assert json.loads(res["body"]) == {"message": message}
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_必須項目がなければ400(today):
    req = json.loads(_request()["body"])
    del req["leftTime"]

    res = lambda_function.lambda_handler({"body": json.dumps(req)}, None)

    assert res["statusCode"] == 400
    assert json.loads(res["body"]) == {"message": "必須項目がありません（leftTime）"}


def test_想定外のエラーは500で詳細を返さない(today, monkeypatch, caplog):
    monkeypatch.setattr(lambda_function.jpholiday, "is_holiday", mock.Mock(side_effect=Exception("holiday error")))

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 500
    assert json.loads(res["body"]) == {"error": "Internal server error"}
    assert [r.levelname for r in caplog.records] == ["ERROR"]
