# Lambda 共通レイヤー移行の進み具合と作業手順

別の端末・別のセッションでも同じように作業を続けるための引き継ぎメモ。
最終更新: 2026-12-12

## 目的

- AWS Lambda(Python)のコードをこの `wecatsposLambda/` に集めて、Git で管理する
- 共通の処理(シークレット取得・PostgreSQL 接続・レスポンス作成・エラー処理)を共通レイヤー `common/` に切り出す
- エラー処理をそろえる。**正常時のリクエストとレスポンスは変えない**
- 詳しいルールは [common/lambda-common-refactor-instructions.md](common/lambda-common-refactor-instructions.md)

## 進み具合

| 状態 | Lambda | DB_NAME | テーブル(環境変数) |
|---|---|---|---|
| 移行済み | get-cat-list | postgres | TABLE_NAME(猫の情報) |
| 移行済み | set-denomination | postgres | TABLE_NAME=denomination |
| 移行済み | set-guest-info | postgres | TABLE_NAME=visitor_history |
| 移行済み | set-medical-history | postgres | TABLE_NAME=medical_history |
| 移行済み | set-reservation | postgres | TABLE_NAME_1=reservation、TABLE_NAME_2=visitor_history |
| 移行済み | set-sales | postgres | TABLE_NAME=sales |
| 移行済み | set-sales-master | postgres | TABLE_NAME=sales_item_master |
| 移行済み | set-care-info | postgres | TABLE_NAME=cats_care_history |
| 移行済み | get-total-amount | (DB なし) | FREE_NYAN_TIME_START / END / FEE |
| 移行済み | get-sales-master | postgres | TABLE_NAME=sales_item_master |
| 保留 | set-stock-list | - | アプリから呼ばれていない。元のコードは毎回エラー。README 参照 |
| 保留 | get-stock-list | - | アプリから呼ばれていない。README 参照 |
| 保留 | get-sales-list | - | アプリから呼ばれていない(今は不要)。README 参照 |

DB のユーザー名も postgres。dev と prd はコードが同じで、環境変数だけが違う(テーブル名はすべて小文字、prd も同じ)。

### まだ手を付けていない Lambda(アプリから呼ばれているもの)

アプリの `wecatspos/Data/**/*TargetType.swift` にあるパスのうち、まだこのフォルダにないもの:

- get-care-info-list
- get-medical-history
- get-denomination-list
- get-guest-info-day
- get-sales
- get-reservation-night-info
- get-guest-info-month

## フォルダ構成

```
wecatsposLambda/
  common/                       共通レイヤー
    python/common/              レイヤーの中身(zip にすると python/common/... になる)
      errors.py                 ValidationError
      response.py               response()、json_serial()
      secrets.py                get_secret()(Lambda 拡張機能 localhost:2773 経由、urllib のみ)
      db.py                     connect()、get_connection()
      handler.py                parse_body()、@api_handler
    build_layer.py              dist/common-layer.zip を作る
    dist/common-layer.zip       Git で管理している(AWS には公開済み)
    tests/
  <関数名>/                     dev_ は付けない
    lambda_function.py
    tests/conftest.py
    tests/test_lambda_function.py
    README.md                   保留にしたものだけ
```

## 1つの Lambda を移行する手順

1. ユーザーが Lambda のコードを貼り付ける
2. アプリ(Swift)がそのパスに何を送っているかを確認する
   - `wecatspos/Data/**/*TargetType.swift` と、対応する Entity・Presenter を見る
   - バリデーションで正常なリクエストを弾かないように、型や形式(文字列で送っている数値など)を確かめる
   - アプリから呼ばれていなければ、元のコードと README を保存して保留にする
3. `wecatsposLambda/<関数名>/lambda_function.py` に保存し、共通レイヤーを使うように書き換える
   - `@api_handler` を付け、`lambda_handler(data, event, context)` で本体(body)を返す。200 は自動
   - 入力チェックは `validate_request` を作り、`ValidationError` を投げる(400 `{"message": ...}`。アプリがそのまま表示する)
   - それ以外の例外は 500 `{"error": "Internal server error"}` になる(アプリは「サーバエラーが発生しました。」を表示)
   - DB は `with get_connection() as conn:`。テーブル名は `sql.Identifier(*table_name.split("."))` で埋め込み、f 文字列は使わない
   - 更新は1トランザクション1回の commit。UPDATE の rowcount が 0 なら commit の前に `ValidationError`
   - 「今日」は `datetime.now(ZoneInfo("Asia/Tokyo")).date()`
   - 顧客情報をログ(print)に出さない
   - 業務ロジックの変更は、ユーザーの了承を取ってから
4. 既存の Lambda の `tests/conftest.py` をコピーし、`tests/test_lambda_function.py` を書く(pytest とモック。実 DB・AWS は使わない)
5. 日本語で報告し、DB_NAME と TABLE_NAME をユーザーに確認する
6. ユーザーに言われたら commit して main に push する

## 守ること

- 回答はすべて日本語(リポジトリ直下の CLAUDE.md にも記載)
- AWS のリソースを変えるコマンド(デプロイ、`aws lambda update-*`、レイヤーの公開)は実行しない。手順の説明だけにする
- シークレット・接続情報・本番データを、コード・ログ・テストに入れない
- `git commit` / `git push` はユーザーに言われたときだけ
- Lambda のログレベルの形式([ERROR] など)を変えない
- 差分は最小限にする

## 残っている確認事項

- **テストはまだ一度も実行していない**(作業していた PC に Python が入っていなかった)
  - Python 3.12 を入れて、`common/` と各 Lambda のフォルダで `pip install -r common/requirements-dev.txt` のあと `pytest tests` を実行する
  - set-reservation・set-sales・get-total-amount は、Windows だと `tzdata` も必要
- アプリの `CarePresenter.swift` で DateFormatter に `ja_JP_POSIX` を設定したので、Xcode でビルドを確認する
- アプリに TODO コメントを入れた箇所がある(SettingsPresenter の handleSetSalesMasterError、CarePresenter の handleSetCareInfoError / handleEditCareMemoError)
- いずれ対応したいこと: アプリ全体の DateFormatter の locale(約46か所)、保留中の在庫(stock)系 Lambda
- free-nyan-time ブランチは別端末で更新中なので残してある(main にはマージ済み)。そのブランチのバージョン番号はまだ `"1.5          ,"` のまま
