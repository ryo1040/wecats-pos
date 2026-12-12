import os
from datetime import datetime

from psycopg2 import sql

from common.db import get_connection
from common.errors import ValidationError
from common.handler import api_handler

# 整数で受け取る項目（リクエストのキー）
INT_KEYS = ["catId", "careType"]

def validate_request(data):
    """リクエストの入力チェック。不正な場合は ValidationError（400）を送出する

    メッセージはアプリのアラートにそのまま表示される。
    """
    if not isinstance(data, dict):
        raise ValidationError("リクエストの形式が不正です")

    for key in [*INT_KEYS, "careDate", "memo"]:
        if key not in data:
            raise ValidationError(f"必須項目がありません（{key}）")

    # catId・careType は整数（true/false は数値として扱わない）
    for key in INT_KEYS:
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError(f"数値の形式が不正です（{key}）")

    # 日付は先頭が yyyy-MM-dd 形式
    # （メモの編集時は一覧 API が返した値をそのまま送ってくるため、時刻付きでも受け付ける）
    care_date = data["careDate"]
    try:
        if not isinstance(care_date, str):
            raise TypeError
        datetime.strptime(care_date[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValidationError(f"日付の形式が不正です（{care_date}）") from None

    if data["memo"] is not None and not isinstance(data["memo"], str):
        raise ValidationError("メモの形式が不正です")

# エラー時の 400 / 500 レスポンスとログ出力は api_handler が行う
@api_handler
def lambda_handler(data, event, context):
    validate_request(data)

    cat_id = data["catId"]
    care_type = data["careType"]
    care_date = data["careDate"]
    memo = data["memo"]

    print("cat_id:", cat_id, "care_type:", care_type, "care_date:", care_date, "memo:", memo)

    # テーブル名は sql.Identifier で埋め込む（schema.table 形式にも対応）
    table_name = os.environ['TABLE_NAME']
    table = sql.Identifier(*table_name.split("."))

    # 接続は with を抜けると必ず閉じる（commit 前に失敗した場合はロールバックされる）
    with get_connection() as conn:
        with conn.cursor() as cur:
            # 削除有無に関わらず最大branchを取得
            cur.execute(sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE cat_id = %s AND care_type = %s").format(table), (cat_id, care_type,))
            max_branch = cur.fetchone()[0]
            insert_branch = max_branch + 1

            # 削除されていない最大branchを取得
            cur.execute(sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE cat_id = %s AND care_type = %s AND delete_flg = false").format(table), (cat_id, care_type,))
            update_branch = cur.fetchone()[0]

            if update_branch > 0:
                print("Update delete_flg")
                # 既存レコードのdelete_flgをtrueに更新
                query = sql.SQL("""
                UPDATE {}
                SET delete_flg = true
                WHERE cat_id = %s AND care_type = %s AND branch = %s
                """).format(table)
                cur.execute(query, (cat_id, care_type, update_branch))

            print("Insert")
            # INSERT
            query = sql.SQL("""
            INSERT INTO {} (cat_id, care_type, branch, care_date, memo)
            VALUES (%s, %s, %s, %s, %s)
            """).format(table)
            cur.execute(query, (cat_id, care_type, insert_branch, care_date, memo))
            conn.commit()
            print("Insert Complete")

            # care info listを取得（猫ごとに最新の1件）
            query = """
                SELECT
                    cch.cat_id,
                    c.name as cat_name,
                    cch.care_type,
                    cch.branch,
                    cch.care_date,
                    cch.memo
                FROM (
                    SELECT
                        cat_id,
                        care_type,
                        branch,
                        care_date,
                        memo,
                        ROW_NUMBER() OVER (
                            PARTITION BY cat_id
                            ORDER BY care_date DESC
                        ) as rn
                    FROM cats_care_history
                    WHERE care_type = %s
                    AND delete_flg = FALSE
                ) AS cch
                LEFT JOIN cats AS c ON cch.cat_id = c.id
                WHERE cch.rn = 1
                ORDER BY cch.cat_id;"""
            cur.execute(query, (care_type,))
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

    # レコードを辞書リストに変換
    result = [dict(zip(columns, row)) for row in rows]

    return {
        "status": 0,
        "careInfoEntity": result
    }
