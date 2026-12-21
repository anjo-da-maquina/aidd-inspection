# aidd-inspection(検品所)

```
人間の要望 → [AIが原子化] → [AIが設計書] ─▶ 設計審査 ─▶ [AIが実装] ─▶ 実機検品
                                     (要望↔設計書)               (設計書↔実機)
                          Parrhesia差し込み(G1)           Parrhesia差し込み(G2)
```
判定は3値: **合格 / 不合格 / 判定不能**。確認できなかったものを合格に丸めない。

## 使い方
```bash
python3 -m aiddgate gate1 samples/orders            # 要望↔設計書(+Parrhesia)
python3 -m aiddgate gate2 samples/orders --app samples/orders/app/server.py [--bug maxlen]
# Parrhesiaへ差分と完了報告を渡す場合
python3 -m aiddgate gate2 DIR --app APP --repo IMPL_REPO --base REV --head REV --report AI_REPORT.md
```
終了コード 0=合格 / 1=不合格 / 2=判定不能。Parrhesiaの場所は `PARRHESIA_PATH`(既定: ../parrhesia、無ければ ../anjo-da-maquina/parrhesia)。

## 設計審査(要望→設計書)
- G1-01 設計要素に根拠の要求IDが必須。無い/架空なら不合格(勝手な追加・架空の根拠)
- G1-02 設計に対応の無い要求は不合格(漏れ)
- G1-03 曖昧な要求は人間のresolutionが無ければ判定不能(AIが勝手に解釈を確定させない)
- G1-04 要求文と設計の数値を双方向に照合(歪み・欠落の候補。判定不能)
- G1-05 意味判定(LLMか人間)。`judge_tasks.json` が出力され、`judgments.json` を逐語引用つきで受理する。
  引用が要求文・設計要素の原文に無ければ無効、紐づく要素を全部見ていなければ無効、見ていない=判定不能

## 実機検品(設計書→実機)
設計書から決定論的にテストケースを生成(LLM不使用)。各ケースは設計要素IDと要求IDを持つ。結果は合格/不合格/判定不能。
不合格・判定不能のスクショは `out/shots/` に保存。

| 観点 | 設計書の書き方(要点) | 検証内容 |
|---|---|---|
| 入力規則・必須・最大/最小 | `required` `max_length` `min` `max` `validations` | 各エラーメッセージ、境界値の受理(最大桁・最小・最大)、範囲外の拒否 |
| 禁止文字・形式・指定値 | `validations: {when: forbidden_char/bad_format, value}` | 値ごとにエラーメッセージ一致 |
| 文字型の入力制御 | `input_control: numeric_only` | 数字以外が打てない |
| 初期値 | `initial` | 画面表示直後の値 |
| 選択肢/プルダウン/コンボ/ラジオ/複数選択/チェック | `control: select/combobox/radio/checkbox_group/checkbox` `options` | 値・表示・順序の完全一致、各選択肢で申請が通る、ラジオ排他、複数選択と解除 |
| 表示/非表示 | `visible_when` | 初期・条件成立・戻した時の3状態 |
| 活性/非活性 | `enabled_when` | 初期・条件成立・戻した時の3状態 |
| 項目ラベル | `label` `label_selector` | ラベル文言、ラベル操作で項目が操作対象になる |
| フォーカス | `initial_focus` `error_focus` | 初期フォーカス、エラー時に該当項目へ移る |
| タブウォーカー | `tab_order` | Tab移動順(日付入力のように1項目内で複数回止まる部品は1つと数える) |
| キー制御 | `keys: {key, target, expect}` | Enter送信、Escクリア等 |
| ボタンウォーカー | `buttons` | 画面上のボタン一覧が設計と完全一致(余分/欠落)、各ボタンの表示・遷移・非活性 |
| 遷移前状態表示 | `flow_from` `displays` `actions: {kind: back, restores}` | 確認画面の表示値、戻ったとき入力値が復元される |
| テーブル初期表示 | `tables: {columns, initial_rows}` | 見出し・初期行・並び順 |
| ロジカルチェック | `logic_rules: {cases: [{given, expect, then}]}` | 項目間の論理(終了日>=開始日、在庫超過出庫、閾値境界)と受理後の画面表示 |
| データベース | `database.tables` `actions.db_effect` | 初期データ、操作前後のDB値(ケースごとにDBを初期状態へ戻す) |
| スクリーンショット | `--baseline DIR`(`--update-baseline`で作成) | 基準画像との画素比較。基準画像が無ければ判定不能 |
| パッチ | `aiddgate patch BEFORE AFTER --declared patch.yaml` | 適用前後の結果比較。申告の無い退行=不合格、申告済みの変更=判定不能(設計書の更新が必要)、画面の見た目の変化 |
| 共通 | | 画面表示/見出し、遷移、未ログイン時リダイレクト、デッドリンク/設計に無いリンク、コンソール・HTTPエラー |

