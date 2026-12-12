import os
import boto3
import re
from urllib.parse import urlparse, unquote

from psycopg2 import sql

from common.db import get_connection
from common.handler import api_handler

def extract_object_key(pic_value):
    if pic_value is None:
        return None

    s = str(pic_value).strip()
    if s == "":
        return None

    # すでに署名付きURLならそのまま返す
    if "X-Amz-Signature=" in s:
        return s

    # s3://bucket/key
    if s.startswith("s3://"):
        p = urlparse(s)
        if not p.netloc:
            return None
        key = p.path.lstrip("/")
        return key if key else None

    # http/https URL
    if s.startswith("http://") or s.startswith("https://"):
        p = urlparse(s)
        host = p.netloc
        path = p.path.lstrip("/")

        if not path:
            return None

        # path-style: s3.region.amazonaws.com/bucket/key
        if host.startswith("s3.") and host.endswith(".amazonaws.com"):
            parts = path.split("/", 1)
            if len(parts) == 2:
                return unquote(parts[1])
            return None

        # virtual-hosted-style: bucket.s3.region.amazonaws.com/key
        if ".s3." in host and host.endswith(".amazonaws.com"):
            return unquote(path)

        return None

    # keyのみ保存されている場合
    return s

# エラー時の 500 レスポンスとログ出力は api_handler が行う
@api_handler
def lambda_handler(data, event, context):
    print(f"start requestId={context.aws_request_id}")

    table_name = os.environ["TABLE_NAME"]
    region_name = os.environ.get("AWS_REGION", "ap-northeast-1")
    bucket_name = os.environ.get("S3_BUCKET", "we-cats.com")

    # TABLE_NAMEの簡易バリデーション（環境変数経由の事故防止）
    if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_\.]*$", table_name):
        raise ValueError("Invalid TABLE_NAME format")

    # 接続は with を抜けると必ず閉じる
    with get_connection() as conn:
        with conn.cursor() as cur:
            # テーブル名は sql.Identifier で埋め込む（schema.table 形式にも対応）
            cur.execute(
                sql.SQL("SELECT * FROM {} WHERE retire_flg = false ORDER BY id;").format(
                    sql.Identifier(*table_name.split("."))
                )
            )
            columns = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
    result = [dict(zip(columns, row)) for row in rows]

    s3 = boto3.client("s3", region_name=region_name)

    converted = 0
    preserved = 0
    failed = 0
    empty = 0

    for cat in result:
        pic = cat.get("pic")
        key_or_signed = extract_object_key(pic)

        if key_or_signed is None:
            cat["pic"] = None
            empty += 1
            continue

        # すでに署名付きURLならそのまま使う
        if "X-Amz-Signature=" in key_or_signed:
            cat["pic"] = key_or_signed
            preserved += 1
            continue

        try:
            cat["pic"] = s3.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": bucket_name,
                    "Key": key_or_signed
                },
                ExpiresIn=3600
            )
            converted += 1
        except Exception as e:
            print(f"presign failed id={cat.get('id')} key={key_or_signed} error={e}")
            cat["pic"] = None
            failed += 1

    print(f"done rows={len(result)} converted={converted} preserved={preserved} empty={empty} failed={failed}")

    return {
        "status": 0,
        "catInfo": result
    }
