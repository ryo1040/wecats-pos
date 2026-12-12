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

def _is_int(value):
    """整数か（true/false は数値として扱わない）"""
    return isinstance(value, int) and not isinstance(value, bool)

def validate_request(data):
    """リクエストの入力チェック。不正な場合は ValidationError（400）を送出する

    メッセージはアプリのアラートにそのまま表示される。
    """
    if not isinstance(data, dict):
        raise ValidationError("リクエストの形式が不正です")

    for key in ["sales", "totalAmount"]:
        if key not in data:
            raise ValidationError(f"必須項目がありません（{key}）")

    if not _is_int(data["totalAmount"]):
        raise ValidationError("数値の形式が不正です（totalAmount）")

    # sales は空の配列も許可する（アプリは何も数えていないと空で送る）
    if not isinstance(data["sales"], list):
        raise ValidationError("物販の形式が不正です")

    for sales in data["sales"]:
        if not isinstance(sales, dict):
            raise ValidationError("物販の形式が不正です")
        for key in ["date", "salesMasterId", "count"]:
            if key not in sales:
                raise ValidationError(f"必須項目がありません（sales.{key}）")
        # 日付は yyyy-MM-dd 形式
        try:
            datetime.datetime.strptime(sales["date"], "%Y-%m-%d")
        except (TypeError, ValueError):
            raise ValidationError(f"日付の形式が不正です（{sales['date']}）") from None
        for key in ["salesMasterId", "count"]:
            if not _is_int(sales[key]):
                raise ValidationError(f"数値の形式が不正です（sales.{key}）")

# エラー時の 400 / 500 レスポンスとログ出力は api_handler が行う
@api_handler
def lambda_handler(data, event, context):
    validate_request(data)

    sales_list = data["sales"]
    total_amount = data["totalAmount"]
    logger.info(f"sales_list: {sales_list}")
    print("totalAmount:" + str(total_amount))

    # 今日の日付を取得
    today = datetime.datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
    print(today)

    # テーブル名は sql.Identifier で埋め込む（schema.table 形式にも対応）
    table_name = os.environ['TABLE_NAME']
    table = sql.Identifier(*table_name.split("."))

    # 接続は with を抜けると必ず閉じる（commit 前に失敗した場合はロールバックされる）
    with get_connection() as conn:
        with conn.cursor() as cur:
            # sales_listの配列を1件ずつ処理する
            for sales in sales_list:
                date = sales["date"]
                sales_master_id = sales["salesMasterId"]
                count = sales["count"]

                # 削除有無に関わらず最大branchを取得
                cur.execute(sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE date = %s AND sales_master_id = %s").format(table), (date, sales_master_id,))
                max_branch = cur.fetchone()[0]
                insert_branch = max_branch + 1

                if max_branch > 0:
                    # 削除されていない最大branchを取得
                    cur.execute(sql.SQL("SELECT COALESCE(MAX(branch), 0) FROM {} WHERE date = %s AND sales_master_id = %s AND delete_flg = false").format(table), (date, sales_master_id,))
                    update_branch = cur.fetchone()[0]

                    if update_branch > 0:
                        logger.info("Update delete_flg")
                        # 既存レコードのdelete_flgをtrueに更新
                        query = sql.SQL("""
                        UPDATE {}
                        SET delete_flg = true
                        WHERE date = %s AND sales_master_id = %s AND branch = %s
                        """).format(table)
                        cur.execute(query, (date, sales_master_id, update_branch))

                logger.info("Insert")
                if count > 0:
                    # INSERT
                    query = sql.SQL("""
                    INSERT INTO {} (date, sales_master_id, branch, count)
                    VALUES (%s, %s, %s, %s)
                    """).format(table)
                    cur.execute(query, (today, sales_master_id, insert_branch, count))

            # visitor_history更新
            cur.execute("SELECT id FROM visitor_history WHERE date = %s AND name = %s", (today, "物販",))
            result = cur.fetchone()
            if result:
                # UPDATE
                update_query = """
                UPDATE visitor_history
                SET total_amount = %s
                WHERE id = %s
                """
                params = (
                    total_amount, result[0]
                )
                cur.execute(update_query, params)
            else:
                cur.execute("SELECT COALESCE(MAX(id), 0) FROM visitor_history")
                new_id = cur.fetchone()[0] + 1

                # INSERT
                insert_query = """
                INSERT INTO visitor_history (
                    id, repeat_flg, pattern_id, name, adult_count, child_count, date, holiday_flg, kidsday_flg,
                    enter_time, left_time, stay_time, calc_amount, discount_amount, sales_amount,
                    gacha_amount, total_amount, memo, staying_flg, delete_flg
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                );
                """
                # 日付は検索条件と同じ today を使う（sales が空のときも登録できるように）
                params = (
                    new_id, 'false', -1, "物販", 0, 0, today, 'false', 'false',
                    "23:59", "23:59", 0, 0, 0, 0, 0, total_amount, "", 'false', 'false'
                )
                cur.execute(insert_query, params)

            # sales と visitor_history の変更をまとめて確定する
            # （途中で失敗した場合は commit されず、接続を閉じるとすべてロールバックされる）
            conn.commit()

            # sales listを取得
            query1 = """
                SELECT
                    id,
                    branch,
                    name,
                    price,
                    display_order,
                    memo
                FROM sales_item_master
                WHERE delete_flg = FALSE
                ORDER BY display_order
                """
            cur.execute(query1)
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

            result1 = [dict(zip(columns, row)) for row in rows]
            print(f"Query result: {len(result1)} records found")

            query2 = """
                SELECT
                    date,
                    sales_master_id,
                    branch,
                    count
                FROM sales
                WHERE date = %s
                AND delete_flg = FALSE
                """
            cur.execute(query2, (today,))

            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()

            result2 = [dict(zip(columns, row)) for row in rows]
            print(f"Query result: {len(result2)} records found")

    return {
        "status": 0,
        "salesMaster": result1,
        "sales": result2
    }
