# get-stock-list

**共通レイヤーへの移行は保留中**(2026-12-12)。`lambda_function.py` は Lambda にある元のコードをそのまま保存したもの。

## 保留の理由

- wecats-pos アプリからは呼ばれていない(全ブランチで呼び出し箇所なし)
- 在庫管理(stock)は set-stock-list も保留にしており、仕様(呼び出し元・テーブル定義)が固まってから両方まとめて対応する

## 移行するときの注意

- シークレットの取得方法が他の Lambda と違う。Lambda 拡張機能ではなく、boto3 で Secrets Manager の API を直接呼んでいる
  - 共通モジュールの `get_secret`(拡張機能経由)に置き換える場合は、関数に AWS-Parameters-and-Secrets-Lambda-Extension のレイヤーを追加し、
    実行ロールの権限(`secretsmanager:GetSecretValue`)と合わせて確認する
- `psycopg2.connect` に `dbname` を渡していない(ユーザー名と同じ名前の DB に接続している)
- 一覧の取得で `TABLE_NAME` ではなく `stock` を直接書いている(`TABLE_NAME` と `DB_NAME` は読み込んでいるが使っていない)
- 元のコードは set-stock-list と違い、毎回エラーになる箇所はない
