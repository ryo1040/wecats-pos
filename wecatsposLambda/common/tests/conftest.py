"""テスト共通設定

- python/ を import パスに追加し、レイヤーと同じ形で `import common` できるようにする
- psycopg2 がインストールされていない環境でも動くように、スタブを差し込む(テストでは connect をモックする)
"""

import sys
import types
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / "python"))
sys.path.insert(0, str(BASE_DIR))

try:
    import psycopg2  # noqa: F401
except ImportError:
    stub = types.ModuleType("psycopg2")

    def _connect(*args, **kwargs):
        raise RuntimeError("テストで psycopg2.connect が呼ばれました。モックしてください")

    stub.connect = _connect
    sys.modules["psycopg2"] = stub
