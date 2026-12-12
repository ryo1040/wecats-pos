import json
import logging
from datetime import date
from decimal import Decimal
from unittest import mock

import pytest
from psycopg2 import sql

import lambda_function
from common import db

COLUMNS = [
    "date", "branch",
    "tenthousandyen_count", "fivethousandyen_count", "twothousandyen_count", "onethousandyen_count",
    "fivehundredyen_count", "onehundredyen_count", "fiftyyen_count", "tenyen_count",
    "fiveyen_count", "oneyen_count", "ticket_amount", "export_amount", "total_amount",
    "memo", "daily_sales_amount",
]


def _request(**overrides):
    """アプリ(PostDenominationRequestParam)と同じ形のリクエスト"""
    body = {
        "date": "2026-12-12",
        "tenThousandYenCount": 1,
        "fiveThousandYenCount": 2,
        "twoThousandYenCount": 0,
        "oneThousandYenCount": 3,
        "fiveHundredYenCount": 4,
        "oneHundredYenCount": 5,
        "fiftyYenCount": 6,
        "tenYenCount": 7,
        "fiveYenCount": 8,
        "oneYenCount": 9,
        "exportAmount": 1000,
        "ticketAmount": 2000,
        "totalAmount": 25000,
        "memo": "テスト",
    }
    body.update(overrides)
    return {"body": json.dumps(body, ensure_ascii=False)}


def _body(res):
    return json.loads(res["body"])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "denomination")


@pytest.fixture
def conn():
    """DB 接続のモック(common.db.connect を差し替える)"""
    conn = mock.MagicMock()
    with mock.patch.object(db, "connect", return_value=conn) as m:
        conn.connect_mock = m
        yield conn


@pytest.fixture
def cur(conn):
    cur = conn.cursor.return_value.__enter__.return_value
    # 1回目: 削除有無に関わらない最大branch、2回目: 削除されていない最大branch
    cur.fetchone.side_effect = [(2,), (2,)]
    cur.description = [(name,) for name in COLUMNS]
    cur.fetchall.return_value = []
    return cur


def _params(cur):
    """execute に渡したパラメーターの一覧"""
    return [c.args[1] for c in cur.execute.call_args_list]


def test_登録して月次一覧を返す(env, conn, cur):
    cur.fetchall.return_value = [
        (date(2026, 12, 12), 3, 1, 2, 0, 3, 4, 5, 6, 7, 8, 9, 2000, 1000, 25000, "テスト", Decimal("30000")),
    ]

    res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 200
    assert "テスト" in res["body"]  # ensure_ascii=False
    assert _body(res) == {
        "status": 0,
        "denominationEntity": [
            {
                "date": "2026-12-12", "branch": 3,
                "tenthousandyen_count": 1, "fivethousandyen_count": 2, "twothousandyen_count": 0,
                "onethousandyen_count": 3, "fivehundredyen_count": 4, "onehundredyen_count": 5,
                "fiftyyen_count": 6, "tenyen_count": 7, "fiveyen_count": 8, "oneyen_count": 9,
                "ticket_amount": 2000, "export_amount": 1000, "total_amount": 25000,
                "memo": "テスト",
                # SUM() の結果が Decimal でも整数で返す
                "daily_sales_amount": 30000,
            }
        ],
    }
    assert _params(cur) == [
        ("2026-12-12",),
        ("2026-12-12",),
        # 削除されていない最大branchを削除済みにする
        ("2026-12-12", 2),
        # 最大branch + 1 で登録する
        ("2026-12-12", 3, 1, 2, 0, 3, 4, 5, 6, 7, 8, 9, 2000, 1000, 25000, "テスト"),
        # 月初〜月末の一覧
        ("2026-12-01", "2026-12-31", "2026-12-01", "2026-12-31"),
    ]
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_未削除のレコードがなければUPDATEしない(env, conn, cur):
    cur.fetchone.side_effect = [(0,), (0,)]

    res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 200
    params = _params(cur)
    assert len(params) == 4
    assert params[2][:2] == ("2026-12-12", 1)


def test_月末はうるう年も考慮する(env, conn, cur):
    lambda_function.lambda_handler(_request(date="2028-02-10"), None)
    assert _params(cur)[-1] == ("2028-02-01", "2028-02-29", "2028-02-01", "2028-02-29")


def test_テーブル名はIdentifierで埋め込む(env, conn, cur, monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "public.denomination")

    lambda_function.lambda_handler(_request(), None)

    expected = sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE date = %s").format(
        sql.Identifier("public", "denomination")
    )
    assert cur.execute.call_args_list[0].args[0] == expected


def test_memoはnullでもよい(env, conn, cur):
    res = lambda_function.lambda_handler(_request(memo=None), None)
    assert res["statusCode"] == 200


@pytest.mark.parametrize(
    "event, message",
    [
        ({"body": "{invalid"}, "リクエストの JSON が不正です"),
        ({"body": "[]"}, "リクエストの形式が不正です"),
        (_request(date="2026/12/12"), "日付の形式が不正です（2026/12/12）"),
        (_request(date="2026-13-01"), "日付の形式が不正です（2026-13-01）"),
        (_request(date=None), "日付の形式が不正です（None）"),
        (_request(tenYenCount="7"), "数値の形式が不正です（tenYenCount）"),
        (_request(totalAmount=1.5), "数値の形式が不正です（totalAmount）"),
        (_request(oneYenCount=True), "数値の形式が不正です（oneYenCount）"),
        (_request(memo=123), "メモの形式が不正です"),
    ],
)
def test_入力不正は400でDBに接続しない(env, conn, event, message, caplog):
    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(event, None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": message}
    conn.connect_mock.assert_not_called()
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_必須項目がなければ400(env, conn):
    body = json.loads(_request()["body"])
    del body["fiftyYenCount"]

    res = lambda_function.lambda_handler({"body": json.dumps(body)}, None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "必須項目がありません（fiftyYenCount）"}
    conn.connect_mock.assert_not_called()


def test_DBエラーは500で詳細を返さずロールバックして閉じる(env, conn, cur, caplog):
    cur.execute.side_effect = [None, None, None, Exception('duplicate key value violates "denomination_pkey"')]

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    assert "denomination" not in res["body"]
    # commit 前に失敗したので commit せずに閉じる(close でロールバックされる)
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]
