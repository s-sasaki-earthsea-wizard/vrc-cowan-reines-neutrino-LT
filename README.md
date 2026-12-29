# vrc-cowan-reines-neutrino-LT

VRChat 物理学集会 LT 用スライド資料 — **ライネス＝コーワンの実験（逆ベータ崩壊の遅延同時計測）を、
Python の理想化ロジックと Geant4 の検出器応答シミュレーションの両方で追ってみる話** の発表用プロジェクト。

スライド本体は [reveal.js](https://github.com/hakimel/reveal.js) で構成し、
[lt-slide-template](https://github.com/s-sasaki-earthsea-wizard/lt-slide-template) をベースにしている。

**現状: 物理・数値モデルと共通データ契約を設計済み。Python の共通型・信号／背景生成器・観測候補選別器・表示専用の模式波形を実装し、生成から遅延同時計測まで結合検証済み。真値による評価・計数・遅延分布も実装・結合検証済み。E01〜E04 の正式数値実験（3 seed・6窓）を実行し、事前判定を満たす結果と発表用の F3〜F6 を生成済み。汎用 CLI・共通 v1 データの読み戻しを実装・検証済み。Python 優先版（30 分）のスライドの下書きを作成済み（史実の一部の確認と通しリハーサルは未実施）。Geant4 の陽電子即発応答（E05）、中性子捕獲（E06）、Cd の量への依存（E10）も検証し、E05 と E10 をスライドの本編に入れた。遅延同時計測だけでは除けない背景として、相関背景と原子炉 ON/OFF の差引き（E09、Python）、外から来た中性子と遮蔽（E11）、宇宙線ミューオンと 3 槽目の veto（E12）を調べ、図を生成済み（スライドへの配置は未実施）。逆ベータ崩壊の陽電子と中性子を同じ事象で追跡し、Cd の量を当時の 3 水準に変える確認（E07）と、Cd-113 の数密度と標的の材料の効果を分ける追加の計算も行った（スライドには入れていない）。**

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

スライドの構成、プレビュー・PDF 書き出しの手順、書き方の規約は [slides-jp/README.md](slides-jp/README.md) を参照。

## ドキュメントと Wiki の運用

調査結果・設計メモ・ADR の詳細は `docs/` を正本とし、変更は PR でレビューする。[Wiki](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/wiki) は出典付きの要点と正本へのリンクを掲載する索引として運用する。
Wiki に全文を複製せず、レビュー中の内容を紹介する場合は対応する PR とその版を明示する。正式な更新は PR マージ後の `main` の内容に基づく。

## 概要

1956 年にライネスとコーワンがニュートリノを検出した実験を、Python と Geant4 のシミュレーションで追いかける。
「一瞬遅れて 2 回光る」信号には、偶然の一致、宇宙線、原子炉から漏れた中性子という、よく似た偽物がある。
それぞれがどれだけ紛れ込み、カドミウムの有無、原子炉の停止、遮蔽でどこまで除けるかを、計算で確かめた。

## ディレクトリ構成

```text
.
├── simulation/
│   ├── pylogic/            # 遅延同時計測ロジック（Python、uv）
│   └── geant4/              # 検出器応答シミュレーション（C++/CMake、Docker）
├── scripts/                  # data/ の生成・スライド用図の生成（Python）、スライドのフォントと reveal.js の更新（sh）
├── data/                     # シミュレーション結果の要約データ
├── docs/                     # 構成メモ、物理メモ
├── zenodo/                   # Zenodo で公開するデータセットの設定と文書
└── slides-jp/                # reveal.js スライド（reveal.js とフォントは vendor/ に同梱）
```

E05 の成立割合・物理検算・発表図は [陽電子の即発応答の結果](docs/e05_positron_response_results.md) に記録した。
E06 では捕獲時刻・核種・検出槽への付与を記録した。[中性子の捕獲と遅延応答の結果](docs/e06_neutron_response_results.md)
E10 では標的の Cd の量だけを変え、遅延信号の数と時刻の変化を調べた。[Cd の量と遅延時間の結果](docs/e10_cadmium_dependence_results.md)
E07 では逆ベータ崩壊の陽電子と中性子を同じ事象で追跡し、Cd/H を 0、0.005、0.010 に変えて、時間差の分布と対の数を調べた。[逆ベータ崩壊と Cd の量の結果](docs/e07_ibd_cadmium_results.md)
追加の計算では Cd の同位体比だけを変え、Cd-113 の数密度と、それ以外の標的の材料の効果を分けた。[Cd-113 と材料を分けた結果](docs/e07_cd113_substitution_results.md)
E09 では信号と同じ遅延の相関背景を足し、純度の上限と原子炉 ON − OFF の差引きで残るものを調べた。[相関背景と ON/OFF の差引きの結果](docs/e09_correlated_background_results.md)
E11 では外から入る中性子が遅延信号に見えるものを作ることと、水素を含む遮蔽による減衰を調べた。[外から入る中性子と遮蔽の結果](docs/e11_external_neutron_shield_results.md)
E12 では突き抜ける宇宙線ミューオンの偽の候補が、エネルギーの条件と 3 槽目の veto でどれだけ残るかを調べた。[宇宙線ミューオンと veto の結果](docs/e12_cosmic_muon_veto_results.md)

## 開発環境

- Python 3.12（[uv](https://github.com/astral-sh/uv) で管理）
- Node.js 24.23.0（スライドを PDF に書き出す decktape にだけ使う。preview には不要）
- Geant4 11.4.3（Ubuntu 24.04 / Linux arm64 の Docker バッチ）
- [mise](https://mise.jdx.dev/) でツールチェーンのバージョンを管理（`.mise.toml`）

環境調査・スモークテスト結果と未検証事項は [M0-04 の開発環境調査](docs/development_environment.md) と [ADR-0004](docs/adr/0004-development-environment.md) を参照。

## セットアップ

```bash
mise install          # Python / Node.js / CMake / uv
make install          # uv.lock に従って Python の依存関係を導入
make test             # Python のテストを実行
make serve            # http://127.0.0.1:8000 でスライドを preview（Python 3 の http.server）
make fonts            # スライドの文字を変えたあと、同梱フォントのサブセットを作り直す
make pdf              # decktape で slides-jp/slides-jp.pdf に書き出す
```

Python のみ作業する場合は、ルートで以下を実行する。通常のシェルの Python や uv 管理の別の Python ではなく、mise が選択した Python 3.12 を明示して使用する。

```bash
mise exec -- sh -c 'uv sync --locked --python "$(command -v python)"'
mise exec -- sh -c 'uv run --locked --python "$(command -v python)" python -c "import cowan_reines"'
make test
```

ルートプロジェクトは workspace member `cowan-reines` に依存するため、`--all-packages` は不要。依存関係を変更するときだけ `uv lock` でロックを更新してレビューする。
スライドは reveal.js 5.2.1 のビルド済みの配布物とフォントを `slides-jp/vendor/` に同梱しているので、preview に Node.js と npm は要らない。以前の npm と Gulp による構成（`package-lock.json`）は M2-05 で外した（[スライド環境の置き換えの記録](docs/development_environment.md#7-m2-05-スライド環境の置き換え)）。`make serve` は既定でループバック（127.0.0.1）だけに公開する。

Geant4 をビルドして公式 B1 の 3 イベントを確認する。E05・E06・E10 の実行と再検証の手順は [シミュレーションの手順](simulation/README.md) を参照。

```bash
make geant4-build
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
# Other figures: --batch-id e05-v1, e06-v1, e07-v1, e07-cd113-v1, e10-v1, e11-v1 or e12-v1 (Geant4), e09-v1 (Python)
```

図の再生成は保存済みの正式集計を読むだけで、生データは不要。詳細は M2-03 / M2-04 の記録を参照。

### 生データ（Zenodo）

生データ（約 8.2 GB、圧縮して約 2.9 GB）は Git に入れず、集計と一緒に Zenodo で公開している: [doi:10.5281/zenodo.25713612](https://doi.org/10.5281/zenodo.25713612)（版 1.0.0、タグ [`dataset-v1.0.0`](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/tree/dataset-v1.0.0)）。
データを使うときは、次のように引用してほしい。

> Sasaki, S. (2026). Simulations of the Cowan–Reines neutrino experiment: delayed coincidence, detector response and backgrounds (Python and Geant4) (1.0.0) [Data set]. Zenodo. https://doi.org/10.5281/zenodo.25713612

梱包、検査、公開の手順は [zenodo/README.md](zenodo/README.md) を参照。

## ライセンス

このリポジトリで作成したコード・文書・スライド・図・計算結果は、Apache License 2.0 またはそれ以降の版（利用者が選択）で利用できる。全文は [LICENSE](LICENSE) を参照。
Zenodo で公開しているデータセット（生データと集計、[doi:10.5281/zenodo.25713612](https://doi.org/10.5281/zenodo.25713612)）は CC BY 4.0 とする。`data/results/` の集計は両方に含まれ、どちらの条件でも利用できる（[zenodo/README.md](zenodo/README.md)）。
第三者の著作物とテンプレート由来の部分は対象外で、それぞれの条件に従う（[NOTICE](NOTICE)）。

## その他

スライドは [reveal.js](https://github.com/hakimel/reveal.js)（MIT License）と [lt-slide-template](https://github.com/s-sasaki-earthsea-wizard/lt-slide-template)（Apache License 2.0）を利用している。
同梱している第三者の著作物（reveal.js、highlight.js、marked、フォント）とテンプレート由来の部分の条件は [NOTICE](NOTICE) を参照。
