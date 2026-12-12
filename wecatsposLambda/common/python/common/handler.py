"""API Gateway 経由の Lambda 用のエラー処理デコレーター

API Gateway 以外(EventBridge / S3 / 直接呼び出しなど)がトリガーの Lambda には使わないこと。
"""

import functools
import json
import logging

from common.errors import ValidationError
from common.response import response

logger = logging.getLogger(__name__)

INTERNAL_SERVER_ERROR_MESSAGE = "Internal server error"


def parse_body(event):
    """リクエストの入力を取り出す

    event["body"] が文字列なら JSON としてパースする。body がない場合は event 自体を入力として扱う。
    """
    body = event.get("body") if isinstance(event, dict) else None
    if body is None:
        return event
    if isinstance(body, str):
        try:
            return json.loads(body)
        except json.JSONDecodeError as e:
            raise ValidationError("リクエストの JSON が不正です") from e
    return body


def api_handler(func):
    """業務処理の関数をラップし、API Gateway 向けのレスポンスに変換する

    ラップする関数は func(data, event, context) の形で、レスポンス本文(dict など)を返す。
        - 成功時: 200
        - ValidationError: logger.warning で記録し、400({"message": 例外の文言})
          文言はアプリにそのまま表示されるため、利用者向けの日本語で書くこと
        - それ以外の例外: logger.exception で記録し、500({"error": "Internal server error"})

        @api_handler
        def lambda_handler(data, event, context):
            ...
            return {"status": "success", ...}
    """

    @functools.wraps(func)
    def wrapper(event, context):
        try:
            data = parse_body(event)
            return response(200, func(data, event, context))
        except ValidationError as e:
            logger.warning("入力エラー: %s", e)
            return response(400, {"message": str(e)})
        except Exception:
            # 例外の詳細はログにのみ出し、レスポンスには含めない
            logger.exception("想定外のエラーが発生しました")
            # 500 はあえて "message" ではなく "error" キーで返す。
            # アプリ(APIErrorResponse)は "message" があるとその文言をそのまま表示し、
            # ないときは既定の「サーバエラーが発生しました。」を表示するため。
            # 400 は ValidationError の文言をアプリに表示させたいので "message" のまま。
            return response(500, {"error": INTERNAL_SERVER_ERROR_MESSAGE})

    return wrapper
