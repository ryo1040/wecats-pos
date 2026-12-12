"""テスト共通設定

- 共通レイヤー(common/python)と、この Lambda のディレクトリを import パスに追加する
- psycopg2 / boto3 がインストールされていない環境でも動くように、スタブを差し込む
"""

import sys
import types
from pathlib import Path

FUNCTION_DIR = Path(__file__).resolve().parent.parent
LAMBDA_ROOT = FUNCTION_DIR.parent
sys.path.insert(0, str(LAMBDA_ROOT / "common" / "python"))
sys.path.insert(0, str(FUNCTION_DIR))

try:
    import psycopg2  # noqa: F401
    from psycopg2 import sql  # noqa: F401
except ImportError:
    # psycopg2.sql の最小限のスタブ(同じ内容で作ったもの同士が == で等しくなる)
    class _Composable:
        def __init__(self, wrapped):
            self._wrapped = wrapped

        def __eq__(self, other):
            return type(self) is type(other) and self._wrapped == other._wrapped

        def __repr__(self):
            return f"{type(self).__name__}({self._wrapped!r})"

    class _Composed(_Composable):
        pass

    class _SQL(_Composable):
        def format(self, *args):
            return _Composed((self._wrapped, args))

    class _Identifier(_Composable):
        def __init__(self, *strings):
            super().__init__(strings)

    sql_stub = types.ModuleType("psycopg2.sql")
    sql_stub.SQL = _SQL
    sql_stub.Identifier = _Identifier

    psycopg2_stub = types.ModuleType("psycopg2")
    psycopg2_stub.sql = sql_stub

    def _connect(*args, **kwargs):
        raise RuntimeError("テストで psycopg2.connect が呼ばれました。モックしてください")

    psycopg2_stub.connect = _connect
    sys.modules["psycopg2"] = psycopg2_stub
    sys.modules["psycopg2.sql"] = sql_stub

try:
    import boto3  # noqa: F401
except ImportError:
    boto3_stub = types.ModuleType("boto3")

    def _client(*args, **kwargs):
        raise RuntimeError("テストで boto3.client が呼ばれました。モックしてください")

    boto3_stub.client = _client
    sys.modules["boto3"] = boto3_stub
