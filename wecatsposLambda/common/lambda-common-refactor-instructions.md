# 指示書: Lambda 共通処理の切り出しとエラー処理の統一

## 目的

複数の AWS Lambda(Python)に、同じような処理(Secrets Manager からのシークレット取得、PostgreSQL 接続、レスポンス生成、エラー処理)が重複している。
これを共通モジュールとして切り出し、Lambda レイヤーとして配布できる形にする。あわせてエラー処理を全 Lambda で統一する。

最終的なゴール:

1. 共通コードを 1 か所にまとめ、各 Lambda はそれを import して使う
2. エラーの出し方を統一し、CloudWatch のログ/メトリクスでエラー通知を設定しやすくする
3. 既存の業務ロジックと、正常系の入出力は変えない

## 進め方(必ずこの順で。各フェーズの終わりで報告する)

### フェーズ0: 調査(コードは変更しない)

リポジトリを調べ、次を報告する。**報告後、私の承認を待ってからフェーズ1に進むこと。**

- Lambda の一覧(ディレクトリ名、ハンドラー、トリガーの種類が分かれば併記: API Gateway / EventBridge / S3 / 直接呼び出しなど)
- 重複している処理の一覧(`get_secret`、DB 接続、レスポンス生成、エラー処理など)と、Lambda ごとの差異
- デプロイ方法(SAM / CDK / Terraform / 手動など)と、既存のレイヤーの有無
- 判断できないことがあれば、推測せずに質問する

### フェーズ1: 共通モジュールの作成

下記「共通モジュールの設計」に従って作成する。単体テストも書く。

### フェーズ2: パイロット移行(1 つの Lambda のみ)

最初に移行する Lambda は、下記「パイロット対象」のもの。移行後にテストを通し、差分を報告して承認を待つ。

### フェーズ3: 残りの Lambda の移行

承認後、1 つずつ移行する。Lambda ごとに差分とテスト結果を報告する。

## 共通モジュールの設計

配置:

```
layers/common/
└── python/
    └── common/
        ├── __init__.py
        ├── secrets.py     # get_secret
        ├── db.py          # connect(), 接続のコンテキストマネージャー
        ├── errors.py      # ValidationError
        ├── response.py    # response(), json_serial
        └── handler.py     # API 用のエラー処理デコレーター
```

- レイヤーの zip は、zip の直下が `python/` になる構成にする。`python/lib/python3.x/site-packages/` のようなバージョン入りのパスは使わない
- psycopg2 など**ネイティブ拡張を含むライブラリは、この共通レイヤーに入れない**(別レイヤーとして管理されている前提)
- zip を作るスクリプト `layers/common/build_layer.py` を用意する。標準ライブラリの `zipfile` のみを使い、Windows でも動くこと
- Python 3.12 と 3.13 の両方で動くコードにする(3.13 へのランタイム更新を予定している)。3.13 でしか使えない構文や標準ライブラリの機能は使わない
- このレイヤーを公開するときの**互換ランタイムは `python3.12` と `python3.13` の両方**を指定する前提とする(公開は私が行う。報告の手順に、この指定を含めること)
- 現行の Lambda は Python 3.12。3.13 への更新は別作業のため、この作業ではランタイムの設定を変更しない

各モジュールの仕様:

**secrets.py**
- `get_secret(secret_name, region_name, retries=3)`
- Lambda 拡張機能(`http://localhost:2773/secretsmanager/get`)から取得する現行の方式を維持する
- コールドスタート直後は拡張機能が未起動のことがあるため、失敗したらバックオフ付きでリトライする。リクエストのタイムアウトは 2 秒
- 拡張機能側にキャッシュがあるので、独自のキャッシュは持たない
- ログにシークレットの中身を出さない

