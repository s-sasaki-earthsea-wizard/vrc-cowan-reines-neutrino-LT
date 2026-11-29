# vrc-cowan-reines-neutrino-LT

## プロジェクト概要

**VRChat 物理学集会 LT 用スライド資料**。
ライネス＝コーワンの実験（逆ベータ崩壊の遅延同時計測）を題材に、

- Python で遅延同時計測の理想化ロジック（prompt/delayed 信号、同時計測ウィンドウ）を作り
- Geant4 で検出器応答（ジオメトリ、光量、時間分解能）まで再現する

スライド本体は `slides-jp/index.html`（reveal.js）。
[lt-slide-template](https://github.com/s-sasaki-earthsea-wizard/lt-slide-template) をベースにしている。

**現状: ディレクトリ構造のモックのみ。物理モデルの方針・スライド構成は未着手。**

## 発表の主題（この LT のスコープ）

- 対象集会: VRChat 物理学集会（物理に興味のある一般の聴衆。素粒子物理の予備知識は仮定しない）
- 題材: ライネス＝コーワンの実験（Cowan-Reines neutrino experiment、1956 年）
- 切り口: TODO — 議論してから確定する

## ディレクトリ構成

```text
.
├── simulation/
│   ├── pylogic/            # 遅延同時計測ロジック（Python、uv workspace member）
│   │   ├── src/cowan_reines/
│   │   └── tests/
│   └── geant4/              # 検出器応答シミュレーション（C++/CMake、Docker でビルド）
│       ├── include/ src/     # DetectorConstruction / PhysicsList / PrimaryGeneratorAction / RunAction
│       └── macros/
├── scripts/                  # simulation/ の出力 → data/ → スライド用図の生成（Python）
├── data/                     # シミュレーション結果の要約データ（生データは .gitignore 対象）
├── docs/                     # project_overview.md / talk_outline.md / physics_notes.md
├── .claude-notes/            # セッション記録（バージョン管理対象外）
└── slides-jp/                # reveal.js スライド（lt-slide-template 由来）
```

## 開発環境

- Python 3.12（[uv](https://github.com/astral-sh/uv) で管理。ルート `pyproject.toml` は uv workspace で
  `simulation/pylogic` をメンバーに持つ）
- Node.js 18 以上（reveal.js 5.x の要求）
- Geant4（`simulation/geant4/Dockerfile`。バージョン未確定、ビルドが重いため Docker に隔離）
- ツールチェーンのバージョン管理は [mise](https://mise.jdx.dev/)（`.mise.toml`）

## 言語設定

ユーザへの応答は **日本語**。スライド本文は日本語。
コード内のコメント、ログメッセージ、エラーメッセージ、docstring は **英語**。

## 開発ルール

### コーディング規約

- Python: PEP 8 準拠、関数 snake_case、クラス PascalCase、定数 UPPER_SNAKE_CASE、Docstring は Google Style
- C++（Geant4）: Geant4 の既存 example（B1 系）の命名規則に合わせる（クラス PascalCase、メンバ変数 `f` prefix）
- HTML / JS: インデントはスペース 2 文字

### Git 運用

- ブランチ戦略: `feature/*`, `fix/*`, `refactor/*`
- コミットメッセージ: 英文を使用、動詞から始める
- PR は main ブランチへ

### コミットメッセージ規約

- **1 コミット = 1 つの主要な変更**

プレフィックスと絵文字:

- ✨ feat: 新機能
- 🐞 fix: バグ修正
- 📚 docs: ドキュメント
- 🎨 style: コードスタイル修正
- 🛠️ refactor: リファクタリング
- ⚡ perf: パフォーマンス改善
- ✅ test: テスト追加・修正
- 🏗️ chore: ビルド・補助ツール
- 🚀 deploy: デプロイ
- 🔒 security: セキュリティ修正
- 📝 update: 更新・改善
- 🗑️ remove: 削除

**重要**: Claude Code を使用してコミットする場合は、必ず以下の署名を含める:

```text
🤖 Assisted by [Claude Code](https://claude.ai/code)

Co-Authored-By: Claude <noreply@anthropic.com>
```

## 現在の状態

- 2026-10-07: lt-slide-template からリポジトリを作成し、ディレクトリ構造のモックのみ作成。
  各ファイルは TODO プレースホルダ。物理モデルの方針（prompt/delayed 信号の定義、同時計測ウィンドウ幅、
  Geant4 ジオメトリの詳細度）とスライド構成は未議論
