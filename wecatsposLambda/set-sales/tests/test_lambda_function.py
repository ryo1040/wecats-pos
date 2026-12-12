"""set-sales のテスト

Windows で実行する場合、ZoneInfo("Asia/Tokyo") のために tzdata が必要(pip install tzdata)。
"""

import datetime
import json
import logging
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from psycopg2 import sql

import lambda_function
from common import db

MASTER_COLUMNS = [("id",), ("branch",), ("name",), ("price",), ("display_order",), ("memo",)]
SALES_COLUMNS = [("date",), ("sales_master_id",), ("branch",), ("count",)]


def _today():
    # Lambda と同じ方法で「今日」を求める
    return datetime.datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()


def _item(sales_master_id=1, count=3, **overrides):
    """アプリ(PostSalesRequestSales)と同じ形の1件"""
    item = {"date": _today(), "salesMasterId": sales_master_id, "branch": 0, "count": count}
    item.update(overrides)
    return item


def _request(sales=None, total_amount=1500):
    body = {"sales": [_item()] if sales is None else sales, "totalAmount": total_amount}
    return {"body": json.dumps(body, ensure_ascii=False)}


def _body(res):
    return json.loads(res["body"])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "sales")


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
    # 1件目の商品: 最大branch=2、未削除の最大branch=2 / visitor_history の「物販」id=10
    cur.fetchone.side_effect = [(2,), (2,), (10,)]
    # 一覧の取得: 1回目は商品マスタ、2回目は当日の物販
    type(cur).description = mock.PropertyMock(side_effect=[MASTER_COLUMNS, SALES_COLUMNS])
    cur.fetchall.side_effect = [
        [(1, 1, "ポストカード", 500, 1, "")],
        [(_today(), 1, 3, 3)],
    ]
    return cur


def _params(cur):
    """execute に渡したパラメーターの一覧(パラメーターなしは None)"""
    return [c.args[1] if len(c.args) > 1 else None for c in cur.execute.call_args_list]


def test_既存の物販を更新して一覧を返す(env, conn, cur):
    res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 200
    assert "ポストカード" in res["body"]  # ensure_ascii=False
    today = _today()
    assert _body(res) == {
        "status": 0,
        "salesMaster": [{"id": 1, "branch": 1, "name": "ポストカード", "price": 500, "display_order": 1, "memo": ""}],
        "sales": [{"date": today, "sales_master_id": 1, "branch": 3, "count": 3}],
    }
    assert _params(cur) == [
        (today, 1),
        (today, 1),
        # 未削除の最大branchを削除済みにして、最大branch + 1 で登録する
        (today, 1, 2),
        (today, 1, 3, 3),
        # visitor_history の「物販」の合計金額を更新する
        (today, "物販"),
        (1500, 10),
        None,
        (today,),
    ]
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_初めての商品はbranch1で登録する(env, conn, cur):
    cur.fetchone.side_effect = [(0,), (10,)]

    lambda_function.lambda_handler(_request(), None)

    params = _params(cur)
    # 未削除の最大branchの取得とUPDATEはしない
    assert params[0] == (_today(), 1)
    assert params[1] == (_today(), 1, 1, 3)


def test_数を0にした商品は削除済みにするだけ(env, conn, cur):
    lambda_function.lambda_handler(_request(sales=[_item(count=0)]), None)

    params = _params(cur)
    assert params[2] == (_today(), 1, 2)
    # INSERT はせず、次は visitor_history の取得
    assert params[3] == (_today(), "物販")


def test_当日の物販の来店情報がなければ登録する(env, conn, cur):
    cur.fetchone.side_effect = [(0,), None, (30,)]

    lambda_function.lambda_handler(_request(), None)

    today = _today()
    params = _params(cur)
    assert params[3] is None  # visitor_history の最大id
    assert params[4] == (
        31, "false", -1, "物販", 0, 0, today, "false", "false",
        "23:59", "23:59", 0, 0, 0, 0, 0, 1500, "", "false", "false",
    )
    conn.commit.assert_called_once()


def test_来店情報の日付は商品の日付ではなく今日にする(env, conn, cur):
    # 日付をまたいで、アプリが前日の日付のまま送ってきた場合
    cur.fetchone.side_effect = [(0,), None, (30,)]

    lambda_function.lambda_handler(_request(sales=[_item(date="2000-01-01")]), None)

    params = _params(cur)
    assert params[4][6] == _today()


def test_salesが空で物販の来店情報もなければ今日の日付で登録する(env, conn, cur):
    cur.fetchone.side_effect = [None, (30,)]

    res = lambda_function.lambda_handler(_request(sales=[], total_amount=0), None)

    assert res["statusCode"] == 200
    params = _params(cur)
    assert params[0] == (_today(), "物販")
    assert params[2][0] == 31
    assert params[2][6] == _today()
    conn.commit.assert_called_once()


def test_salesが空でも物販の来店情報があれば合計金額を更新する(env, conn, cur):
    cur.fetchone.side_effect = [(10,)]

    res = lambda_function.lambda_handler(_request(sales=[], total_amount=0), None)

    assert res["statusCode"] == 200
    assert _params(cur)[:2] == [(_today(), "物販"), (0, 10)]


def test_日付型やDecimalも返せる(env, conn, cur):
    # 元のコードの json_serial は壊れていて、date や Decimal があると 500 になっていた
    cur.fetchall.side_effect = [
        [(1, 1, "ポストカード", Decimal("500"), 1, "")],
        [(datetime.date(2026, 12, 12), 1, 3, 3)],
    ]

    res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 200
    assert _body(res)["salesMaster"][0]["price"] == 500
    assert _body(res)["sales"][0]["date"] == "2026-12-12"


def test_テーブル名はIdentifierで埋め込む(env, conn, cur, monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "public.sales")

    lambda_function.lambda_handler(_request(), None)

    expected = sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE date = %s AND sales_master_id = %s").format(
        sql.Identifier("public", "sales")
    )
    assert cur.execute.call_args_list[0].args[0] == expected


def test_途中で失敗したらどの商品もcommitしない(env, conn, cur, caplog):
    # 2件目の商品の処理中に失敗する
    cur.fetchone.side_effect = [(0,), Exception("sales error")]

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(sales=[_item(1), _item(2)]), None)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    # 1件目の INSERT も commit されない(close でロールバックされる)
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]


@pytest.mark.parametrize(
    "event, message",
    [
        ({"body": "{invalid"}, "リクエストの JSON が不正です"),
        ({"body": "[]"}, "リクエストの形式が不正です"),
        ({"body": json.dumps({"totalAmount": 0})}, "必須項目がありません（sales）"),
        ({"body": json.dumps({"sales": []})}, "必須項目がありません（totalAmount）"),
        (_request(total_amount="1500"), "数値の形式が不正です（totalAmount）"),
        (_request(sales={}), "物販の形式が不正です"),
        (_request(sales=[1]), "物販の形式が不正です"),
        (_request(sales=[{"date": "2026-12-12", "count": 1}]), "必須項目がありません（sales.salesMasterId）"),
        (_request(sales=[_item(date="2026/12/12")]), "日付の形式が不正です（2026/12/12）"),
        (_request(sales=[_item(count=True)]), "数値の形式が不正です（sales.count）"),
        (_request(sales=[_item(sales_master_id="1")]), "数値の形式が不正です（sales.salesMasterId）"),
    ],
)
def test_入力不正は400でDBに接続しない(env, conn, event, message, caplog):
    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(event, None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": message}
    conn.connect_mock.assert_not_called()
    assert [r.levelname for r in caplog.records] == ["WARNING"]
