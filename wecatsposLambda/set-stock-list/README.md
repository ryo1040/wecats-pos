# set-stock-list

**共通レイヤーへの移行は保留中**(2026-12-12)。`lambda_function.py` は Lambda にある元のコードをそのまま保存したもの。

## 保留の理由

- wecats-pos アプリからは呼ばれていない(全ブランチで呼び出し箇所なし)
- 元のコードは、正常終了する前に必ずエラーになる箇所が複数あり、常に 500 を返していると思われる
  1. `MAX(branch)` と他の列を `GROUP BY` なしで同時に取得している(PostgreSQL のエラー)
  2. `cur.fetchone()` を 7 回呼んでいる(2 回目以降は `None` になりエラー)
  3. stock_history の INSERT で、列が 7 つなのにプレースホルダーが 8 つある
  4. stock_history の `date` に、日付ではなく `datetime.date` 型そのものを渡している
  5. `history_id` に最大値をそのまま使っている(+1 していないため重複する)
  6. 履歴のメモに、リクエストの `memo`(`history_memo`)ではなく在庫のメモを入れている
  7. stock の INSERT に `branch` 列がなく、計算した `insert_branch` を使っていない
  8. 一覧の取得で `TABLE_NAME` ではなく `stock` を直接書いている

## 移行するときに必要な情報

- `stock` / `stock_history` テーブルの列の定義(`stock` の `branch` 列の有無、`date` 列の型など)
- この Lambda の呼び出し元と、送られてくるリクエストの形
- 履歴に記録する日付とメモの仕様
