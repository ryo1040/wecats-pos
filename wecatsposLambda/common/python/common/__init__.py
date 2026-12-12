"""Lambda 共通モジュール

各 Lambda からは必要なモジュールだけを import して使う。

    from common.secrets import get_secret
    from common.db import connect, get_connection
    from common.errors import ValidationError
    from common.response import response, json_serial
    from common.handler import api_handler

psycopg2 を使わない Lambda でも import できるように、ここでは各モジュールを読み込まない。
"""
