from unittest import mock

import pytest

from common import db

DUMMY_SECRET = {"username": "dummy-user", "password": "dummy-password"}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("DB_HOST", "db.example.invalid")
    monkeypatch.setenv("DB_NAME", "dummy_db")
    monkeypatch.setenv("SECRET_MANAGER_NAME", "dummy-secret")
    monkeypatch.delenv("DB_PORT", raising=False)
    monkeypatch.delenv("AWS_REGION", raising=False)


@pytest.fixture
def get_secret():
    with mock.patch.object(db, "get_secret", return_value=DUMMY_SECRET) as m:
        yield m


def test_connect_は環境変数とシークレットで接続する(env, get_secret):
    with mock.patch.object(db.psycopg2, "connect") as m:
        conn = db.connect()

    assert conn is m.return_value
    get_secret.assert_called_once_with("dummy-secret", "ap-northeast-1")
    m.assert_called_once_with(
        host="db.example.invalid",
        port="5432",
        dbname="dummy_db",
        user="dummy-user",
        password="dummy-password",
        connect_timeout=5,
    )


def test_connect_はDB_PORTとAWS_REGIONを使う(env, get_secret, monkeypatch):
    monkeypatch.setenv("DB_PORT", "15432")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    with mock.patch.object(db.psycopg2, "connect") as m:
        db.connect()

    get_secret.assert_called_once_with("dummy-secret", "us-east-1")
    assert m.call_args.kwargs["port"] == "15432"


def test_get_connection_は正常終了時に閉じる(env, get_secret):
    with mock.patch.object(db.psycopg2, "connect") as m:
        with db.get_connection() as conn:
            assert conn is m.return_value
    m.return_value.close.assert_called_once()


def test_get_connection_は例外時も閉じる(env, get_secret):
    with mock.patch.object(db.psycopg2, "connect") as m:
        with pytest.raises(ValueError):
            with db.get_connection():
                raise ValueError("業務処理のエラー")
    m.return_value.close.assert_called_once()
    m.return_value.commit.assert_not_called()
