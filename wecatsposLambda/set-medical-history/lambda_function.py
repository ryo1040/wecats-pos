import os
from datetime import datetime

from psycopg2 import sql

from common.db import get_connection
from common.errors import ValidationError
from common.handler import api_handler

# 整数で受け取る項目（リクエストのキー）
INT_KEYS = ["id", "catId"]

def validate_request(data):
    """リクエストの入力チェック。不正な場合は ValidationError（400）を送出する

    メッセージはアプリのアラートにそのまま表示される。
    """
    if not isinstance(data, dict):
        raise ValidationError("リクエストの形式が不正です")

    for key in ["date", *INT_KEYS, "reason", "treatment"]:
        if key not in data:
            raise ValidationError(f"必須項目がありません（{key}）")

    # 日付は yyyy-MM-dd 形式（アプリは yyyy/MM/dd を yyyy-MM-dd に変換して送る）
    try:
        datetime.strptime(data["date"], "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValidationError(f"日付の形式が不正です（{data['date']}）") from None

    # id・catId は整数（true/false は数値として扱わない）
    for key in INT_KEYS:
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError(f"数値の形式が不正です（{key}）")

    if not isinstance(data["reason"], str):
        raise ValidationError("概要の形式が不正です")

    if data["treatment"] is not None and not isinstance(data["treatment"], str):
        raise ValidationError("詳細の形式が不正です")

# エラー時の 400 / 500 レスポンスとログ出力は api_handler が行う
@api_handler
def lambda_handler(data, event, context):
    validate_request(data)

    id = data["id"]
    cat_id = data["catId"]
    date = data["date"]
    reason = data["reason"]
    treatment = data["treatment"]

    print("catID:", cat_id)
    print("date:", date)

    # テーブル名は sql.Identifier で埋め込む（schema.table 形式にも対応）
    table_name = os.environ['TABLE_NAME']
    table = sql.Identifier(*table_name.split("."))

    # 接続は with を抜けると必ず閉じる（commit 前に失敗した場合はロールバックされる）
    with get_connection() as conn:
        with conn.cursor() as cur:
            if id == -1:
                print("Insert")
                # 新規登録（INSERT）
                # 最大idを取得
                cur.execute(sql.SQL("SELECT COALESCE(MAX(id), 0) FROM {}").format(table))
                max_id = cur.fetchone()[0]
                new_id = max_id + 1
                print(new_id)

                # INSERT
                query = sql.SQL("""
                INSERT INTO {} (id, cat_id, date, reason, treatment)
                VALUES (%s, %s, %s, %s, %s)
                """).format(table)
                print(query)
                cur.execute(query, (new_id, cat_id, date, reason, treatment))
            else:
                print("Update")
                # 既存レコードをidで更新（UPDATE）
                query = sql.SQL("""
                UPDATE {}
                SET cat_id = %s,
                    date = %s,
                    reason = %s,
                    treatment = %s
                WHERE id = %s
                """).format(table)
                print(query)
                cur.execute(query, (cat_id, date, reason, treatment, id))
                # 指定のidが存在しない場合は、何も更新されないまま成功扱いにならないよう 400 を返す
                # （commit 前なので、接続を閉じるとロールバックされる）
                if cur.rowcount == 0:
                    raise ValidationError("対象の病歴が見つかりません。画面を更新してから、もう一度お試しください。")
            conn.commit()

            cur.execute(
                sql.SQL("SELECT * FROM {} WHERE cat_id = %s ORDER BY id").format(table),
                (cat_id,)
            )
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

    # レコードを辞書リストに変換
    result = [dict(zip(columns, row)) for row in rows]
    print(result)

    return {
        "status": 0,
        "medicalHistory": result
    }
