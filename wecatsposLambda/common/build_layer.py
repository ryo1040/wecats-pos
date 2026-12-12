"""共通レイヤーの zip を作成する

zip の直下が python/ になる構成で作成する(python/common/...)。
標準ライブラリのみを使うため、Windows でもそのまま動く。

    python build_layer.py                 # dist/common-layer.zip を作成
    python build_layer.py -o out.zip      # 出力先を指定
"""

import argparse
import sys
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SOURCE_DIR = BASE_DIR / "python"
DEFAULT_OUTPUT = BASE_DIR / "dist" / "common-layer.zip"

# zip に含めないもの
EXCLUDE_DIRS = {"__pycache__", ".pytest_cache"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo"}


def iter_files(source_dir):
    """zip に含めるファイルを、パス順に返す"""
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        if any(part in EXCLUDE_DIRS for part in path.relative_to(source_dir).parts):
            continue
        if path.suffix in EXCLUDE_SUFFIXES:
            continue
        yield path


def build(output):
    """レイヤーの zip を作成し、含めたファイルの zip 内パスの一覧を返す"""
    if not SOURCE_DIR.is_dir():
        raise FileNotFoundError(f"{SOURCE_DIR} が見つかりません")

    output.parent.mkdir(parents=True, exist_ok=True)
    names = []
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in iter_files(SOURCE_DIR):
            # Windows でも区切り文字が / になるように as_posix を使う
            arcname = "python/" + path.relative_to(SOURCE_DIR).as_posix()
            zf.write(path, arcname)
            names.append(arcname)
    return names


def main(argv=None):
    parser = argparse.ArgumentParser(description="共通レイヤーの zip を作成する")
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT, help="出力する zip のパス")
    args = parser.parse_args(argv)

    names = build(args.output)
    for name in names:
        print(f"  {name}")
    print(f"作成しました: {args.output}({len(names)} ファイル)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
