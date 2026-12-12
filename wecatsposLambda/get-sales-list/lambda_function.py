import os
import psycopg2
import json
import boto3
import calendar
import datetime
from zoneinfo import ZoneInfo
from botocore.exceptions import ClientError

def json_serial(obj):
    """date/datetime型をISO文字列に変換"""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Type {type(obj)} not serializable")

def get_secret(secret_name, region_name):
    """Secrets Managerからシークレット取得"""
    session = boto3.session.Session()
    client = session.client(
        service_name='secretsmanager',
        region_name=region_name
    )

    try:
        get_secret_value_response = client.get_secret_value(
            SecretId=secret_name
        )
        secret = get_secret_value_response['SecretString']
        secret_dict = json.loads(secret)
        return secret_dict
    except ClientError as e:
        print(f"Error retrieving secret: {e}")
        raise e

def lambda_handler(event, context):
    # 環境変数から接続情報を取得
    db_host = os.environ['DB_HOST']
    db_port = os.environ.get('DB_PORT', 5432)
    db_name = os.environ['DB_NAME']
    table_name = os.environ['TABLE_NAME']
    secret_name = os.environ['SECRET_MANAGER_NAME']
    region_name = os.environ.get('AWS_REGION', 'ap-northeast-1')

    # Secrets Managerから認証情報取得
    secret_dict = get_secret(secret_name, region_name)

    # 今日の日付を取得
    today = datetime.datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
    print(today)

    try:
        # PostgreSQLへ接続
        conn = psycopg2.connect(
            host=db_host,
            port=db_port,
            user=secret_dict['username'],
            password=secret_dict['password']
        )

        cur = conn.cursor()

        query1 = f"""
            SELECT
                id,
                name,
                price,
                display_order,
                memo
            FROM sales_master
            WHERE delete_flg = FALSE
            ORDER BY display_order
            """
        cur.execute(query1)
        columns = [desc[0] for desc in cur.description]
        rows = cur.fetchall()

        result1 = [dict(zip(columns, row)) for row in rows]
        print(f"Query result: {len(result1)} records found")

        query2 = f"""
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

        cur.close()
        conn.close()

        return {
            'statusCode': 200,
            'headers': { "Content-Type": "application/json" },
            'body': json.dumps({
                "status": 0,
                "salesMaster": result1,
                "sales": result2
            }, default=json_serial, ensure_ascii=False)
        }

    except Exception as e:
        print(f"Error: {str(e)}")
        return {
            'statusCode': 500,
            'headers': { "Content-Type": "application/json" },
            'body': json.dumps({ "error": str(e) })
        }
