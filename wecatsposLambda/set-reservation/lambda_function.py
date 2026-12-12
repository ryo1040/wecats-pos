import os
import datetime
import logging
from zoneinfo import ZoneInfo

from psycopg2 import sql

from common.db import get_connection
from common.errors import ValidationError
from common.handler import api_handler

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# 整数で受け取る項目（リクエストのキー）
INT_KEYS = ["id", "branch", "reservationType", "count", "price", "visitorHistoryId"]
# 文字列で受け取る項目（memo は visitor_history の memo に連結するため null 不可）
STR_KEYS = ["name", "tel", "memo"]

def validate_request(data):
    """リクエストの入力チェック。不正な場合は ValidationError（400）を送出する

    メッセージはアプリのアラートにそのまま表示される。
    """
    if not isinstance(data, dict):
        raise ValidationError("リクエストの形式が不正です")

    for key in ["date", *INT_KEYS, *STR_KEYS]:
        if key not in data:
            raise ValidationError(f"必須項目がありません（{key}）")

    # ご利用日は yyyy-MM-dd 形式（アプリは未選択だと空文字を送る）
    if data["date"] == "":
        raise ValidationError("ご利用日を選択してください")
    try:
        datetime.datetime.strptime(data["date"], "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValidationError(f"日付の形式が不正です（{data['date']}）") from None

    # 人数・金額・idなどは整数（true/false は数値として扱わない）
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

    insert_id = -1
    id = data["id"]
    branch = data["branch"]
    reservation_type = data["reservationType"]
    reservation_date = data["date"]
    name = data["name"]
    tel = data["tel"]
    count = data["count"]
    price = data["price"]
    memo = data["memo"]
    visitor_history_id = data["visitorHistoryId"]
    print(visitor_history_id)

    # 今日の日付を取得
    today = datetime.datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
    print(today)

    # テーブル名は sql.Identifier で埋め込む（schema.table 形式にも対応）
    table_name_1 = os.environ['TABLE_NAME_1']
    table_name_2 = os.environ['TABLE_NAME_2']
    table_1 = sql.Identifier(*table_name_1.split("."))
    table_2 = sql.Identifier(*table_name_2.split("."))

    # 接続は with を抜けると必ず閉じる（commit 前に失敗した場合はロールバックされる）
    with get_connection() as conn:
        with conn.cursor() as cur:
            # 新規登録 or 更新
            if id < 0:
                print("Insert")
                # reservationテーブルの新規登録
                print("reservation table Insert")
                # 削除有無に関わらず最大idを取得
                cur.execute(sql.SQL("SELECT COALESCE(MAX(id), 0) FROM {}").format(table_1))
                max_id = cur.fetchone()[0]
                insert_id = max_id + 1

                # 新規登録の場合はbranchは1固定
                insert_branch = 1

                # 取得したidとbranchを使用してInsert
                query = sql.SQL("""
                INSERT INTO {} (id, branch, reservation_type, date, name, tel, count, price, memo)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """).format(table_1)
                cur.execute(query, (insert_id, insert_branch, reservation_type, reservation_date, name, tel, count, price, memo))

                # 夜猫カフェ予約 or その他
                if reservation_type == 1:
                    print("reservation night cat cafe")
                    # 夜カフェ予約の場合はvisitor_historyもInsert
                    print("visitor_history table Insert")
                    # 削除有無に関わらず最大idを取得
                    cur.execute(sql.SQL("SELECT COALESCE(MAX(id), 0) FROM {}").format(table_2))
                    new_id = cur.fetchone()[0] + 1

                    # 取得したidを使用してInsert
                    insert_query = sql.SQL("""
                    INSERT INTO {} (
                        id, repeat_flg, pattern_id, name, adult_count, child_count, date, holiday_flg, kidsday_flg,
                        enter_time, left_time, stay_time, calc_amount, discount_amount, sales_amount,
                        gacha_amount, total_amount, memo, staying_flg, delete_flg
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    );
                    """).format(table_2)
                    params = (
                        new_id, 'false', -1, "夜猫カフェ" + name + "様", count, 0, today, 'false', 'false',
                        "23:59", "23:59", 0, 0, 0, 0, 0, price, "ご利用日: " + reservation_date + "," + memo + ",reservation_id: " + str(insert_id) + "branch: " + str(insert_branch), 'false', 'false'
                    )
                    cur.execute(insert_query, params)
            else:
                print("Update")
                # reservationテーブルの更新
                print("reservation table Update")
                # 既存レコードのdelete_flgをtrueに更新
                query = sql.SQL("""
                UPDATE {}
                SET delete_flg = true
                WHERE id = %s AND branch = %s
                """).format(table_1)
                cur.execute(query, (id, branch))
                # 指定のid・branchが存在しない場合は、何も更新されないまま成功扱いにならないよう 400 を返す
                # （commit 前なので、接続を閉じるとロールバックされる）
                if cur.rowcount == 0:
                    raise ValidationError("対象の予約が見つかりません。画面を更新してから、もう一度お試しください。")

                # 新規レコードをInsert
                query = sql.SQL("""
                INSERT INTO {} (id, branch, reservation_type, date, name, tel, count, price, memo)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """).format(table_1)
                cur.execute(query, (id, branch + 1, reservation_type, reservation_date, name, tel, count, price, memo))

                # 夜猫カフェ予約 or その他
                if reservation_type == 1:
                    print("reservation night cat cafe")
                    # 夜カフェ予約の場合はvisitor_historyもUpdate(delete_flg→true＆Insert)
                    print("visitor_history table Update")
                    # 既存レコードをUpdate
                    update_query = sql.SQL("""
                    UPDATE {}
                    SET name = %s,
                        adult_count = %s,
                        total_amount = %s
                    WHERE id = %s
                    """).format(table_2)
                    params = (
                        "夜猫カフェ" + name + "様", count, price, visitor_history_id
                    )
                    cur.execute(update_query, params)
                    # 対象の来店情報が存在しない場合は、予約の変更ごと取り消して 400 を返す
                    if cur.rowcount == 0:
                        raise ValidationError("対象の来店情報が見つかりません。画面を更新してから、もう一度お試しください。")

            # reservation と visitor_history の変更をまとめて確定する
            # （途中で失敗した場合は commit されず、接続を閉じるとすべてロールバックされる）
            conn.commit()

            # response
            # guestInfoを取得
            print("get resoponse")
            cur.execute(sql.SQL("SELECT * FROM {} WHERE date = %s AND delete_flg = false;").format(table_2), (today,))
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

    # レコードを辞書リストに変換
    result = [dict(zip(columns, row)) for row in rows]

    # 当日の一覧（お客様の名前・メモを含む）はログに出さない
    return {
        "status": 0,
        "guestInfo": result
    }
