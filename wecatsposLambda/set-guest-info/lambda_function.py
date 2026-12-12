import os
from datetime import datetime

from psycopg2 import sql

from common.db import get_connection
from common.errors import ValidationError
from common.handler import api_handler

# 整数で受け取る項目（リクエストのキー）
INT_KEYS = [
    "id",
    "patternId",
    "adultCount",
    "childCount",
    "stayTime",
    "calcAmount",
    "discountAmount",
    "salesAmount",
    "gachaAmount",
    "totalAmount",
]
# 真偽値で受け取る項目
BOOL_KEYS = ["repeatFlag", "holidayFlag", "kidsDayFlag", "stayingFlag"]
# 文字列で受け取る項目（時刻は入店中だと leftTime が空文字のため、形式はチェックしない）
STR_KEYS = ["name", "enterTime", "leftTime"]

def validate_request(data):
    """リクエストの入力チェック。不正な場合は ValidationError（400）を送出する

    メッセージはアプリのアラートにそのまま表示される。
    """
    if not isinstance(data, dict):
        raise ValidationError("リクエストの形式が不正です")

    for key in ["date", *INT_KEYS, *BOOL_KEYS, *STR_KEYS, "memo"]:
        if key not in data:
            raise ValidationError(f"必須項目がありません（{key}）")

    # 日付は yyyy-MM-dd 形式
    try:
        datetime.strptime(data["date"], "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValidationError(f"日付の形式が不正です（{data['date']}）") from None

    # 人数・金額などは整数（true/false は数値として扱わない）
    for key in INT_KEYS:
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError(f"数値の形式が不正です（{key}）")

    for key in BOOL_KEYS:
        if not isinstance(data[key], bool):
            raise ValidationError(f"フラグの形式が不正です（{key}）")

    for key in STR_KEYS:
        if not isinstance(data[key], str):
            raise ValidationError(f"文字列の形式が不正です（{key}）")

    if data["memo"] is not None and not isinstance(data["memo"], str):
        raise ValidationError("メモの形式が不正です")

# エラー時の 400 / 500 レスポンスとログ出力は api_handler が行う
@api_handler
def lambda_handler(data, event, context):
    validate_request(data)

    id = data["id"]
    repeat_flg = data["repeatFlag"]
    pattern_id = data["patternId"]
    name = data["name"]
    date = data["date"]
    holiday_flg = data["holidayFlag"]
    kidsday_flg = data["kidsDayFlag"]
    adult_count = data["adultCount"]
    child_count = data["childCount"]
    enter_time = data["enterTime"]
    left_time = data["leftTime"]
    stay_time = data["stayTime"]
    calc_amount = data["calcAmount"]
    discount_amount = data["discountAmount"]
    sales_amount = data["salesAmount"]
    gacha_amount = data["gachaAmount"]
    total_amount = data["totalAmount"]
    memo = data["memo"]
    staying_flg = data["stayingFlag"]

    print("date:", date)
    print("id:", id)
    print("stayTime:", stay_time)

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
                insert_query = """
                INSERT INTO visitor_history (
                    id, repeat_flg, pattern_id, name, adult_count, child_count, date, holiday_flg, kidsday_flg,
                    enter_time, left_time, stay_time, calc_amount, discount_amount, sales_amount,
                    gacha_amount, total_amount, memo, staying_flg, delete_flg
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING id;
                """
                params = (
                    new_id, repeat_flg, pattern_id, name, adult_count, child_count, date, holiday_flg, kidsday_flg,
                    enter_time, left_time, stay_time, calc_amount, discount_amount, sales_amount,
                    gacha_amount, total_amount, memo, staying_flg, 'false'
                )
                print(insert_query)
                cur.execute(insert_query, params)
                new_id = cur.fetchone()[0]
                print("insert complete")
            else:
                print("Update")
                # 既存レコードをidで更新（UPDATE）
                update_query = """
                    UPDATE visitor_history
                    SET repeat_flg = %s, pattern_id = %s, name = %s, adult_count = %s, child_count = %s,
                        date = %s, holiday_flg = %s, kidsday_flg = %s, enter_time = %s, left_time = %s,
                        stay_time = %s, calc_amount = %s, discount_amount = %s, sales_amount = %s,
                        gacha_amount = %s, total_amount = %s, memo = %s, staying_flg = %s
                    WHERE id = %s
                """
                params = (
                    repeat_flg, pattern_id, name, adult_count, child_count, date, holiday_flg, kidsday_flg,
                    enter_time, left_time, stay_time, calc_amount, discount_amount, sales_amount,
                    gacha_amount, total_amount, memo, staying_flg, id
                )
                print(update_query)
                cur.execute(update_query, params)
                # 指定のidが存在しない場合は、何も更新されないまま成功扱いにならないよう 400 を返す
                # （commit 前なので、接続を閉じるとロールバックされる）
                if cur.rowcount == 0:
                    raise ValidationError("対象の来店情報が見つかりません。一覧を更新してから、もう一度お試しください。")
                print("update comlete")
            conn.commit()

            # guestInfoを取得
            cur.execute(sql.SQL("SELECT * FROM {} WHERE date = %s AND delete_flg = false;").format(table), (date,))
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

    # レコードを辞書リストに変換
    result = [dict(zip(columns, row)) for row in rows]

    return {
        "status": 0,
        "guestInfo": result
    }