**db.py**
- `connect()`: 環境変数 `DB_HOST`、`DB_PORT`(省略時 5432)、`DB_NAME`、`SECRET_MANAGER_NAME`、`AWS_REGION`(省略時 `ap-northeast-1`)から接続する
- `dbname` を必ず渡すこと。`connect_timeout=5` を設定する
- 接続を必ず閉じるためのコンテキストマネージャーも用意する
- テーブル名など識別子を SQL に埋め込むときは、`psycopg2.sql.Identifier` を使う(f-string で埋め込まない)

**errors.py / response.py**
- `ValidationError`: クライアント起因の入力エラー
- `response(status_code, body)`: `statusCode` / `headers`(Content-Type: application/json) / `body`(`ensure_ascii=False`)を返す
- `json_serial`: `date` / `datetime` / `Decimal` を JSON 化できる形に変換する

**handler.py**(API Gateway 経由の Lambda 用デコレーター)
- `event["body"]` が文字列なら JSON としてパースする。`body` がない場合は `event` 自体を入力として扱う(現行の挙動を維持)
- `ValidationError` は `logger.warning` で記録し、**400** を返す
- それ以外の例外は `logger.exception`(スタックトレース付きの ERROR ログ)で記録し、**500** と固定メッセージ `"Internal server error"` を返す。例外の詳細(`str(e)`)をレスポンスに含めない
- 成功時は 200 を返す
- **API Gateway 以外がトリガーの Lambda にはこのデコレーターを使わない**(`get_secret` と `db` のみを使う)

## パイロット対象

添付(またはリポジトリ内)の、日別の金種(denomination)を登録して月次一覧を返す Lambda。
参考実装として `lambda_function.py`(エラー処理を入れた改善版)を同梱した。設計の意図は次のとおり。

- 入力検証(キー欠落、日付形式、数値、JSON 不正)は 400
- 想定外のエラーは `logger.exception` で記録し、500 を返す
- DB 接続は `finally` で必ず閉じる(commit 前に失敗した場合は close で自動ロールバック)
- `psycopg2.connect` に `dbname` を渡す(元のコードは渡していなかった)
- `SUM()` の結果が `Decimal` でも JSON 化できるようにする

この Lambda を、共通モジュールを使う形に書き換える。業務ロジックのSQLと、レスポンスの `status` / `denominationEntity` の形は変えない。

## 守ってほしいルール

- **既存の正常系のリクエスト/レスポンスを変えない。** エラー時のレスポンスだけは、500 の本文が固定メッセージになり、入力不正が 500 から 400 に変わる。この変更は意図的なものとして、最後の報告に明記する
- 業務ロジックの変更や、関係ないリファクタリングはしない。差分は最小限にする
- AWS のリソースを変更するコマンド(デプロイ、`aws lambda update-*`、レイヤー公開など)は**実行しない**。デプロイの手順は報告に書くだけにする
- シークレット、接続情報、本番のデータをコードやログやテストに含めない
- `git commit` / `git push` は、私が指示するまで行わない
- テストは `pytest` とモック(DB・`requests` をモックする)で書く。実 DB や AWS に接続しない
- ログの形式(Lambda 標準の `[ERROR]` などのレベル表示)は変えない。CloudWatch のメトリクスフィルターで `ERROR` を検知する予定のため
- 既存のコードの書き方(日本語コメント、命名)に合わせる

## 今回は対応しない項目(気づいたら報告のみ)

- 同じ日付への同時登録で `branch` が重複する可能性(`(date, branch)` のユニーク制約の追加を検討)
- 登録後の一覧取得で失敗した場合に、クライアントの再送で二重登録になる可能性
- Python 3.13 へのランタイム更新と、ネイティブ拡張を含むレイヤーの作り直し(別作業として私が行う)
- CloudWatch のアラーム設定

## 最終報告に含めてほしいこと

1. 作成・変更したファイルの一覧
2. 挙動が変わる点(特にエラー時のレスポンス)
3. テスト結果
4. 移行できなかった Lambda とその理由
5. 私が行う作業(レイヤーの zip 作成・公開、各関数へのレイヤー追加、デプロイ)の手順
