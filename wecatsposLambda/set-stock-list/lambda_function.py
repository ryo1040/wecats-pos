import os
import psycopg2
import json
import requests
import calendar
from datetime import date, datetime
import logging

logger = logging.getLogger()
logger.setLevel(logging.INFO)

def json_serial(obj):
    """date/datetime型をISO文字列に変換"""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Type {type(obj)} not serializable")

def get_secret(secret_name, region_name):
    # Lambda Extension経由でSecrets Managerからシークレット取得
    endpoint = f"http://localhost:2773/secretsmanager/get?secretId={secret_name}&region={region_name}"
    headers = {
        "X-Aws-Parameters-Secrets-Token": os.environ.get('AWS_SESSION_TOKEN')
    }
    response = requests.get(endpoint, headers=headers, timeout=2)
    response.raise_for_status()
    secret = response.json()['SecretString']
    secret_dict = json.loads(secret)
    return secret_dict

def lambda_handler(event, context):
    if "body" in event:
        body = event["body"]
        if isinstance(body, str):
            event = json.loads(body)
        else:
            event = body

    stock_id = event["stock_id"]
    stock_count = event["stockCount"]
    output_amount = event["outputAmount"]
    staff_name = event["staffName"]
    history_memo = event["memo"]

    logger.info(f"stock_id: {stock_id}")

    # 環境変数から接続情報を取得
    db_host = os.environ['DB_HOST']
    db_port = os.environ.get('DB_PORT', 5432)
    db_name = os.environ['DB_NAME']
    table_name = os.environ['TABLE_NAME']
    secret_name = os.environ['SECRET_MANAGER_NAME']
    region_name = os.environ.get('AWS_REGION', 'ap-northeast-1')

    # Secrets Managerから認証情報取得
    secret_dict = get_secret(secret_name, region_name)

    # PostgreSQLへ接続
    conn = psycopg2.connect(
        host=db_host,
        port=db_port,
        user=secret_dict['username'],
        password=secret_dict['password']
    )

    try:
        cur = conn.cursor()

        ## stockテーブルの更新

        # 削除有無に関わらず最大branchを取得
        cur.execute(f"SELECT COALESCE(MAX(branch), 0) FROM {table_name} WHERE stock_id = %s", (stock_id,))
        max_branch = cur.fetchone()[0]
        insert_branch = max_branch + 1

        # 削除されていない最大branchとINSERTに必要な情報を取得
        cur.execute(f"SELECT COALESCE(MAX(branch), 0), type, name, fridge_max_count, order_quantity, last_charge_date, memo FROM {table_name} WHERE stock_id = %s AND delete_flg = false", (stock_id,))
        update_branch = cur.fetchone()[0]
        type = cur.fetchone()[1]
        name = cur.fetchone()[2]
        fridge_max_count = cur.fetchone()[3]
        order_quantity = cur.fetchone()[4]
        last_charge_date = cur.fetchone()[5]
        memo = cur.fetchone()[6]

        if update_branch > 0:
            logger.info("Update delete_flg")
            # 既存レコードのdelete_flgをtrueに更新
            sql = f"""
            UPDATE {table_name}
            SET delete_flg = true
            WHERE stock_id = %s AND branch = %s
            """
            # logger.info(sql)
            cur.execute(sql, (stock_id, update_branch))

        logger.info("Insert")
        # INSERT
        sql = f"""
        INSERT INTO {table_name} (stock_id, type, name, fridge_max_count, stock_count, order_quantity, last_charge_date, memo)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        cur.execute(sql, (stock_id, type, name, fridge_max_count, stock_count, order_quantity, last_charge_date, memo))
        conn.commit()

        ## stock_historyテーブルにデータを追加

        # 最大のhistory_idを取得する
        cur.execute(f"SELECT COALESCE(MAX(history_id), 0) FROM stock_history")
        max_history_id = cur.fetchone()[0]

        sql = f"""
        INSERT INTO stock_history(history_id, date, stock_id, output_amount, stock_count, staff_name, memo)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        cur.execute(sql, (max_history_id, date, stock_id, output_amount, stock_count, staff_name, memo))
        conn.commit()


        ## stock listを取得
        query = f"""
            SELECT
                stock_id,
                type,
                name,
                fridge_max_count,
                stock_count,
                order_quantity,
                last_charge_date,
                memo,
                created_at,
                updated_at,
                delete_flg
            FROM stock
            WHERE delete_flg = false
            ORDER BY stock_id;"""
        cur.execute(query)
        columns = [desc[0] for desc in cur.description]
        rows = cur.fetchall()

        # レコードを辞書リストに変換
        result = [dict(zip(columns, row)) for row in rows]

        # logger.info(result)

        cur.close()
        conn.close()

        return {
            'statusCode': 200,
            'headers': { "Content-Type": "application/json" },
            'body': json.dumps({
                "status": 0,
                "stockListEntity": result
            }, default=json_serial, ensure_ascii=False)
        }

    except Exception as e:
        logger.error(f"Error: {str(e)}")
        return {
            'statusCode': 500,
            'headers': { "Content-Type": "application/json" },
            'body': json.dumps({ "error": str(e) })
    }
