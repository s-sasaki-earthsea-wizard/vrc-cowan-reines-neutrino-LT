# M1-02: 共通型・設定・乱数系列

- 策定日: 2026-12-02（JST）
- 状態: 方針合意・実装・レビュー済み（PR #17 マージ）
- 根拠: [Python モデル](python_coincidence_model.md) §4・§8.3、[共通データ契約](data_format.md) §2–4・§6・§8
- 判断記録: [ADR-0006](adr/0006-common-models-config-rng.md)
- 関連: [M1-04 / M1-05 / PR #16](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/pull/16)

## 合意した設計判断

1. 共通型の ID は Python の `int` に統一する。NumPy の符号付き・符号なし整数スカラーからの変換を生成器・変換器の境界に限定する。真偽値、実数、文字列、範囲外の整数を暗黙に変換しない。CSV の十進整数文字列は将来の読取アダプタで形式を検証してから変換する。
2. 個々の型の検証に加え、実行内の主キーと外部キーに相当する制約をデータセット境界で確認する。異なる run は独立の名前空間とする。完全に同じ観測行の重複も拒否し、黙って取り除かない。
3. 生成ヒットを統合した後、独立乱数系列による `0..n_hits-1` の順列で ID を一度だけ割り当てる。真値やエネルギーに基づく並べ替えをしない。生成器への適用とヒット由来の対応付けは M1-03 で行う。
4. 永続化形式は v1 の CSV / JSON を維持する。SQLite は必要が生じた場合に再検討する。主キー検証のみを目的に Pandas や RDB を追加しない。
5. エネルギー条件は不変の `EnergyCuts` で表現する。既定値は M0-02 §4.2 に固定し、delayed 各槽の正値条件も固定する。非有限・負値、上下限の逆転、分類範囲の重複は設定生成時に拒否する。例外は上位の呼び出し側が処理し、不正な設定で実行を続けない。生成パラメータは別の `GenerationConfig` に保持する。

正式な E01〜E04 の生成・選別条件・統計判定は変更しない。エネルギー条件の異なる解析は v1 の契約どおり別の解析バンドルとする。

## 実装境界

| モジュール | 内容 |
| --- | --- |
| `models.py` | `Hit`、`Observation`、`ObservationDataset`、`Candidate`、`Pair`、評価用 `EventTruth`、`HitTruth`、`TruthDataset` |
| `adapters.py` | `normalize_id` による NumPy 整数スカラーの安全な正規化 |
| `config.py` | `EnergyCuts`、`GenerationConfig`、時間窓の検証 |
| `rng.py` | `StreamId`、`seed_material`、`make_rng` |

`Hit` は観測情報 4 項目のみを保持する。観測区間は `Observation` に保持し、区間の分離・run 内での hit ID の一意性・登録 detector を `ObservationDataset` で検証する。真値データは別の `TruthDataset` に保持し、`validate_truth(observed, truth)` で実行内の参照整合性を確認する。真値が不完全でも観測入力自体は利用可能であり、真値を選別器に渡さない。

`GenerationConfig` は生成モデルの共通パラメータを保持する。発生率の既定値は 0 であり、正式な実験ごとの率・観測時間・固定個数は生成器の呼び出し側で明示する。時刻等は共通型で Python の `int` / `float` から binary64 に正規化する。生成器は NumPy の物理量スカラーを境界で明示的に Python の `float` へ変換する。

候補化 API は PR #16 の叩き台に `energy_cuts` の引数を追加する方針。候補分類・ペアリング・候補のヒット参照／ペアの制約の検証は M1-04 / M1-05 で行う。共通型のみでアルゴリズムの正しさが保証されたとはしない。

`Candidate` / `Pair` は `observation_id` を持たない。M1-04 で区間単位の呼び出しと結果との対応を呼び出し側に保持する方針に確定した。CSV の `observation_id` 必須列は変更しない。詳細は [M1-04 の実装記録](m1_04_coincidence.md) を参照。

## 乱数系列

乱数エンジンを `PCG64`、初期化を `SeedSequence([seed, experiment_id, stream_id])` とする。`experiment_id` は E01〜E04 の数値部分。seed は `0..2^32-1`、experiment_id は `1..2^32-1` の Python 整数とする（共通 ID とは異なる上限）。

NumPy の `SeedSequence` は大きな整数を複数の 32 bit 語に展開して連結するため、例えば `[2**32 + 5, 1, 3]` と `[5, 2**32 + 1, 3]` は同じエントロピー語列になる。各項目を 1 語に制限し、この入力表現の曖昧さを排除する。乱数エンジンの内部状態への一般的な単射性を保証するものではない。既定シード 42〜44、実験 ID 1〜4 の系列は変更しない。

| ID | 名前 |
| ---: | --- |
| 1 | SIGNAL_COUNT |
| 2 | SIGNAL_TIME |
| 3 | SIGNAL_DELAY |
| 4 | SIGNAL_PROMPT_ENERGY |
| 5 | SIGNAL_DELAYED_ENERGY |
| 6 | BACKGROUND_PROMPT_COUNT |
| 7 | BACKGROUND_PROMPT_TIME |
| 8 | BACKGROUND_PROMPT_ENERGY |
| 9 | BACKGROUND_DELAYED_COUNT |
| 10 | BACKGROUND_DELAYED_TIME |
| 11 | BACKGROUND_DELAYED_ENERGY |
| 12 | HIT_ID_ASSIGNMENT |
| 13 | CORRELATED_COUNT |
| 14 | CORRELATED_TIME |
| 15 | CORRELATED_DELAY |
| 16 | CORRELATED_PROMPT_ENERGY |
| 17 | CORRELATED_DELAYED_ENERGY |

13〜17 は E09 の相関背景で追加した（[E09 計画](e09_correlated_background_plan.md#モデルe04-からの変更点)）。相関背景の源ごとに、`experiment_id` の位置に源の系列キー（炉非依存 901、炉連動 902）を入れて初期化する。1〜12 の番号と E01〜E04 の系列は変えていない。

`make_rng` は呼び出すたびに同じ初期状態の新規生成器を作る。M1-03 で各系列を試行につき一度初期化し、系列内での抽出順を固定する。実際に使用した系列の初期化材料と抽出順は M2 でメタデータに記録する。乱数系列は窓幅ごとに再初期化しない。

## 検証状況

- Python 3.12.16、NumPy 2.5.5、pytest 9.2.0、ロック済み環境。M1-02 単独実装時は 82 件合格（環境 smoke 2 件、M1-02 追加 80 件）。型変換・境界値・重複・区間・登録 detector・真値参照・設定不変性・乱数系列の再現性と独立性を検証した。
- PR #17 のレビュー対応後、標準の `make test` で **140 件合格**（環境 smoke 2 件、M1-02 94 件、M1-03 44 件）。32 bit 境界・エントロピー衝突の回帰テスト 6 件、エネルギー範囲の端点・ゼロ値 3 件、レコードの制約 5 件を追加。上限の修正前には拒否側の 4 件が失敗し、修正後に全件合格した。スクラッチでエネルギー条件・レコード制約の 7 変種を作成し、追加テストが全変種を検出することも確認した。
- 注記: キャッシュ書込を制限するサンドボックス内に限り、既存 venv を使う `UV_CACHE_DIR=$(mktemp -d) UV_NO_SYNC=1 MPLCONFIGDIR=$(mktemp -d) make test` で回避できる。標準のコマンド自体に問題はない。
- M1-02 単独の検証時点では、M1-03 の実生成器との接続は未検証。その後の接続結果は [M1-03 の実装・検証記録](m1_03_generation.md) を参照。
- M1-04 の実選別器、PR #16 の先行テスト 77 件、生成器との統合は [M1-05 の検証記録](m1_05_selection_tests.md) を参照。CSV / JSON 読取・保存の往復、Geant4 変換、E01〜E04 の正式試行は後続工程で検証する。