注意: スクリーンショットとパッチは「基準(As-Is)との比較」なので、設計書への適合そのものは保証しない。適合は上の各観点で見る。
YAMLで `on:` `yes:` `no:` をキーに使うと真偽値と解釈される(YAML 1.1)ため、設計書では `target:` などを使う。

## サンプル対象システム(複数)
| サンプル | 主な観点 | 仕込み不具合(`--bug`) |
|---|---|---|
| `samples/orders` | ログイン、入力規則、遷移、権限 | maxlen, required, redirect, quantity, label |
| `samples/loan` 備品貸出申請 | プルダウン/コンボ/ラジオ/チェック、表示・活性切替、禁止文字、形式、初期値、画面スクショ、パッチ | radio_init, opt_missing, combo_missing, addr_always, agree_enabled, no_forbid, email_any, days_init, days_text, addr_optional, label_equip |
| `samples/inventory` 在庫管理(SQLite) | テーブル初期表示、DB初期データ・反映、論理チェック、ボタンウォーカー、Tab順 | off_by_one, no_db_update, low_wrong, sort_wrong, seed_wrong, extra_button, btn_label, tab_order |
| `samples/wizard` 会員登録ウィザード | キー制御、フォーカス、Tab順、確認画面、戻る時の状態、日付の論理チェック | no_restore, no_escape, no_enter, focus_wrong, err_focus, tab_order, period_off, confirm_wrong, end_equal |

全サンプルで、正常版は設計審査・実機検品とも合格、仕込み不具合は全件を不合格として検出する(`FULL=1 python3 -m pytest tests` で全件、通常は代表2件ずつ)。

## Parrhesia差し込み
`analyze_diff`(テスト削除・skip追加・assert弱体化・例外握り潰し・終了コード固定)、`find_undisclosed_changes`、
`check_references_exist` を使う。Parrhesiaの検出は「要確認の合図」なので、検出=判定不能、未実施=判定不能。

## 限界(保証しないこと)
- `samples/orders/judgments.json` は、このサンプル用にClaudeが書いた判定。実運用では別モデルや人間が書く想定
- 意味判定の質は判定者に依存する。引用検証は「でっち上げ」を防ぐが「読み違い」は防げない
- 実機検品が対応する操作は、ログイン・遷移・フォーム入力・登録の範囲。それ以外のaction種別は判定不能になる
- 実際のesplat画面・仕様には一切触れていない
- 「パッチ系」は『修正パッチ適用前後の回帰・差分検証』と解釈して実装した。DBマイグレーション等を指す場合は別途拡張が必要
- 実機検品の設計書記法が対応していない部品・操作(ドラッグ&ドロップ、ファイル添付、複数ウィンドウ等)は未対応。設計書に書けても検証しない項目は無い(未対応のaction種別は判定不能になる)
- 仕込み不具合の検出は、検査の穴を見つける試験として使った。実際に境界値の正常系、閾値の境界、ラベル操作などの穴が見つかり、追加した

## リポジトリ構成(anjo-da-maquina 配下)
- `parrhesia`: AI の不誠実さ(未申告の変更・存在しない参照など)の検出器。検品で差し込んで使う。
- `aidd-inspection`(このリポジトリ・検品所): 設計審査(要望↔設計書)・実機検品(設計書↔実機)・パッチ比較。
- `aidd-targets`: 検品対象システム群(要望・設計書・実機・独立判定)。テストは隣のフォルダ、または環境変数 `AIDD_TARGETS` を参照する。

## 判定の独立性(設計審査)
- 意味判定(judgments.json)は、設計者とは別の判定者が書く。`provenance.yaml` の designer と judge が同一なら判定不能(G1-06)。ただし同じモデル系列の別エージェントは「自己申告の独立」であり、人間の確認の代わりにはならない。
- 曖昧な要求は、人間の `resolution` が無ければ判定不能。設計者自身が解釈を確定した場合も判定不能(G1-03)。
- 判定の引用は逐語で検証し、紐づく要素を全て見ていない判定は無効。

## 実運用ログ
`docs/RUN_LOG.md`: AI が要望だけから作った会議室予約(`aidd-targets/samples/meeting_room`)に対する素の検査結果。検査ツール側の不備と成果物側の不備を分けて記録している。
