"""PostgreSQL 接続

psycopg2 はネイティブ拡張を含むため、この共通レイヤーには入れない(別レイヤーで提供する)。

テーブル名などの識別子を SQL に埋め込むときは f-string を使わず、psycopg2.sql.Identifier を使うこと。

    from psycopg2 import sql
    cur.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier(table_name)))
"""

import os
from contextlib import contextmanager

import psycopg2

from common.secrets import get_secret

DEFAULT_DB_PORT = "5432"
DEFAULT_REGION = "ap-northeast-1"
CONNECT_TIMEOUT = 5


def connect():
    """環境変数とシークレットから PostgreSQL に接続し、接続を返す

    使用する環境変数:
        DB_HOST, DB_PORT(省略時 5432), DB_NAME, SECRET_MANAGER_NAME, AWS_REGION(省略時 ap-northeast-1)
    呼び出し側で必ず close すること。確実に閉じたい場合は get_connection() を使う。
    """
    secret = get_secret(
        os.environ["SECRET_MANAGER_NAME"],
        os.environ.get("AWS_REGION", DEFAULT_REGION),
    )
    return psycopg2.connect(
        host=os.environ["DB_HOST"],
        port=os.environ.get("DB_PORT", DEFAULT_DB_PORT),
        dbname=os.environ["DB_NAME"],
        user=secret["username"],
        password=secret["password"],
        connect_timeout=CONNECT_TIMEOUT,
    )


@contextmanager
def get_connection():
    """接続を必ず閉じるコンテキストマネージャー

    commit は呼び出し側で行う。commit 前に例外が起きた場合は、close によりロールバックされる。

        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(...)
            conn.commit()
    """
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()
