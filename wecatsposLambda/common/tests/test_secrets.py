import http.client
import io
import json
import logging
import urllib.error
import urllib.request
from unittest import mock

import pytest

from common import secrets
from common.secrets import get_secret

DUMMY_SECRET = {"username": "dummy-user", "password": "dummy-password"}


def _ok_response():
    """拡張機能の正常な応答(with 文で使えて read() できるもの)"""
    return io.BytesIO(json.dumps({"SecretString": json.dumps(DUMMY_SECRET)}).encode())


def _http_error(code, body=b""):
    return urllib.error.HTTPError(
        secrets.SECRETS_EXTENSION_URL, code, "error", hdrs=None, fp=io.BytesIO(body)
    )


@pytest.fixture(autouse=True)
def no_sleep():
    with mock.patch.object(secrets.time, "sleep") as m:
        yield m


@pytest.fixture(autouse=True)
def session_token(monkeypatch):
    monkeypatch.setenv("AWS_SESSION_TOKEN", "dummy-token")


@pytest.fixture
def urlopen():
    with mock.patch.object(secrets._opener, "open") as m:
        yield m


def test_シークレットを取得できる(urlopen):
    urlopen.return_value = _ok_response()
    assert get_secret("dummy-secret", "ap-northeast-1") == DUMMY_SECRET

    request = urlopen.call_args.args[0]
    assert request.full_url == "http://localhost:2773/secretsmanager/get?secretId=dummy-secret"
    assert request.get_method() == "GET"
    # urllib はヘッダー名を capitalize して保持する
    assert request.get_header("X-aws-parameters-secrets-token") == "dummy-token"
    assert urlopen.call_args.kwargs["timeout"] == 2


def test_ARNはURLエンコードされる(urlopen):
    urlopen.return_value = _ok_response()
    get_secret("arn:aws:secretsmanager:ap-northeast-1:000000000000:secret:dummy", "ap-northeast-1")

    request = urlopen.call_args.args[0]
    assert request.full_url.endswith(
        "?secretId=arn%3Aaws%3Asecretsmanager%3Aap-northeast-1%3A000000000000%3Asecret%3Adummy"
    )


def test_プロキシを使わない():
    proxy_handlers = [h for h in secrets._opener.handlers if isinstance(h, urllib.request.ProxyHandler)]
    assert proxy_handlers
    assert all(h.proxies == {} for h in proxy_handlers)


def test_失敗したらバックオフ付きでリトライする(urlopen, no_sleep):
    urlopen.side_effect = [
        urllib.error.URLError(ConnectionRefusedError("not ready")),
        TimeoutError("timed out"),
        _ok_response(),
    ]
    assert get_secret("dummy-secret", "ap-northeast-1") == DUMMY_SECRET

    assert urlopen.call_count == 3
    assert [c.args[0] for c in no_sleep.call_args_list] == [0.2, 0.4]


@pytest.mark.parametrize(
    "error",
    [
        _http_error(400),
        http.client.RemoteDisconnected("closed"),
        http.client.IncompleteRead(b""),
        ConnectionResetError("reset"),
    ],
)
def test_HTTPエラーや切断もリトライする(urlopen, error):
    urlopen.side_effect = [error, _ok_response()]
    assert get_secret("dummy-secret", "ap-northeast-1") == DUMMY_SECRET
    assert urlopen.call_count == 2


def test_リトライ上限で例外を送出する(urlopen, no_sleep):
    urlopen.side_effect = urllib.error.URLError(ConnectionRefusedError("not ready"))
    with pytest.raises(RuntimeError):
        get_secret("dummy-secret", "ap-northeast-1", retries=3)

    assert urlopen.call_count == 3
    # 最後の試行の後は待たない
    assert no_sleep.call_count == 2


def test_ログにシークレットの中身を出さない(urlopen, caplog):
    # SecretString が JSON でない場合(パース失敗)
    not_json = io.BytesIO(json.dumps({"SecretString": "dummy-password-not-json"}).encode())
    # エラー応答の本文
    error = _http_error(500, b"dummy-password-in-body")
    urlopen.side_effect = [not_json, error, _ok_response()]

    with caplog.at_level(logging.DEBUG):
        assert get_secret("dummy-secret", "ap-northeast-1") == DUMMY_SECRET

    assert "dummy-password" not in caplog.text
    assert "status=500" in caplog.text
