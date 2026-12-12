import os
import calendar
from datetime import datetime
import logging

from psycopg2 import sql

from common.db import get_connection
from common.errors import ValidationError
from common.handler import api_handler

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# 整数で受け取る項目（リクエストのキー）
INT_KEYS = [
    "tenThousandYenCount",
    "fiveThousandYenCount",
    "twoThousandYenCount",
    "oneThousandYenCount",
    "fiveHundredYenCount",
    "oneHundredYenCount",
    "fiftyYenCount",
    "tenYenCount",
    "fiveYenCount",
    "oneYenCount",
    "exportAmount",
    "ticketAmount",
    "totalAmount",
]

def validate_request(data):
    """リクエストの入力チェック。不正な場合は ValidationError（400）を送出する

    メッセージはアプリのアラートにそのまま表示される。
    """
    if not isinstance(data, dict):
        raise ValidationError("リクエストの形式が不正です")

    for key in ["date", *INT_KEYS, "memo"]:
        if key not in data:
            raise ValidationError(f"必須項目がありません（{key}）")

    # 日付は yyyy-MM-dd 形式
    try:
        datetime.strptime(data["date"], "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValidationError(f"日付の形式が不正です（{data['date']}）") from None

    # 枚数・金額は整数（true/false は数値として扱わない）
    for key in INT_KEYS:
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError(f"数値の形式が不正です（{key}）")

    if data["memo"] is not None and not isinstance(data["memo"], str):
        raise ValidationError("メモの形式が不正です")

# エラー時の 400 / 500 レスポンスとログ出力は api_handler が行う
@api_handler
def lambda_handler(data, event, context):
    validate_request(data)

    date = data["date"]
    tenthousandyen_count = data["tenThousandYenCount"]
    fivethousandyen_count = data["fiveThousandYenCount"]
    twothousandyen_count = data["twoThousandYenCount"]
    onethousandyen_count = data["oneThousandYenCount"]
    fivehundredyen_count = data["fiveHundredYenCount"]
    onehundredyen_count = data["oneHundredYenCount"]
    fiftyyen_count = data["fiftyYenCount"]
    tenyen_count = data["tenYenCount"]
    fiveyen_count = data["fiveYenCount"]
    oneyen_count = data["oneYenCount"]
    export_amount = data["exportAmount"]
    ticket_amount = data["ticketAmount"]
    total_amount = data["totalAmount"]
    memo = data["memo"]

    logger.info(f"date: {date}")

    # テーブル名は sql.Identifier で埋め込む（schema.table 形式にも対応）
    table_name = os.environ['TABLE_NAME']
    table = sql.Identifier(*table_name.split("."))

    # 接続は with を抜けると必ず閉じる（commit 前に失敗した場合はロールバックされる）
    with get_connection() as conn:
        with conn.cursor() as cur:
            # 削除有無に関わらず最大branchを取得
            cur.execute(sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE date = %s").format(table), (date,))
            max_branch = cur.fetchone()[0]
            insert_branch = max_branch + 1

            # 削除されていない最大branchを取得
            cur.execute(sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE date = %s AND delete_flg = false").format(table), (date,))
            update_branch = cur.fetchone()[0]

            if update_branch > 0:
                logger.info("Update delete_flg")
                # 既存レコードのdelete_flgをtrueに更新
                query = sql.SQL("""
                UPDATE {}
                SET delete_flg = true
                WHERE date = %s AND branch = %s
                """).format(table)
                cur.execute(query, (date, update_branch))

            logger.info("Insert")
            # INSERT
            query = sql.SQL("""
            INSERT INTO {} (date, branch, tenthousandyen_count, fivethousandyen_count, twothousandyen_count, onethousandyen_count, fivehundredyen_count, onehundredyen_count, fiftyyen_count, tenyen_count, fiveyen_count, oneyen_count, ticket_amount, export_amount, total_amount, memo)
            VALUES (%s, %s,%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """).format(table)
            cur.execute(query, (date, insert_branch, tenthousandyen_count, fivethousandyen_count, twothousandyen_count, onethousandyen_count, fivehundredyen_count, onehundredyen_count, fiftyyen_count, tenyen_count, fiveyen_count, oneyen_count, ticket_amount, export_amount, total_amount, memo))
            conn.commit()

            # denomination listを取得
            # yyyy/mmから文字列形式の日付範囲を作成
            year, month, day = map(int, date.split('-'))

            date_first_str = f"{year:04d}-{month:02d}-01"
            last_day = calendar.monthrange(year, month)[1]
            date_last_str = f"{year:04d}-{month:02d}-{last_day:02d}"

            logger.info(f"Date range: {date_first_str} to {date_last_str}")

            query = """
                SELECT
                    d.date,
                    d.branch,
                    d.tenthousandyen_count,
                    d.fivethousandyen_count,
                    d.twothousandyen_count,
                    d.onethousandyen_count,
                    d.fivehundredyen_count,
                    d.onehundredyen_count,
                    d.fiftyyen_count,
                    d.tenyen_count,
                    d.fiveyen_count,
                    d.oneyen_count,
                    d.ticket_amount,
                    d.export_amount,
                    d.total_amount,
                    d.memo,
                    COALESCE(v.total_amount_sum, 0) AS daily_sales_amount
                FROM denomination d
                LEFT JOIN (
                    SELECT date, SUM(total_amount) AS total_amount_sum
                    FROM visitor_history
                    WHERE date BETWEEN %s AND %s
                    GROUP BY date
                ) v ON v.date = d.date::date
                WHERE d.date::date BETWEEN %s AND %s
                AND d.delete_flg = FALSE
                ORDER BY d.date::date, d.branch;"""
            cur.execute(query, (date_first_str, date_last_str, date_first_str, date_last_str))
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

    # レコードを辞書リストに変換
    result = [dict(zip(columns, row)) for row in rows]

    return {
        "status": 0,
        "denominationEntity": result
    }
