"""テスト共通設定

- 共通レイヤー(common/python)と、この Lambda のディレクトリを import パスに追加する
- lambda_function の読み込み時に必要な環境変数(フリーにゃんタイム)にテスト用の値を設定する
- jpholiday がインストールされていない環境でも動くように、スタブを差し込む(テストでは is_holiday をモックする)
"""

import os
import sys
import types
from pathlib import Path

FUNCTION_DIR = Path(__file__).resolve().parent.parent
LAMBDA_ROOT = FUNCTION_DIR.parent
sys.path.insert(0, str(LAMBDA_ROOT / "common" / "python"))
sys.path.insert(0, str(FUNCTION_DIR))

# テスト用の値(本番の設定値ではない)
os.environ.setdefault("FREE_NYAN_TIME_START", "19:00")
os.environ.setdefault("FREE_NYAN_TIME_END", "21:00")
os.environ.setdefault("FREE_NYAN_TIME_FEE", "1500")

try:
    import jpholiday  # noqa: F401
except ImportError:
    jpholiday_stub = types.ModuleType("jpholiday")
    jpholiday_stub.is_holiday = lambda d: False
    sys.modules["jpholiday"] = jpholiday_stub
