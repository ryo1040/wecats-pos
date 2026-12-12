import os
import logging

from psycopg2 import sql

from common.db import get_connection
from common.errors import ValidationError
from common.handler import api_handler

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# 整数で受け取る項目（リクエストのキー）
INT_KEYS = ["id", "branch", "price", "order"]
# 文字列で受け取る項目
STR_KEYS = ["name", "memo"]

def validate_request(data):
    """リクエストの入力チェック。不正な場合は ValidationError（400）を送出する

    メッセージはアプリのアラートにそのまま表示される。
    """
    if not isinstance(data, dict):
        raise ValidationError("リクエストの形式が不正です")

    for key in [*INT_KEYS, *STR_KEYS]:
        if key not in data:
            raise ValidationError(f"必須項目がありません（{key}）")

    # id・branch・価格・表示順は整数（true/false は数値として扱わない）
    for key in INT_KEYS:
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError(f"数値の形式が不正です（{key}）")

    for key in STR_KEYS:
        if not isinstance(data[key], str):
            raise ValidationError(f"文字列の形式が不正です（{key}）")

# エラー時の 400 / 500 レスポンスとログ出力は api_handler が行う
@api_handler
def lambda_handler(data, event, context):
    validate_request(data)

    id = data["id"]
    branch = data["branch"]
    name = data["name"]
    price = data["price"]
    order = data["order"]
    memo = data["memo"]

    logger.info(f"name: {name}")

    # テーブル名は sql.Identifier で埋め込む（schema.table 形式にも対応）
    table_name = os.environ['TABLE_NAME']
    table = sql.Identifier(*table_name.split("."))

    # 接続は with を抜けると必ず閉じる（commit 前に失敗した場合はロールバックされる）
    with get_connection() as conn:
        with conn.cursor() as cur:
            if id == -1:
                # 新規登録時
                # idに最大id + 1、branch = 1をセットする
                cur.execute(sql.SQL("SELECT COALESCE(MAX(id), 0) FROM {}").format(table))
                id = cur.fetchone()[0] + 1
                branch = 1
            else:
                # 編集時
                # 削除されていない最大branchを取得
                cur.execute(sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE id = %s AND delete_flg = false").format(table), (id,))
                update_branch = cur.fetchone()[0]

                # 指定のidの商品が存在しない（削除済みを含む）場合は、新規登録にせず 400 を返す
                if update_branch == 0:
                    raise ValidationError("対象の商品が見つかりません。画面を更新してから、もう一度お試しください。")

                logger.info("Update delete_flg")
                # 既存レコードのdelete_flgをtrueに更新
                query = sql.SQL("""
                UPDATE {}
                SET delete_flg = true
                WHERE id = %s AND branch = %s
                """).format(table)
                cur.execute(query, (id, update_branch))

            logger.info("Insert")
            # INSERT
            query = sql.SQL("""
            INSERT INTO {} (id, branch, name, price, display_order, memo)
            VALUES (%s, %s, %s, %s, %s, %s)
            """).format(table)
            cur.execute(query, (id, branch, name, price, order, memo))
            conn.commit()

            query = sql.SQL("""
                SELECT
                    id,
                    branch,
                    name,
                    price,
                    display_order,
                    memo
                FROM {}
                WHERE delete_flg = FALSE
                ORDER BY display_order
                """).format(table)
            cur.execute(query)
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

    result = [dict(zip(columns, row)) for row in rows]
    print(f"Query result: {len(result)} records found")

    return {
        "status": 0,
        "salesMaster": result
    }
