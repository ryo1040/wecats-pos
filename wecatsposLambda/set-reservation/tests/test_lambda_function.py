"""set-reservation のテスト

Windows で実行する場合、ZoneInfo("Asia/Tokyo") のために tzdata が必要(pip install tzdata)。
"""

import datetime
import json
import logging
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from psycopg2 import sql

import lambda_function
from common import db

COLUMNS = ["id", "name", "date", "total_amount", "delete_flg"]
ROW = (21, "夜猫カフェ予約名ダミー様", datetime.date(2026, 12, 12), 3000, False)


def _today():
    # Lambda と同じ方法で「今日」を求める
    return datetime.datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()


def _request(**overrides):
    """アプリ(PostReservationNightRequestParam)と同じ形のリクエスト。id=-1 は新規登録"""
    body = {
        "id": -1,
        "branch": 0,
        "reservationType": 1,
        "date": "2026-12-24",
        "name": "予約名ダミー",
        "tel": "000-0000-0000",
        "count": 2,
        "price": 3000,
        "memo": "メモダミー",
        "visitorHistoryId": -1,
    }
    body.update(overrides)
    return {"body": json.dumps(body, ensure_ascii=False)}


def _body(res):
    return json.loads(res["body"])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TABLE_NAME_1", "reservation")
    monkeypatch.setenv("TABLE_NAME_2", "visitor_history")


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
    # 1回目: reservation の最大id、2回目: visitor_history の最大id
    cur.fetchone.side_effect = [(5,), (20,)]
    cur.description = [(name,) for name in COLUMNS]
    cur.fetchall.return_value = [ROW]
    # UPDATE で更新された件数
    cur.rowcount = 1
    return cur


def _params(cur):
    """execute に渡したパラメーターの一覧(パラメーターなしは None)"""
    return [c.args[1] if len(c.args) > 1 else None for c in cur.execute.call_args_list]


EXPECTED_GUEST_INFO = [
    {"id": 21, "name": "夜猫カフェ予約名ダミー様", "date": "2026-12-12", "total_amount": 3000, "delete_flg": False},
]


def test_夜猫カフェの新規予約はvisitor_historyにも登録する(env, conn, cur):
    res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 200
    assert _body(res) == {"status": 0, "guestInfo": EXPECTED_GUEST_INFO}
    today = _today()
    assert _params(cur) == [
        None,
        # reservation: 最大id + 1、branch は 1 固定
        (6, 1, 1, "2026-12-24", "予約名ダミー", "000-0000-0000", 2, 3000, "メモダミー"),
        None,
        # visitor_history: 最大id + 1、日付は今日
        (21, "false", -1, "夜猫カフェ予約名ダミー様", 2, 0, today, "false", "false",
         "23:59", "23:59", 0, 0, 0, 0, 0, 3000,
         "ご利用日: 2026-12-24,メモダミー,reservation_id: 6branch: 1", "false", "false"),
        (today,),
    ]
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_夜猫カフェ以外の新規予約はreservationだけに登録する(env, conn, cur):
    res = lambda_function.lambda_handler(_request(reservationType=2), None)

    assert res["statusCode"] == 200
    params = _params(cur)
    assert len(params) == 3
    assert params[2] == (_today(),)
    conn.commit.assert_called_once()


