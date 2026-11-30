# vrc-cowan-reines-neutrino-LT

VRChat 物理学集会 LT 用スライド資料 — **ライネス＝コーワンの実験（逆ベータ崩壊の遅延同時計測）を、
Python の理想化ロジックと Geant4 の検出器応答シミュレーションの両方で追ってみる話** の発表用プロジェクト。

スライド本体は [reveal.js](https://github.com/hakimel/reveal.js) で構成し、
[lt-slide-template](https://github.com/s-sasaki-earthsea-wizard/lt-slide-template) をベースにしている。

**現状: ディレクトリ構造のモックのみ。中身は未実装。**

実装・数値実験の優先順位、依存関係、マイルストーンについては [実装・数値実験計画（案）](docs/implementation_plan.md) を参照。

Python の信号・背景生成、遅延同時計測、数値実験の事前検証条件は [M0-02 のモデル設計書](docs/python_coincidence_model.md) と [ADR-0002](docs/adr/0002-python-delayed-coincidence-model.md) を参照。

Python / Geant4 の共通データ形式、時刻・付与エネルギーの変換、真値・実行条件の保存は [M0-03 のデータ契約](docs/data_format.md) と [ADR-0003](docs/adr/0003-common-data-format.md) を参照。[手製のサンプルデータ](docs/examples/common_data_v1/README.md) でファイル間の対応を確認できる。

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
- Node.js 18 以上（reveal.js 5.x の要求）
- Geant4（`simulation/geant4/Dockerfile` でビルド。バージョン未確定）
- [mise](https://mise.jdx.dev/) でツールチェーンのバージョンを管理（`.mise.toml`）

## セットアップ（予定・TODO）

```bash
mise install          # Python / Node.js / cmake のバージョンを揃える
uv sync               # Python 依存関係のインストール（ルート + simulation/pylogic）
cd slides-jp && npm install
```

Geant4 のビルドは Docker で行う想定（詳細未確定）:

```bash
docker build -t cowan-reines-sim simulation/geant4
```

## 使い方

TODO — 実装が進んだら書く。

## その他

本プロジェクトは [reveal.js](https://github.com/hakimel/reveal.js)（MIT License）を利用している。
