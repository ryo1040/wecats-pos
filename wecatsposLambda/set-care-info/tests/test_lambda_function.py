import json
import logging
from datetime import date
from unittest import mock

import pytest
from psycopg2 import sql

import lambda_function
from common import db

COLUMNS = ["cat_id", "cat_name", "care_type", "branch", "care_date", "memo"]
ROW = (3, "たま", 1, 3, date(2026, 12, 12), "")


def _request(**overrides):
    """アプリ(SetCareInfoRequestParam)と同じ形のリクエスト"""
    body = {"catId": 3, "careType": 1, "careDate": "2026-12-12", "memo": ""}
    body.update(overrides)
    return {"body": json.dumps(body, ensure_ascii=False)}


def _body(res):
    return json.loads(res["body"])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "cats_care_history")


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
    cur.fetchall.return_value = [ROW]
    return cur


def _params(cur):
    """execute に渡したパラメーターの一覧(パラメーターなしは None)"""
    return [c.args[1] if len(c.args) > 1 else None for c in cur.execute.call_args_list]


def test_お世話の記録を登録して一覧を返す(env, conn, cur):
    res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 200
    assert "たま" in res["body"]  # ensure_ascii=False
    assert _body(res) == {
        "status": 0,
        "careInfoEntity": [
            {"cat_id": 3, "cat_name": "たま", "care_type": 1, "branch": 3, "care_date": "2026-12-12", "memo": ""},
        ],
    }
    assert _params(cur) == [
        (3, 1),
        (3, 1),
        # 未削除の最大branchを削除済みにして、最大branch + 1 で登録する
        (3, 1, 2),
        (3, 1, 3, "2026-12-12", ""),
        # 一覧は同じお世話の種類で取得する
        (1,),
    ]
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_初めての記録はUPDATEしない(env, conn, cur):
    cur.fetchone.side_effect = [(0,), (0,)]

    lambda_function.lambda_handler(_request(), None)

    params = _params(cur)
    assert len(params) == 4
    assert params[2] == (3, 1, 1, "2026-12-12", "")


def test_メモ編集時の時刻付きの日付も受け付ける(env, conn, cur):
    res = lambda_function.lambda_handler(_request(careDate="2026-12-12T00:00:00", memo="爪切り済み"), None)

    assert res["statusCode"] == 200
    assert _params(cur)[3] == (3, 1, 3, "2026-12-12T00:00:00", "爪切り済み")


def test_memoはnullでもよい(env, conn, cur):
    res = lambda_function.lambda_handler(_request(memo=None), None)
    assert res["statusCode"] == 200


def test_テーブル名はIdentifierで埋め込む(env, conn, cur, monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "public.cats_care_history")

    lambda_function.lambda_handler(_request(), None)

    expected = sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE cat_id = %s AND care_type = %s").format(
        sql.Identifier("public", "cats_care_history")
    )
    assert cur.execute.call_args_list[0].args[0] == expected


@pytest.mark.parametrize(
    "event, message",
    [
        ({"body": "{invalid"}, "リクエストの JSON が不正です"),
        ({"body": "[]"}, "リクエストの形式が不正です"),
        (_request(catId="3"), "数値の形式が不正です（catId）"),
        (_request(careType=True), "数値の形式が不正です（careType）"),
        (_request(careDate="2026/12/12"), "日付の形式が不正です（2026/12/12）"),
        (_request(careDate=""), "日付の形式が不正です（）"),
        (_request(careDate=None), "日付の形式が不正です（None）"),
        (_request(memo=1), "メモの形式が不正です"),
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
    del body["careType"]

    res = lambda_function.lambda_handler({"body": json.dumps(body)}, None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "必須項目がありません（careType）"}
    conn.connect_mock.assert_not_called()


def test_DBエラーは500で詳細を返さずロールバックして閉じる(env, conn, cur, caplog):
    cur.execute.side_effect = [None, None, None, Exception('relation "cats_care_history" does not exist')]

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    assert "cats_care_history" not in res["body"]
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]
