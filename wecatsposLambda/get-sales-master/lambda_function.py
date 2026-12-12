import os

from psycopg2 import sql

from common.db import get_connection
from common.handler import api_handler

# 商品マスタの一覧（{} にテーブル名を sql.Identifier で埋め込む）
QUERY = sql.SQL("""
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
    """)

# エラー時の 500 レスポンスとログ出力は api_handler が行う
# （GET のためリクエストの入力はない）
@api_handler
def lambda_handler(data, event, context):
    # テーブル名は sql.Identifier で埋め込む（schema.table 形式にも対応）
    table_name = os.environ['TABLE_NAME']
    table = sql.Identifier(*table_name.split("."))

    # 接続は with を抜けると必ず閉じる
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(QUERY.format(table))
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

    result = [dict(zip(columns, row)) for row in rows]
    print(f"Query result: {len(result)} records found")

    return {
        "status": 0,
        "salesMaster": result
    }