def test_夜猫カフェの予約更新(env, conn, cur):
    res = lambda_function.lambda_handler(
        _request(id=6, branch=1, count=3, price=4500, visitorHistoryId=21), None
    )

    assert res["statusCode"] == 200
    assert _params(cur) == [
        # 既存のbranchを削除済みにして、branch + 1 で登録する
        (6, 1),
        (6, 2, 1, "2026-12-24", "予約名ダミー", "000-0000-0000", 3, 4500, "メモダミー"),
        # visitor_history の名前・人数・金額を更新する
        ("夜猫カフェ予約名ダミー様", 3, 4500, 21),
        (_today(),),
    ]
    cur.fetchone.assert_not_called()
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_存在しない予約の更新は400でcommitしない(env, conn, cur, caplog):
    cur.rowcount = 0

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(id=999, branch=1, visitorHistoryId=21), None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "対象の予約が見つかりません。画面を更新してから、もう一度お試しください。"}
    # reservation の UPDATE だけ実行する
    assert len(cur.execute.call_args_list) == 1
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_来店情報が存在しない予約更新は400で予約の変更もcommitしない(env, conn, cur, caplog):
    # 1回目: reservation の UPDATE は1件、2回目: visitor_history の UPDATE は0件
    type(cur).rowcount = mock.PropertyMock(side_effect=[1, 0])

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(id=6, branch=1, visitorHistoryId=-1), None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "対象の来店情報が見つかりません。画面を更新してから、もう一度お試しください。"}
    # reservation の UPDATE・INSERT と visitor_history の UPDATE まで実行し、一覧は取得しない
    assert len(cur.execute.call_args_list) == 3
    # reservation の変更も含めて commit しない(close でロールバックされる)
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_visitor_historyの登録に失敗したら予約もcommitしない(env, conn, cur, caplog):
    # reservation の MAX・INSERT、visitor_history の MAX までは成功し、visitor_history の INSERT で失敗
    cur.execute.side_effect = [None, None, None, Exception("visitor_history insert error")]

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]


def test_テーブル名はIdentifierで埋め込む(env, conn, cur, monkeypatch):
    monkeypatch.setenv("TABLE_NAME_1", "public.reservation")
    monkeypatch.setenv("TABLE_NAME_2", "public.visitor_history")

    lambda_function.lambda_handler(_request(), None)

    calls = cur.execute.call_args_list
    assert calls[0].args[0] == sql.SQL("SELECT COALESCE(MAX(id), 0) FROM {}").format(
        sql.Identifier("public", "reservation")
    )
    assert calls[4].args[0] == sql.SQL("SELECT * FROM {} WHERE date = %s AND delete_flg = false;").format(
        sql.Identifier("public", "visitor_history")
    )
    # f-string で埋め込んだ文字列の SQL は使わない
    assert not any(isinstance(c.args[0], str) for c in calls)


@pytest.mark.parametrize("overrides", [{}, {"id": 6, "branch": 1, "visitorHistoryId": 21}])
def test_ログに顧客情報を出さない(env, conn, cur, capsys, caplog, overrides):
    with caplog.at_level(logging.DEBUG):
        lambda_function.lambda_handler(_request(**overrides), None)

    logs = capsys.readouterr().out + caplog.text
    assert "予約名ダミー" not in logs
    assert "000-0000-0000" not in logs
    assert "メモダミー" not in logs


@pytest.mark.parametrize(
    "event, message",
    [
        ({"body": "{invalid"}, "リクエストの JSON が不正です"),
        ({"body": "[]"}, "リクエストの形式が不正です"),
        (_request(date=""), "ご利用日を選択してください"),
        (_request(date="2026/12/24"), "日付の形式が不正です（2026/12/24）"),
        (_request(date=None), "日付の形式が不正です（None）"),
        (_request(id="6"), "数値の形式が不正です（id）"),
        (_request(count=True), "数値の形式が不正です（count）"),
        (_request(price=1.5), "数値の形式が不正です（price）"),
        (_request(name=None), "文字列の形式が不正です（name）"),
        (_request(tel=9000000000), "文字列の形式が不正です（tel）"),
        (_request(memo=None), "文字列の形式が不正です（memo）"),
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
    del body["visitorHistoryId"]

    res = lambda_function.lambda_handler({"body": json.dumps(body)}, None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "必須項目がありません（visitorHistoryId）"}
    conn.connect_mock.assert_not_called()


def test_DBエラーは500で詳細を返さず閉じる(env, conn, cur, caplog):
    cur.execute.side_effect = [None, Exception('relation "reservation" does not exist')]

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler(_request(), None)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    assert "reservation" not in res["body"]
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]
