import json
import logging
from decimal import Decimal
from unittest import mock

import pytest
from psycopg2 import sql

import lambda_function
from common import db

COLUMNS = ["id", "branch", "name", "price", "display_order", "memo"]
ROW = (3, 2, "ポストカード", 500, 1, "メモ")


def _request(**overrides):
    """アプリ(PostSalesMasterRequestParam)と同じ形のリクエスト。編集時は branch に今の branch + 1 が入る"""
    body = {"id": 3, "branch": 2, "name": "ポストカード", "price": 500, "order": 1, "memo": "メモ"}
    body.update(overrides)
    return {"body": json.dumps(body, ensure_ascii=False)}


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
    # 編集時: 削除されていない最大branch / 新規時: 最大id
    cur.fetchone.return_value = (1,)
    cur.description = [(name,) for name in COLUMNS]
    cur.fetchall.return_value = [ROW]
    return cur


def _params(cur):
    """execute に渡したパラメーターの一覧(パラメーターなしは None)"""
    return [c.args[1] if len(c.args) > 1 else None for c in cur.execute.call_args_list]


EXPECTED_MASTER = [
    {"id": 3, "branch": 2, "name": "ポストカード", "price": 500, "display_order": 1, "memo": "メモ"},
]


def test_既存の商品を更新して一覧を返す(env, conn, cur):
    res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 200
    assert "ポストカード" in res["body"]  # ensure_ascii=False
    assert _body(res) == {"status": 0, "salesMaster": EXPECTED_MASTER}
    assert _params(cur) == [
        (3,),
        # 未削除の最大branchを削除済みにする
        (3, 1),
        # リクエストの branch(今の branch + 1)で登録する
        (3, 2, "ポストカード", 500, 1, "メモ"),
        None,
    ]
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_新規登録は最大id_1とbranch1で登録する(env, conn, cur):
    cur.fetchone.return_value = (7,)

    res = lambda_function.lambda_handler(_request(id=-1, branch=2), None)

    assert res["statusCode"] == 200
    assert _params(cur) == [
        None,
        (8, 1, "ポストカード", 500, 1, "メモ"),
        None,
    ]
    conn.commit.assert_called_once()


def test_存在しない商品の編集は400で新規登録しない(env, conn, cur, caplog):
    # 削除済み、または存在しない id
    cur.fetchone.return_value = (0,)

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(id=3, branch=2), None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "対象の商品が見つかりません。画面を更新してから、もう一度お試しください。"}
    # 未削除の最大branchの取得だけ実行し、UPDATE・INSERT はしない
    assert _params(cur) == [(3,)]
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_価格がDecimalでも返せる(env, conn, cur):
    cur.fetchall.return_value = [(3, 2, "ポストカード", Decimal("500"), 1, "メモ")]

    res = lambda_function.lambda_handler(_request(), None)

    assert _body(res)["salesMaster"][0]["price"] == 500


def test_テーブル名はIdentifierで埋め込む(env, conn, cur, monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "public.sales_item_master")

    lambda_function.lambda_handler(_request(), None)

    expected = sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE id = %s AND delete_flg = false").format(
        sql.Identifier("public", "sales_item_master")
    )
    calls = cur.execute.call_args_list
    assert calls[0].args[0] == expected
    # f-string で埋め込んだ文字列の SQL は使わない
    assert not any(isinstance(c.args[0], str) for c in calls)


@pytest.mark.parametrize(
    "event, message",
    [
        ({"body": "{invalid"}, "リクエストの JSON が不正です"),
        ({"body": "[]"}, "リクエストの形式が不正です"),
        (_request(id="3"), "数値の形式が不正です（id）"),
        (_request(branch=None), "数値の形式が不正です（branch）"),
        (_request(price=1.5), "数値の形式が不正です（price）"),
        (_request(order=True), "数値の形式が不正です（order）"),
        (_request(name=None), "文字列の形式が不正です（name）"),
        (_request(memo=1), "文字列の形式が不正です（memo）"),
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
    del body["order"]

    res = lambda_function.lambda_handler({"body": json.dumps(body)}, None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "必須項目がありません（order）"}
    conn.connect_mock.assert_not_called()


def test_DBエラーは500で詳細を返さずロールバックして閉じる(env, conn, cur, caplog):
    # 最大branchの取得・UPDATE までは成功し、INSERT で失敗
    cur.execute.side_effect = [None, None, Exception('duplicate key value violates "sales_item_master_pkey"')]

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    assert "sales_item_master" not in res["body"]
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]
