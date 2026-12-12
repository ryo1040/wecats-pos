import json
import logging
from decimal import Decimal

from common.errors import ValidationError
from common.handler import api_handler


def _body(res):
    return json.loads(res["body"])


def test_bodyの文字列をJSONとしてパースする():
    @api_handler
    def handler(data, event, context):
        return {"received": data}

    res = handler({"body": json.dumps({"date": "2026-12-01"})}, None)
    assert res["statusCode"] == 200
    assert _body(res) == {"received": {"date": "2026-12-01"}}


def test_bodyがなければevent自体を入力にする():
    @api_handler
    def handler(data, event, context):
        return {"received": data}

    res = handler({"date": "2026-12-01"}, None)
    assert res["statusCode"] == 200
    assert _body(res) == {"received": {"date": "2026-12-01"}}


def test_成功時はDecimalも含めて200で返す():
    @api_handler
    def handler(data, event, context):
        return {"status": "success", "total": Decimal("3000")}

    res = handler({}, None)
    assert res["statusCode"] == 200
    assert _body(res) == {"status": "success", "total": 3000}


def test_JSON不正は400(caplog):
    @api_handler
    def handler(data, event, context):
        raise AssertionError("呼ばれないはず")

    with caplog.at_level(logging.WARNING):
        res = handler({"body": "{invalid"}, None)

    assert res["statusCode"] == 400
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_ValidationErrorは400でwarningログ(caplog):
    @api_handler
    def handler(data, event, context):
        raise ValidationError("date は必須です")

    with caplog.at_level(logging.WARNING):
        res = handler({}, None)

    assert res["statusCode"] == 400
    assert _body(res) == {"message": "date は必須です"}
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_想定外の例外は500で詳細を返さない(caplog):
    @api_handler
    def handler(data, event, context):
        raise RuntimeError("connection to db.internal failed")

    with caplog.at_level(logging.WARNING):
        res = handler({}, None)

    assert res["statusCode"] == 500
    # アプリに既定の文言を表示させるため、"message" キーは含めない
    assert _body(res) == {"error": "Internal server error"}
    assert "db.internal" not in res["body"]
    # スタックトレース付きの ERROR ログ
    assert [r.levelname for r in caplog.records] == ["ERROR"]
    assert caplog.records[0].exc_info is not None
