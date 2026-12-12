import json
import logging
from datetime import date, datetime
from unittest import mock

import pytest
from psycopg2 import sql

import lambda_function
from common import db

COLUMNS = ["id", "cat_id", "date", "reason", "treatment", "created_at"]
ROW = (6, 3, date(2026, 12, 12), "ワクチン", "3種混合", datetime(2026, 12, 12, 10, 0, 0))


def _request(**overrides):
    """アプリ(PostMedicalHistoryRequestParam)と同じ形のリクエスト。id=-1 は新規登録"""
    body = {
        "id": -1,
        "catId": 3,
        "date": "2026-12-12",
        "reason": "ワクチン",
        "treatment": "3種混合",
    }
    body.update(overrides)
    return {"body": json.dumps(body, ensure_ascii=False)}


def _body(res):
    return json.loads(res["body"])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "medical_history")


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
    # 最大id
    cur.fetchone.return_value = (5,)
    cur.description = [(name,) for name in COLUMNS]
    cur.fetchall.return_value = [ROW]
    # UPDATE で更新された件数
    cur.rowcount = 1
    return cur


def _params(cur):
    """execute に渡したパラメーターの一覧(パラメーターなしは None)"""
    return [c.args[1] if len(c.args) > 1 else None for c in cur.execute.call_args_list]


EXPECTED_HISTORY = [
    {"id": 6, "cat_id": 3, "date": "2026-12-12", "reason": "ワクチン", "treatment": "3種混合",
     "created_at": "2026-12-12T10:00:00"},
]


def test_新規登録して猫の病歴一覧を返す(env, conn, cur):
    res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 200
    assert "ワクチン" in res["body"]  # ensure_ascii=False
    assert _body(res) == {"status": 0, "medicalHistory": EXPECTED_HISTORY}
    assert _params(cur) == [
        None,
        # 最大id + 1 で登録する
        (6, 3, "2026-12-12", "ワクチン", "3種混合"),
        (3,),
    ]
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_idが指定されていれば更新する(env, conn, cur):
    res = lambda_function.lambda_handler(_request(id=6, treatment="5種混合"), None)

    assert res["statusCode"] == 200
    assert _params(cur) == [
        (3, "2026-12-12", "ワクチン", "5種混合", 6),
        (3,),
    ]
    cur.fetchone.assert_not_called()
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_存在しないidの更新は400でcommitしない(env, conn, cur, caplog):
    cur.rowcount = 0

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(id=999), None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "対象の病歴が見つかりません。画面を更新してから、もう一度お試しください。"}
    # UPDATE だけ実行し、一覧は取得しない
    assert len(cur.execute.call_args_list) == 1
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_テーブル名はIdentifierで埋め込む(env, conn, cur, monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "public.medical_history")

    lambda_function.lambda_handler(_request(), None)

    table = sql.Identifier("public", "medical_history")
    calls = cur.execute.call_args_list
    assert calls[0].args[0] == sql.SQL("SELECT COALESCE(MAX(id), 0) FROM {}").format(table)
    assert calls[2].args[0] == sql.SQL("SELECT * FROM {} WHERE cat_id = %s ORDER BY id").format(table)
    # f-string で埋め込んだ文字列の SQL は使わない
    assert not any(isinstance(c.args[0], str) for c in calls)


def test_treatmentはnullでもよい(env, conn, cur):
    res = lambda_function.lambda_handler(_request(treatment=None), None)
    assert res["statusCode"] == 200


@pytest.mark.parametrize(
    "event, message",
    [
        ({"body": "{invalid"}, "リクエストの JSON が不正です"),
        ({"body": "[]"}, "リクエストの形式が不正です"),
        (_request(date="2026/12/12"), "日付の形式が不正です（2026/12/12）"),
        (_request(date=None), "日付の形式が不正です（None）"),
        (_request(id="6"), "数値の形式が不正です（id）"),
        (_request(catId=True), "数値の形式が不正です（catId）"),
        (_request(reason=None), "概要の形式が不正です"),
        (_request(treatment=1), "詳細の形式が不正です"),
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
    del body["catId"]

    res = lambda_function.lambda_handler({"body": json.dumps(body)}, None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "必須項目がありません（catId）"}
    conn.connect_mock.assert_not_called()


def test_DBエラーは500で詳細を返さずロールバックして閉じる(env, conn, cur, caplog):
    cur.execute.side_effect = [None, Exception('relation "medical_history" does not exist')]

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    assert "medical_history" not in res["body"]
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]
