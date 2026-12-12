import json
import logging
from decimal import Decimal
from unittest import mock

import pytest
from psycopg2 import sql

import lambda_function
from common import db

COLUMNS = ["id", "branch", "name", "price", "display_order", "memo"]

# API Gateway から GET で呼ばれたときの event(body なし)
GET_EVENT = {"httpMethod": "GET", "body": None}


def _body(res):
    return json.loads(res["body"])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "sales_item_master")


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
    cur.description = [(name,) for name in COLUMNS]
    cur.fetchall.return_value = [
        (1, 2, "ポストカード", 500, 1, ""),
        (2, 1, "ステッカー", 300, 2, "メモ"),
    ]
    return cur


def test_商品マスタの一覧を返す(env, conn, cur):
    res = lambda_function.lambda_handler(GET_EVENT, None)

    assert res["statusCode"] == 200
    assert "ポストカード" in res["body"]  # ensure_ascii=False
    assert _body(res) == {
        "status": 0,
        "salesMaster": [
            {"id": 1, "branch": 2, "name": "ポストカード", "price": 500, "display_order": 1, "memo": ""},
            {"id": 2, "branch": 1, "name": "ステッカー", "price": 300, "display_order": 2, "memo": "メモ"},
        ],
    }
    conn.commit.assert_not_called()
    conn.close.assert_called_once()


def test_価格がDecimalでも返せる(env, conn, cur):
    # 元のコードの json_serial は壊れていて、Decimal や日付があると 500 になっていた
    cur.fetchall.return_value = [(1, 2, "ポストカード", Decimal("500"), 1, "")]

    res = lambda_function.lambda_handler(GET_EVENT, None)

    assert res["statusCode"] == 200
    assert _body(res)["salesMaster"][0]["price"] == 500


def test_テーブル名はIdentifierで埋め込む(env, conn, cur, monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "public.sales_item_master")

    lambda_function.lambda_handler(GET_EVENT, None)

    expected = lambda_function.QUERY.format(sql.Identifier("public", "sales_item_master"))
    cur.execute.assert_called_once_with(expected)


def test_DBエラーは500で詳細を返さず閉じる(env, conn, cur, caplog):
    cur.execute.side_effect = Exception('relation "sales_item_master" does not exist')

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(GET_EVENT, None)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    assert "sales_item_master" not in res["body"]
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]
