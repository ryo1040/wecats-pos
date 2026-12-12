"""レスポンス生成"""

import json
from datetime import date, datetime
from decimal import Decimal


def json_serial(obj):
    """json.dumps の default 用。date / datetime / Decimal を JSON 化できる形に変換する"""
    # datetime は date のサブクラスなので、どちらも isoformat で文字列にする
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    # SUM() などの結果は Decimal になるため、整数値なら int、それ以外は float にする
    if isinstance(obj, Decimal):
        if obj == obj.to_integral_value():
            return int(obj)
        return float(obj)
    raise TypeError(f"Type {type(obj).__name__} is not JSON serializable")


def response(status_code, body):
    """API Gateway(プロキシ統合)向けのレスポンスを返す"""
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False, default=json_serial),
    }
