# M2-02: 汎用 CLI と共通データ入出力

- 策定日: 2026-12-05 (JST)
- 対応: [Issue #23](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/issues/23)
- 根拠: [M0-03](data_format.md)、[M2-01](m2_01_evaluation.md)、[M2-03](m2_03_formal_experiments.md)
- 状態: 実装・検証・PR #24 のレビュー対応済み（main 未反映）。

## 1. 境界

生成・選別・評価の既存 API と共通スキーマ 1.0.0 を変更しない。選別には ObservationDataset と EnergyCuts、窓だけを渡す。真値は選別後の評価専用。正式実験の統計判定・データ・ドライバを変更しない。共通型に区間 ID を追加せず、保存時に区間と関連付ける。

## 2. CLI と設定

`scripts/run_coincidence_sim.py` に generate / analyze / validate を設ける。Python 3.12、既存の依存のみ。

generate は JSON 設定・seed・run ID・data ディレクトリを指定する。設定例（[実行用 JSON](examples/m2_02_small.json)）:

```json
{
  "experiment_id": "E04-small",
  "rng_experiment_id": 4,
  "observation_mode": "continuous",
  "duration_s": 0.1,
  "generation": {
    "tau_us": 4.0,
    "signal_rate_hz": 100,
    "prompt_rate_hz": 2000,
    "delayed_rate_hz": 2000
  },
  "windows_us": [1, 4, 16]
}
```

- `continuous`: duration_s、Poisson 個数。signal_count / duration_us を併用しない。
- `independent`: signal_count (正整数)、duration_us (正値)、率は 0。
- `truth_only`: signal_count (非負整数)、観測長・選別窓なし、率は 0。
- generation の省略項目は GenerationConfig の既定値。energy_cuts と triad_id は任意で既定値を使う。未知の設定キーは拒否する。窓は非負有限の異なる値、空配列なら未選別。
- `--window-us` で設定の windows_us を置換できる。run ID と出力先は必須。
- analyze は --input (raw)、--window-us、--data-dir を指定。--energy-cuts (JSON)、--run-id はエネルギー条件を変更する別解析に使用する。元データを再生成しない。窓だけの変更では元の run_id を保持し、元バンドルと異なる保存位置に新しい選別 ID のスナップショットを保存する。選別 ID は窓から決定的に割り当て、衝突時に接頭辞を加える。元の選別結果は元のバンドルに残る。
- validate は --input と --results (省略時は標準 sibling または同居 fixture) を指定し、raw と results の完全な決定的整合性を照合。完了後に終了コード 0、入力/出力/検証エラーは非 0。統計判定は再実施しない。既定の結果パスは入力の絶対位置（symlink を解決しない）から導出し、作業ディレクトリによる浅い相対パスや `.` と raw の別ストレージ配置に対応する。
- 入力に物理 tau がない場合、ヒストグラムを強制せず任意の --histogram-scale-us を明示して出力できる。尺度は metadata.histogram_scale_us に記録し、生成 tau と区別する。既存の tau がある場合はそれを既定尺度にする（histogram_scale_us が未指定または null のとき）。

## 3. v1 入出力と検証

- CSV は列名で読み、必須列の重複・不足・未知列・不正な行長を拒否。整数は十進の正規表記、実数は有限の binary64、nullable の空欄以外は欠損拒否。JSON は重複キー・非有限数 (指数オーバーフロー含む) を拒否する。
- 既存 ObservationDataset / TruthDataset を使用して区間・登録槽・主外部キーを検証する。観測時間・全6計数を台帳と照合。complete は両真値表を必須とする。incomplete は欠落している真値表を空として扱えるが、保存された既知行の参照と台帳計数は検証する。欠落を勝手に complete から incomplete に変えない。
- selection_settings の ID の一意性、rule_version=m0-02-v1、同じ EnergyCuts を確認。未選別・truth_only は候補表が空でペア出力なし。各候補・受理ペアを観測だけから再計算して行順に依存せず厳密照合する。
- summary は必須の計数・比率・単位・分母を再評価して照合。M2-01 の追加計数は存在する場合にも照合。評価適用外の理由と極大性は validation に保存する。生成遅延の統計を算出できる場合は標本数・和・平均を必須として照合 (独立浮動小数点和のみ rel_tol=1e-12)。適用外なら generation_statistics は null を必須とする。正式統計のモデル固有追加項目・事前判定は再判定しない。
- histograms.csv は任意。出力する場合は適用可能な5分布の全ビン (0件、オーバーフローを含む) を保存し、読取時に同じ尺度で再計算して照合。窓非依存分布は selection_id 空欄。tau/尺度がない fixture では分布は作らない。
- スキーマ版は厳密に 1.0.0 のみ対応。未知の互換的な JSON キーは入力を読み戻すオブジェクトに保持し、意味を推測しない。派生解析では元 metadata のコピーを source に保存し、旧選別・ハッシュ等を新結果の来歴と混同しない。
- raw_artifacts_sha256 がある場合は宣言されたファイルを照合し、共通 raw CSV がカバーされていることを確認する。新規書き出しの raw_artifacts_sha256 は共通 raw CSV と選別ペア CSV に限定し、source 配下の入力は provenance.input_artifacts で管理する。入力参照の相対パス/ハッシュを確認 (バンドル内のみ)。source_sha256 は過去の来歴であり現行コードの一致を要求しない。旧正式データのハッシュのみの dirty 来歴も読み戻せる。新規 dirty 実行はコードと条件のスナップショットを source に保存する。source_snapshot を宣言する場合はバンドル内の相対パスおよび非空の source_sha256 を必須とする。
- raw と results の metadata は同一バイト。出力は各保存先と同じファイルシステム内の一時領域で作成・読み戻し検証し、既存 ID を上書きせず results を最後に配置する。途中出力は正式バンドルと扱わない。派生解析は入力 metadata と観測・既知真値の入力ハッシュを記録する。

### 3.1 Python API

| API（`cowan_reines.bundle_io`） | 責務 |
| --- | --- |
| `read_bundle(raw)` | 入力条件・観測・真値・全計数の検証、metadata を含む Bundle の復元（元の選別・集計は再評価しない） |
| `validate_bundle(raw, results=None)` | 全選別、候補・ペア、summary、存在する histogram を再計算して照合し summary を含む Bundle を返す |
| `read_candidates(raw)` / `read_pairs(raw, selection_id)` | (observation_id, Candidate/Pair) の行の復元 |
| `read_histograms(path)` | nullable 境界を持つ分布行の復元 |
| `write_bundle(raw, results, bundle, source_raw=None)` | 一時出力先への v1 データ保存（ディレクトリ確保・完成検証・公開は呼出側） |

`analyze` は raw 入力を読み戻し、新しい選別を作る。以前の summary / pairs の再計算照合は `validate` で別に実行する。raw ハッシュが記録されていれば旧選別ファイルも含めてハッシュを照合する。旧 metadata は `source/input_metadata.json` に完全なコピーを保存し、入力観測・既知真値のファイルは元のバイト列を保持する。元のネイティブ輸送データまでコピーする機能ではない。入力参照に元 metadata とコピーした入力表のハッシュを記録する。元バンドル位置の説明用 source_bundle_path はリポジトリ内ならリポジトリ相対 POSIX パス、外部なら指定パスとする。

既知の m0-02-v1 理想モデルについては GenerationConfig、固定/Poisson 個数、観測モード別の event_placement、集約なしの response、背景率、PCG64/SeedSequence の用途別系列集合と seed_material を追加照合する。他モデルの追加設定の意味は推測せず、生成の再現性や Geant4 の変換を保証するものではない。旧 formal-v1 の RNG 実験 ID は各系列の seed_material に記録済みで、新しい明示キーの追加を旧データに要求しない。

## 4. 利用例

```bash
.venv/bin/python scripts/run_coincidence_sim.py generate \
  --config docs/examples/m2_02_small.json --seed 42 \
  --run-id example-s42 --data-dir /tmp/cowan-example
.venv/bin/python scripts/run_coincidence_sim.py validate \
  --input /tmp/cowan-example/raw/example-s42
.venv/bin/python scripts/run_coincidence_sim.py analyze \
  --input /tmp/cowan-example/raw/example-s42 --window-us 2 4 8 16 \
  --data-dir /tmp/cowan-example-analysis
.venv/bin/python scripts/run_coincidence_sim.py validate \
  --input /tmp/cowan-example-analysis/raw/example-s42
# Read the handcrafted Geant4-format sample without running Geant4.
.venv/bin/python scripts/run_coincidence_sim.py validate \
  --input docs/examples/common_data_v1
# Existing raw data must be available locally.
.venv/bin/python scripts/run_coincidence_sim.py validate \
  --input data/raw/formal-v1-E04-s42 --results data/results/formal-v1-E04-s42
```

## 5. 検証記録

検証日: 2026-12-05 JST。Python 3.12.16 / NumPy 2.5.5 / pytest 9.2.0。依存追加なし。正式統計結果とモデル、既存の正式試行ドライバは変更していない。

### 5.1 自動テストと独立検算

実装前に手製サンプルの期待値（信号3、観測ヒット10、候補3/2、適格対・受理2、真/誤1/1、未検出2、受理率1/3、純度1/2、時間率 1/0.00002）および契約違反のテストを記述した。

```bash
UV_CACHE_DIR=<temporary-cache> UV_NO_SYNC=1 MPLCONFIGDIR=<temporary-directory> make test
```

**485件合格（既存399＋追加86、8.13 s）。** 追加は bundle I/O 58件、CLI 28件。既存テストの期待値変更なし。

- CSV の列順・行順、正規十進整数、最大 ID 2⁵³−1、観測終端の直前の binary64 値の書出し・読み戻し、終端ちょうどの拒否、重複・孤立参照・未知版、JSON 重複キー・非有限値を確認。
- 手製 fixture の選別・計数・分子分母・単位、選別条件の共有、候補とペアの再計算照合、全6 metadata 計数、raw/results metadata のバイト一致、ハッシュと生成統計の改変拒否。
- 小規模 E01〜E04 相当の seed 42 の生成・読み戻しと別出力先への反復生成。raw CSV ハッシュ、summary/histograms のバイト一致（実行固有の来歴を除く）。空の真値のみ、未選別、窓0、端数窓、設定の窓の上書き、窓変更と EnergyCuts 変更時の ID 規則を確認。
- 元の行の真値ラベル交換、明示的な不完全真値・全真値ファイル未提供の解析で候補・ペアのバイト一致を確認。観測計数を保持し、適用されない真偽計数・比率は null。
- dirty 実行のコード・設定スナップショットのハッシュ、改変の拒否、空白を含むコマンド引数の復元、既存 raw/results の衝突、途中公開失敗の後始末、別保存先への raw シンボリックリンクと同一親ディレクトリ内 rename を確認（異なる物理ボリュームはマウントしていない）。
- §4 の例を新規一時保存先に生成・検証・再解析・再検証した。seed 42、生成3窓、再解析4窓。手製 fixture の CLI validate も成功。

スクラッチに標準ライブラリのみの独立参照を作成し、CLI が保存した小規模4実行（E01相当12生成遅延、E02相当背景各20,000 Hz・0.001 s、E03相当25独立区間・8 µs、E04相当信号5,000 Hz・背景各15,000 Hz・0.002 s、すべて seed 42）を読み取った。窓0/4/16/100 µs の12選別について、候補形成、全探索適格対、競合、貪欲順、真偽分類、分母・件数・比率・全ビンを独立に計算し全件一致した。これは正式実験・統計判定ではない。

スクラッチのコード複製に、正規整数表記、全計数照合、候補照合、ペア照合、summary 計数照合、raw SHA-256 照合、ヒストグラム照合、生成統計必須性、乱数系列照合をそれぞれ意図的に無効化する9変種を個別に投入し、全9変種を新規テストで検出した。参照・変種はコミットしていない。

### 5.2 既存の正式バンドル

```bash
for raw in data/raw/formal-v1-E*; do
  .venv/bin/python scripts/run_coincidence_sim.py validate \
    --input "$raw" --results "data/results/$(basename "$raw")" || exit 1
done
```

最終コードで E01〜E04、seed 42/43/44 の **全12実行・54選別が成功**（150.53 s）。各ヒット・候補・受理ペアを読み、各観測区間の選別を再計算した。全 summary の必須値と追加計数、適用可能な生成遅延の統計値・histograms のビンと分母、raw/results metadata の一致、旧拡張ハッシュを照合した。検証前後で formal-v1 関連全163ファイル（114 raw CSV を含む）の SHA-256 が一致した。正式実験を再生成したり、統計判定を再実施したりしていない。

### 5.3 未実施・対象外

- 非 v1.0.0 スキーマ・非 m0-02-v1 選別規則への自動移行、未定義の拡張の意味検証。
- Geant4 のネイティブ出力変換・輸送・ビン集約実行（M4）。手製 Geant4 形式の共通データ例だけを読み戻した。
- M2-03 の正式統計判定の再実行、発表用の図・スライド変更、VRChat 会場検証。
- OS の強制終了・停電時のクラッシュ復旧、実際に異なるボリュームをマウントした検証。通常のプログラム例外時の公開失敗はテストで後始末を確認した。raw/results の2箇所同時の原子的公開はできないため、両方揃って検証できることを完了条件とする。

## 6. PR #24 レビュー対応（2026-12-06 JST）

[レビュー対象 254bacc](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/commit/254bacce8cf7718066ed78eb76310b2f383a4b18) に対するマージ前推奨1件・軽微9件（計10件）に対応した。

- `find_results`: symlink を辿らず絶対位置から sibling を解決し、raw ディレクトリ内の相対 run ID、run 内の `.`、同居 fixture、raw の symlink 配置に対応。
- 新規 raw マニフェストは5共通表と選別ペア表だけを記録し、既存の source 入力参照とは分離する。旧マニフェストは引き続き読み戻せる。
- 明示 null のヒストグラム尺度は既存 tau にフォールバックし、スナップショットの有効な相対パスと非空ハッシュを必須とする。既知理想モデルのモード別 event_placement と非集約 response を照合し、生成統計の適用外は厳密に null を要求する。
- 派生解析の source_bundle_path はリポジトリ内で相対 POSIX パス、外部では指定パスとする。
- 重複観測 ID、正しいハッシュを持つ不完全マニフェスト、参照のバンドル内制約、共有カット・選別 ID、余分な選別出力、行長、集約幅、カット設定、summary の指標と validation、尺度なし分布、背景率などの負例を補強した。

### 対応後の検証

- 修正前の先行テストで不具合に対応する15件の失敗を確認した。その後、重複観測行と外部絶対パスのケースも追加した。
- 標準 `make test`: **521件合格（既存399＋M2-02追加122、レビュー前485＋36、10.26 s）**。M2-02 は I/O 82件と CLI 40件。既存期待値は変更していない。
- レビュアーが示したデータ形式・集計の検証変種 M2〜M14 はスクラッチで13/13検出を独立確認した。行長チェックの変種では厳密 zip の拒否は残るが、期待するエラー診断の相違を検出した。入力参照のバンドル内制約は、無害な一時ファイルで親参照と外部 symlink を拒否する2件の通常実装テストで直接確認した（M1 の変種自体は今回再実行していない）。
- 独立全探索参照を再実行し、小規模4実行・12選別の候補・ペア・適格対・競合・真偽・分布が一致。
- 最終実装の `validate --input data/raw/<run_id>`（結果パス省略）で既存正式データ全12実行・54選別を再検証（151.07 s）。検証前後の163ファイル（114 raw CSV を含む）の SHA-256 はすべて一致した。
- 正式実験の数値・来歴・専用ドライバと生成・選別・評価の既存実装、依存関係は無変更。統計の再実行、Geant4、物理的別ボリューム、Windows、強制停止時復旧は未検証。
