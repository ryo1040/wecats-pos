"""Secrets Manager からのシークレット取得

Lambda 拡張機能(AWS Parameters and Secrets Lambda Extension)経由で取得する。
拡張機能側にキャッシュがあるため、ここでは独自のキャッシュは持たない。

標準ライブラリの urllib.request のみを使う(requests には依存しない)。
"""

import http.client
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

# Lambda 拡張機能のエンドポイント
SECRETS_EXTENSION_URL = "http://localhost:2773/secretsmanager/get"
# リクエストのタイムアウト(秒)
REQUEST_TIMEOUT = 2
# リトライ時のバックオフの基準(秒)。0.2, 0.4, 0.8... と倍にしていく
BACKOFF_BASE = 0.2

# localhost への通信が環境変数 HTTP_PROXY などでプロキシに向かわないよう、プロキシを使わない opener を使う
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get_secret(secret_name, region_name, retries=3):
    """シークレットを取得し、SecretString を JSON としてパースした dict を返す

    コールドスタート直後は拡張機能が未起動のことがあるため、失敗したらバックオフ付きでリトライする。
    retries は試行回数の上限(1 以上)。すべて失敗した場合は RuntimeError を送出する。
    ログにシークレットの中身(レスポンス本文を含む)は出さない。
    """
    query = urllib.parse.urlencode({"secretId": secret_name})
    request = urllib.request.Request(
        f"{SECRETS_EXTENSION_URL}?{query}",
        headers={"X-Aws-Parameters-Secrets-Token": os.environ.get("AWS_SESSION_TOKEN", "")},
        method="GET",
    )
    # region_name は現行コードとの互換のために受け取る(拡張機能は関数のリージョンを使う)
    attempts = max(1, retries)

    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            with _opener.open(request, timeout=REQUEST_TIMEOUT) as res:
                payload = json.loads(res.read())
            return json.loads(payload["SecretString"])
        # OSError: 接続失敗(URLError)、200 番台以外(HTTPError)、タイムアウト(TimeoutError)、切断など
        # http.client.HTTPException: 応答の途中切断など
        # ValueError / KeyError: 応答の JSON が不正、SecretString がない
        except (OSError, http.client.HTTPException, ValueError, KeyError) as e:
            last_error = e
            status = None
            if isinstance(e, urllib.error.HTTPError):
                status = e.code
                # 本文は読まずに閉じる(シークレットを含みうるため)
                e.close()
            logger.warning(
                "シークレットの取得に失敗しました (secret=%s, region=%s, attempt=%d/%d, error=%s, status=%s)",
                secret_name, region_name, attempt, attempts, type(e).__name__, status,
            )
            if attempt < attempts:
                time.sleep(BACKOFF_BASE * (2 ** (attempt - 1)))

    raise RuntimeError(
        f"シークレットを取得できませんでした (secret={secret_name}, error={type(last_error).__name__})"
    ) from last_error
