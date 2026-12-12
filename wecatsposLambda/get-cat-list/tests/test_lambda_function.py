import json
import logging
from datetime import date
from unittest import mock

import pytest
from psycopg2 import sql

import lambda_function
from common import db

COLUMNS = ["id", "name", "pic", "birthday"]


def _body(res):
    return json.loads(res["body"])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "cat_info")
    monkeypatch.setenv("S3_BUCKET", "dummy-bucket")
    monkeypatch.delenv("AWS_REGION", raising=False)


@pytest.fixture
def context():
    return mock.Mock(aws_request_id="dummy-request-id")


@pytest.fixture
def conn():
    """DB 接続のモック(common.db.connect を差し替える)"""
    conn = mock.MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.description = [(name,) for name in COLUMNS]
    cur.fetchall.return_value = []
    with mock.patch.object(db, "connect", return_value=conn):
        yield conn


@pytest.fixture
def cur(conn):
    return conn.cursor.return_value.__enter__.return_value


@pytest.fixture
def s3():
    with mock.patch.object(lambda_function.boto3, "client") as m:
        client = m.return_value
        client.generate_presigned_url.side_effect = (
            lambda op, Params, ExpiresIn: f"https://signed.example/{Params['Key']}?X-Amz-Signature=dummy"
        )
        yield client


def test_猫の一覧を返す(env, context, conn, cur, s3):
    cur.fetchall.return_value = [
        (1, "たま", "cats/1.jpg", date(2020, 4, 1)),
        (2, "みけ", "s3://dummy-bucket/cats/2.jpg", None),
        (3, "くろ", "https://dummy-bucket.s3.ap-northeast-1.amazonaws.com/cats/3%20a.jpg", None),
        (4, "しろ", "https://signed.example/x?X-Amz-Signature=already", None),
        (5, "とら", "  ", None),
    ]

    res = lambda_function.lambda_handler({}, context)

    assert res["statusCode"] == 200
    assert res["headers"] == {"Content-Type": "application/json"}
    assert "たま" in res["body"]  # ensure_ascii=False
    assert _body(res) == {
        "status": 0,
        "catInfo": [
            {"id": 1, "name": "たま", "pic": "https://signed.example/cats/1.jpg?X-Amz-Signature=dummy", "birthday": "2020-04-01"},
            {"id": 2, "name": "みけ", "pic": "https://signed.example/cats/2.jpg?X-Amz-Signature=dummy", "birthday": None},
            {"id": 3, "name": "くろ", "pic": "https://signed.example/cats/3 a.jpg?X-Amz-Signature=dummy", "birthday": None},
            {"id": 4, "name": "しろ", "pic": "https://signed.example/x?X-Amz-Signature=already", "birthday": None},
            {"id": 5, "name": "とら", "pic": None, "birthday": None},
        ],
    }
    s3.generate_presigned_url.assert_any_call(
        "get_object", Params={"Bucket": "dummy-bucket", "Key": "cats/1.jpg"}, ExpiresIn=3600
    )
    conn.close.assert_called_once()


def test_テーブル名はIdentifierで埋め込む(env, context, cur, s3, monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "public.cat_info")

    lambda_function.lambda_handler({}, context)

    expected = sql.SQL("SELECT * FROM {} WHERE retire_flg = false ORDER BY id;").format(
        sql.Identifier("public", "cat_info")
    )
    cur.execute.assert_called_once_with(expected)


def test_署名付きURLの作成に失敗した行はpicがNoneになる(env, context, cur, s3):
    cur.fetchall.return_value = [(1, "たま", "cats/1.jpg", None)]
    s3.generate_presigned_url.side_effect = Exception("presign error")

    res = lambda_function.lambda_handler({}, context)

    assert res["statusCode"] == 200
    assert _body(res)["catInfo"][0]["pic"] is None


def test_TABLE_NAMEが不正なら500で接続しない(env, context, conn, monkeypatch, caplog):
    monkeypatch.setenv("TABLE_NAME", "cat_info; DROP TABLE x")

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler({}, context)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    conn.cursor.assert_not_called()
    assert [r.levelname for r in caplog.records] == ["ERROR"]


def test_DBエラーは500で詳細を返さず接続を閉じる(env, context, conn, cur, s3, caplog):
    cur.execute.side_effect = Exception("relation cat_info does not exist")

    with caplog.at_level(logging.WARNING):
        res = lambda_function.lambda_handler({}, context)

    assert res["statusCode"] == 500
    assert _body(res) == {"error": "Internal server error"}
    assert "cat_info" not in res["body"]
    conn.close.assert_called_once()
    assert [r.levelname for r in caplog.records] == ["ERROR"]
