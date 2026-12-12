# get-sales-list

**共通レイヤーへの移行は保留中**(2026-12-12)。`lambda_function.py` は Lambda にある元のコードをそのまま保存したもの。

## 保留の理由

- wecats-pos アプリからは呼ばれていない(全ブランチで呼び出し箇所なし)
  - アプリは商品一覧を get-sales-master、売上を get-sales で取得している
- 元のコードには、今日の売上が1件でもあると必ずエラーになる不具合がある(下記)

## 移行するときの注意

- `json_serial` が動かない。`import datetime` でモジュールを読み込んでいるのに `isinstance(obj, (datetime, date))` と書いており、
  `date` が未定義のため NameError になる
  - `sales` の `date` 列(date 型)を JSON にするときに呼ばれるので、今日の売上が1件以上あると 500 エラーになる
  - 共通モジュールの `response`(`json_serial` 込み)を使えば解消する
- 商品マスタを `sales_master` から取得している。get-sales-master / set-sales-master は `sales_item_master` を使っているので、
  古いテーブル名の可能性がある(移行前に DB に `sales_master` があるか確認する)
- テーブル名を `sales_master` と `sales` で直接書いている(`TABLE_NAME` と `DB_NAME` は読み込んでいるが使っていない)
- シークレットの取得方法が他の Lambda と違う。Lambda 拡張機能ではなく、boto3 で Secrets Manager の API を直接呼んでいる
  - 共通モジュールの `get_secret`(拡張機能経由)に置き換える場合は、AWS-Parameters-and-Secrets-Lambda-Extension のレイヤーが付いているか確認する
- `psycopg2.connect` に `dbname` を渡していない(ユーザー名と同じ名前の DB に接続している)
- 使っていない import(`calendar`)がある
