import zipfile

import build_layer


def test_zipの直下がpythonになる(tmp_path):
    output = tmp_path / "common-layer.zip"
    build_layer.build(output)

    with zipfile.ZipFile(output) as zf:
        names = zf.namelist()

    assert all(name.startswith("python/") for name in names)
    for module in ["__init__", "secrets", "db", "errors", "response", "handler"]:
        assert f"python/common/{module}.py" in names
    # バージョン入りのパスやキャッシュは含めない
    assert not any("site-packages" in name for name in names)
    assert not any("__pycache__" in name or name.endswith(".pyc") for name in names)
    # Windows でも区切り文字は /
    assert not any("\\" in name for name in names)
