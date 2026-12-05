# vrc-cowan-reines-neutrino-LT

VRChat 物理学集会 LT 用スライド資料 — **ライネス＝コーワンの実験（逆ベータ崩壊の遅延同時計測）を、
Python の理想化ロジックと Geant4 の検出器応答シミュレーションの両方で追ってみる話** の発表用プロジェクト。

スライド本体は [reveal.js](https://github.com/hakimel/reveal.js) で構成し、
[lt-slide-template](https://github.com/s-sasaki-earthsea-wizard/lt-slide-template) をベースにしている。

**現状: 物理・数値モデルと共通データ契約を設計済み。Python の共通型・信号／背景生成器・観測候補選別器・表示専用の模式波形を実装し、生成から遅延同時計測まで結合検証済み。真値による評価・計数・遅延分布も実装・結合検証済み。E01〜E04 の正式数値実験（3 seed・6窓）を実行し、事前判定を満たす結果と発表用の F3〜F6 を生成済み。汎用 CLI・共通 v1 データの読み戻しを実装・検証済み。Geant4 の検出器応答は未実装。**

実装・数値実験の優先順位、依存関係、マイルストーンについては [実装・数値実験計画（案）](docs/implementation_plan.md) を参照。

Python の信号・背景生成、遅延同時計測、数値実験の事前検証条件は [M0-02 のモデル設計書](docs/python_coincidence_model.md) と [ADR-0002](docs/adr/0002-python-delayed-coincidence-model.md) を参照。

Python / Geant4 の共通データ形式、時刻・付与エネルギーの変換、真値・実行条件の保存は [M0-03 のデータ契約](docs/data_format.md) と [ADR-0003](docs/adr/0003-common-data-format.md) を参照。[手製のサンプルデータ](docs/examples/common_data_v1/README.md) でファイル間の対応を確認できる。

Python の共通型、設定、入力検証、乱数系列の実装方針は [M1-02 の設計書](docs/m1_02_common_models.md) と [ADR-0006](docs/adr/0006-common-models-config-rng.md) を参照。

信号・背景生成器の API、乱数の抽出順、検証結果は [M1-03 の実装・検証記録](docs/m1_03_generation.md) を参照。

候補形成・遅延同時計測の API と生成器からの接続例は [M1-04 の実装記録](docs/m1_04_coincidence.md)、選別の単体・結合テストおよび計画規模のスモーク結果は [M1-05 の検証記録](docs/m1_05_selection_tests.md) を参照。

表示専用のパルス形状・API と小規模な作図例は [M1-06 の設計・検証記録](docs/m1_06_pulse_shape.md) を参照。波形を選別の入力には使用しない。

真偽評価の API、指標・真値適用外・分布および検証結果は [M2-01 の実装・検証記録](docs/m2_01_evaluation.md) を参照。

汎用 CLI の生成・再選別・読み戻し検証は [M2-02 の実装・検証記録](docs/m2_02_simulation_io.md) を参照。

正式数値実験・統計判定は [M2-03 の結果](docs/m2_03_formal_experiments.md)、発表図・作図条件は [M2-04 の図の記録](docs/m2_04_presentation_figures.md) を参照。集計の正本は [formal-v1](data/results/formal-v1/aggregate.json)。

## ドキュメントと Wiki の運用

調査結果・設計メモ・ADR の詳細は `docs/` を正本とし、変更は PR でレビューする。[Wiki](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/wiki) は出典付きの要点と正本へのリンクを掲載する索引として運用する。
Wiki に全文を複製せず、レビュー中の内容を紹介する場合は対応する PR とその版を明示する。正式な更新は PR マージ後の `main` の内容に基づく。

## 概要

TODO — 発表の切り口、聞きどころを議論してから書く。

## ディレクトリ構成

```text
.
├── simulation/
│   ├── pylogic/            # 遅延同時計測ロジック（Python、uv）
│   └── geant4/              # 検出器応答シミュレーション（C++/CMake、Docker）
├── scripts/                  # data/ の生成・スライド用図の生成（Python）
├── data/                     # シミュレーション結果の要約データ
├── docs/                     # 構成メモ、物理メモ
└── slides-jp/                # reveal.js スライド
```

## 開発環境

- Python 3.12（[uv](https://github.com/astral-sh/uv) で管理）
- Node.js 24.23.0（M0-04 のスライド preview 検証版）
- Geant4（`simulation/geant4/Dockerfile` でビルド予定。11.4.3 を候補とし M3-01 で固定）
- [mise](https://mise.jdx.dev/) でツールチェーンのバージョンを管理（`.mise.toml`）

環境調査・スモークテスト結果と未検証事項は [M0-04 の開発環境調査](docs/development_environment.md) と [ADR-0004](docs/adr/0004-development-environment.md) を参照。

## セットアップ

```bash
mise install          # Python / Node.js / CMake / uv
make install          # uv.lock と package-lock.json に従って依存関係を導入
make test             # Python のテストを実行
make serve            # http://127.0.0.1:8000 でスライドを preview
```

Python のみ作業する場合は、ルートで以下を実行する。通常のシェルの Python や uv 管理の別の Python ではなく、mise が選択した Python 3.12 を明示して使用する。

```bash
mise exec -- sh -c 'uv sync --locked --python "$(command -v python)"'
mise exec -- sh -c 'uv run --locked --python "$(command -v python)" python -c "import cowan_reines"'
make test
```

ルートプロジェクトは workspace member `cowan-reines` に依存するため、`--all-packages` は不要。依存関係を変更するときだけ `uv lock` でロックを更新してレビューする。
Node.js の install script は preview のために無効化している。既存のスライド依存には npm audit の指摘が残っているため、preview はローカルに限定する（[環境整備の検証記録](docs/development_environment.md#6-m1-01-環境整備の検証記録)）。

Geant4 のビルドは Docker で行う想定（詳細未確定）:

```bash
docker build -t cowan-reines-sim simulation/geant4
```

## 使い方

### 汎用 CLI（M2-02）

まず小規模な合成実験を任意の出力先に生成し、保存した結果を検証する。
既存観測の再解析では、生成し直さず時間窓を変更できる。
下記はモデル検証用の小規模設定で、正式 E04 の条件ではない。

```bash
.venv/bin/python scripts/run_coincidence_sim.py generate \
  --config docs/examples/m2_02_small.json --seed 42 \
  --run-id example-s42 --data-dir /tmp/cowan-example
.venv/bin/python scripts/run_coincidence_sim.py validate \
  --input /tmp/cowan-example/raw/example-s42
.venv/bin/python scripts/run_coincidence_sim.py analyze \
  --input /tmp/cowan-example/raw/example-s42 \
  --window-us 2 4 8 16 --data-dir /tmp/cowan-example-analysis
```

`analyze` は元の観測・真値を保持し、別出力先への解析スナップショットを作る。
上書きはできないため、再実行時は未使用の保存先または生成 run ID を指定する。
設定、真値不完全時の動作、既存バンドルの検証の詳細は [M2-02](docs/m2_02_simulation_io.md) を参照。

### 正式実験・発表用の図

正式条件の再実行と作図は以下。既存の実行 ID は上書きしないため、再実行は出力先を変える。

```bash
.venv/bin/python -u scripts/run_formal_experiments.py --data-dir /tmp/cowan-reproduce
.venv/bin/python scripts/make_figures.py
```

図の再生成は保存済みの正式集計を読むだけで、生データは不要。詳細は M2-03 / M2-04 の記録を参照。

## その他

本プロジェクトは [reveal.js](https://github.com/hakimel/reveal.js)（MIT License）を利用している。
