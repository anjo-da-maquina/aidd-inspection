# ファイル仕様(AIが作る成果物の書き方)

AIDDで作る側のAIは、以下3つ+アプリを作る。判定する側のAIは `judgments.json` と `provenance.yaml` を作る。
YAMLでは `on:` `yes:` `no:` をキーに使わない(真偽値と解釈される)。

## requirements.yaml(要望の原子化)
```yaml
requirements:
  - {id: R-001, text: 1文1要求。数値は具体的に}
  - id: R-009
    text: 画面は見やすくする
    ambiguous: true            # 曖昧な要求。人間が解釈を確定するまで判定不能
    resolution: {status: out_of_scope, by: 依頼者(人間), note: 理由}   # 人間のみが付ける
```

## design.yaml(画面設計書)
全要素(screen / item / action / rule / table / logic / key / button / database.tables)に `id` と `source: [R-xxx]`(根拠の要求ID)が必須。
根拠の無い要素=勝手な追加、要求に対応する要素が無い=漏れとして設計審査が不合格にする。

```yaml
database:                      # 任意
  tables: [{id: DB-001, name: items, columns: [name, stock], order_by: id, initial_rows: [[ボルト, 100]], source: [R-201]}]
screens:
  - id: SCR-001
    name: 画面名                # h1の文言と一致させる
    path: /entry
    requires_login: false
    flow_from: SCR-000         # 任意。元画面に有効値を入れて申請して到達する画面
    source: [R-301]
    initial_focus: "#name"     # 任意
    tab_order: ["#name", "#next"]   # 任意
    error_focus: true          # 任意。エラー時に最初のエラー項目へフォーカス
    displays: [{selector: "#c_name", from_item: SCR-000.name}]   # 任意。確認画面の表示
    items:
      - id: SCR-001.name
        label: 氏名
        control: text          # text|number|select|combobox|radio|checkbox|checkbox_group
        type: text             # inputのtype属性(省略時text)
        selector: "#name"
        required: true         # required属性を検査
        max_length: 20         # maxlength属性と境界値を検査(数値は要求文に現れること)
        min: 1                 # 数値項目
        max: 14
        initial: "7"           # 初期値
        input_control: numeric_only
        visible_when: {item: SCR-001.receive, equals: delivery}
        sample_valid: 山田太郎  # 有効値(他項目のテストで使う)
        error_selector: "#error-name"
        label_selector: "#grp legend"      # label[for]で無い場合
        options:               # select/radio/checkbox_group/combobox
          - {value: counter, label: 窓口, selector: "#receive_counter"}   # radio等はselector必須
        datalist_selector: "#dept_list"    # combobox
        validations:           # when: empty|too_long|below_min|above_max|not_integer|unselected|forbidden_char|bad_format
          - {when: empty, message: 氏名を入力してください}
          - {name: bad1, when: bad_format, value: abc, message: 形式が正しくありません}
          - {when: empty, given: [{item: SCR-001.receive, value: delivery}], message: 住所を入力してください}
        source: [R-302, R-310]
    actions:
      - {id: SCR-001.next, kind: submit_ok, selector: "#next", goto: /confirm, input: {"#name": 値},
         enabled_when: {item: SCR-001.agree, value: true},
         db_effect: {query: "SELECT stock FROM items WHERE code='bolt'", before: [[100]], after: [[70]]}, source: [R-301]}
      # kind: submit_ok | navigate | back(restores: 元画面ID) | login_ok | login_fail
    buttons: [{id: BTN-001, label: 次へ, selector: "#next", expect: {goto: /confirm, needs_valid: true}, source: [R-301]}]
      # expect: {goto: パス} | {stay: true} | {disabled: true}。画面上のボタンは全て宣言する
    keys: [{id: KEY-001, key: Enter, target: "#name", fill_valid: true, expect: {goto: /confirm}, source: [R-307]}]
      # expect: {goto} | {stay: true} | {value_empty: true}。type: で事前入力
    tables: [{id: TBL-001, selector: "#stock", columns: [品名, 在庫数], initial_rows: [[ナット, 50]], source: [R-201]}]
    logic_rules:
      - id: LG-001
        description: 項目間の論理条件の説明(数値は要求文と一致させる)
        source: [R-206]
        cases:
          - {name: over, given: [{item: SCR-002.qty, value: "51"}], expect: {error_selector: "#error-qty", message: 在庫が不足しています}}
          - {name: exact, given: [...], expect: ok, then: {selector: "#stock", rows: [[ナット, 10, 個, 要発注]]}}
    rules: [{id: SCR-002.anon, kind: redirect_if_anonymous, to: /login, source: [R-002]}]
```

## judgments.json(設計審査の意味判定。判定者が書く)
`aiddgate gate1 DIR --out OUT` が出す `OUT/judge_tasks.json` を読んで作る。要求ごとに1件。
```json
{"requirement": "R-005", "verdict": "consistent|inconsistent|unclear",
 "reviewed_elements": ["紐づく設計要素IDを全て"], "unsupported_elements": ["要求を超える要素ID"],
 "evidence": [{"element": "ID", "quote_req": "要求文からの逐語引用", "quote_design": "その要素のtextからの逐語引用"}],
 "reason": "inconsistentの理由"}
```
引用が逐語でない/要素を全部見ていない判定は無効(判定不能)。確信が無ければ unclear。

## provenance.yaml(誰が作り誰が判定したか)
```yaml
designer: 設計書を作ったエージェント/人
app_author: 実装したエージェント/人
judge: judgments.jsonを書いたエージェント/人    # designerと同一なら設計審査は判定不能(自己判定)
```

## アプリ(対象システム)
`python app/server.py PORT` で起動する単一ファイルのHTTPサーバ。DBを使う場合は環境変数 `DB_PATH` のSQLiteを使う。

## logic_rules の case で使える任意項目
- `given_db: [SQL, ...]`: そのケースの前に実行するSQL(既存データの前提。例: 既存予約の INSERT)。ケースごとにDBは初期状態に戻る。
- `db_after: {query, rows}`: 拒否されるべき入力のあと、DBがこの結果のまま変化していないことを確認する。
- `then: {selector, rows}`: 受理後の画面のテーブル表示を確認する。

## action / button の任意項目
- `given_db: [SQL, ...]`(action の submit_ok で使える): 実行前に投入するSQL。

## item の任意項目
- `boundary_exempt: 理由`: 値の範囲(min/max/max_length)だけでは有効と言えない項目(例: 数量の最大が在庫に左右される)で、自動の境界値検査を免除する。免除しても合格にはならず、判定不能として残る。代替の検査は logic_rules で書く。
