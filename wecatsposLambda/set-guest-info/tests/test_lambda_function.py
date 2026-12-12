import json
import logging
from datetime import date
from unittest import mock

import pytest
from psycopg2 import sql

import lambda_function
from common import db

COLUMNS = ["id", "name", "date", "enter_time", "left_time", "staying_flg", "delete_flg"]
ROW = (11, "たま", date(2026, 12, 12), "10:00", "", True, False)


def _request(**overrides):
    """アプリ(PostGuestInfoRequestParam)と同じ形のリクエスト。id=-1 は新規登録"""
    body = {
        "id": -1,
        "repeatFlag": False,
        "patternId": 1,
        "name": "たま",
        "date": "2026-12-12",
        "holidayFlag": False,
        "kidsDayFlag": False,
        "enterTime": "10:00",
        "leftTime": "",
        "stayTime": 0,
        "adultCount": 2,
        "childCount": 1,
        "calcAmount": 0,
        "discountAmount": 0,
        "salesAmount": 0,
        "gachaAmount": 0,
        "totalAmount": 0,
        "stayingFlag": True,
        "memo": "テスト",
    }
    body.update(overrides)
    return {"body": json.dumps(body, ensure_ascii=False)}


def _body(res):
    return json.loads(res["body"])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "visitor_history")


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
    # 1回目: 最大id、2回目: INSERT の RETURNING id
    cur.fetchone.side_effect = [(10,), (11,)]
    cur.description = [(name,) for name in COLUMNS]
    cur.fetchall.return_value = [ROW]
    # UPDATE で更新された件数
    cur.rowcount = 1
    return cur


def _params(cur):
    """execute に渡したパラメーターの一覧(パラメーターなしは None)"""
    return [c.args[1] if len(c.args) > 1 else None for c in cur.execute.call_args_list]


EXPECTED_GUEST_INFO = [
    {"id": 11, "name": "たま", "date": "2026-12-12", "enter_time": "10:00", "left_time": "",
     "staying_flg": True, "delete_flg": False},
]


def test_新規登録して当日の一覧を返す(env, conn, cur):
    res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 200
    assert "たま" in res["body"]  # ensure_ascii=False
    assert _body(res) == {"status": 0, "guestInfo": EXPECTED_GUEST_INFO}
    assert _params(cur) == [
        None,
        # 最大id + 1 で登録する
        (11, False, 1, "たま", 2, 1, "2026-12-12", False, False,
         "10:00", "", 0, 0, 0, 0, 0, 0, "テスト", True, "false"),
        ("2026-12-12",),
    ]
    assert "INSERT INTO visitor_history" in cur.execute.call_args_list[1].args[0]
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_idが指定されていれば更新する(env, conn, cur):
    res = lambda_function.lambda_handler(
        _request(id=11, leftTime="11:30", stayTime=90, calcAmount=2000, totalAmount=2000, stayingFlag=False),
        None,
    )

    assert res["statusCode"] == 200
    assert _body(res) == {"status": 0, "guestInfo": EXPECTED_GUEST_INFO}
    assert _params(cur) == [
        (False, 1, "たま", 2, 1, "2026-12-12", False, False,
         "10:00", "11:30", 90, 2000, 0, 0, 0, 2000, "テスト", False, 11),
        ("2026-12-12",),
    ]
    assert "UPDATE visitor_history" in cur.execute.call_args_list[0].args[0]
    cur.fetchone.assert_not_called()
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_存在しないidの更新は400でcommitしない(env, conn, cur, caplog):
    cur.rowcount = 0

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(id=999), None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "対象の来店情報が見つかりません。一覧を更新してから、もう一度お試しください。"}
    # UPDATE だけ実行し、一覧は取得しない
    assert len(cur.execute.call_args_list) == 1
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["WARNING"]


@pytest.mark.parametrize("guest_id", [-1, 11])
def test_ログに顧客情報を出さない(env, conn, cur, capsys, caplog, guest_id):
    with caplog.at_level(logging.DEBUG):
        lambda_function.lambda_handler(_request(id=guest_id, name="顧客名ダミー", memo="メモダミー"), None)

    logs = capsys.readouterr().out + caplog.text
    assert "顧客名ダミー" not in logs
    assert "メモダミー" not in logs
    # 一覧の他のお客様の名前も出さない
    assert "たま" not in logs


def test_テーブル名はIdentifierで埋め込む(env, conn, cur, monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "public.visitor_history")

    lambda_function.lambda_handler(_request(), None)

    table = sql.Identifier("public", "visitor_history")
    calls = cur.execute.call_args_list
    assert calls[0].args[0] == sql.SQL("SELECT COALESCE(MAX(id), 0) FROM {}").format(table)
    assert calls[2].args[0] == sql.SQL("SELECT * FROM {} WHERE date = %s AND delete_flg = false;").format(table)


def test_memoはnullでもよい(env, conn, cur):
    res = lambda_function.lambda_handler(_request(memo=None), None)
    assert res["statusCode"] == 200


@pytest.mark.parametrize(
    "event, message",
    [
        ({"body": "{invalid"}, "リクエストの JSON が不正です"),
        ({"body": "[]"}, "リクエストの形式が不正です"),
        (_request(date="2026/12/12"), "日付の形式が不正です（2026/12/12）"),
        (_request(date=None), "日付の形式が不正です（None）"),
        (_request(id="11"), "数値の形式が不正です（id）"),
        (_request(adultCount=True), "数値の形式が不正です（adultCount）"),
        (_request(totalAmount=1.5), "数値の形式が不正です（totalAmount）"),
        (_request(stayingFlag="true"), "フラグの形式が不正です（stayingFlag）"),
        (_request(repeatFlag=1), "フラグの形式が不正です（repeatFlag）"),
        (_request(name=None), "文字列の形式が不正です（name）"),
        (_request(leftTime=0), "文字列の形式が不正です（leftTime）"),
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
    del body["kidsDayFlag"]

    res = lambda_function.lambda_handler({"body": json.dumps(body)}, None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "必須項目がありません（kidsDayFlag）"}
    conn.connect_mock.assert_not_called()


def test_DBエラーは500で詳細を返さずロールバックして閉じる(env, conn, cur, caplog):
    cur.execute.side_effect = [None, Exception('duplicate key value violates "visitor_history_pkey"')]

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    assert "visitor_history" not in res["body"]
    # commit 前に失敗したので commit せずに閉じる(close でロールバックされる)
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]
