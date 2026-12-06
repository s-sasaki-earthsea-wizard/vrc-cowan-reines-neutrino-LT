# M0-04: 開発・数値実験環境の調査

- 調査日: 2026-12-02（JST）
- 対応: [Issue #4](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/issues/4)
- 調査対象: main `956b7bc` の初期コード・設定
- 判断記録: [ADR-0004](adr/0004-development-environment.md)
- 状態: 環境調査・スモークテスト済み。Geant4 のビルドは M3-01/02 の実作業とする。

## 1. 検証結果

Apple Silicon Mac（Darwin arm64）上で確認した。Python と Node の追加依存関係は一時ディレクトリにインストールし、本体の依存関係やグローバル環境を変更していない。Docker の Ubuntu イメージは取得済み。

| 項目 | 確認した版・結果 |
| --- | --- |
| mise | 2026.10.17 |
| uv | 0.9.18 |
| Python | pyenv の 3.12.7（arm64）で実際に実行。通常のシェルは 3.13.2 |
| NumPy / Matplotlib / pytest | 一時 workspace で 2.5.5 / 3.11.2 / 9.2.0 を解決・import |
| Node.js / npm | 通常シェル 26.12.1 / 11.20.0。公式配布物で 24.23.0 / 11.21.3 も検証 |
| CMake | 4.4.4（ホスト、コンテナ内とは別） |
| Docker | Client / Server 29.9.2。Linux arm64・8 vCPU・約 3.8 GiB メモリ |
| ARM64 コンテナ | `docker run --rm --platform linux/arm64 ubuntu:24.04 uname -m` → `aarch64` |
| ホストストレージ | 調査時の空き約 70 GiB。Docker のディスク上限は未確認 |

通常の sandbox 内では uv が macOS System Configuration API に関する panic を起こし、Docker ソケットもアクセス不可だった。許可された環境で再試行し、上記の成功を確認した。sandbox による制約をホストやツール固有の不具合と混同しない。

## 2. Python と uv workspace

原則 Python 3.12 を使用。プロジェクトルートで `uv lock` / `uv sync` を管理し、検証したコマンドは以下。

```sh
uv sync --all-packages --python 3.12
uv run --all-packages --locked python -c 'import cowan_reines, numpy, matplotlib, pytest'
uv run --all-packages --locked pytest simulation/pylogic/tests
```

- 一時環境で `uv sync --all-packages` → 4 パッケージ import 成功。Matplotlib の Agg バックエンドで PNG を生成できた。
- 通常の `uv sync --locked` に戻すと `import cowan_reines` が ModuleNotFoundError となり、再度 `--all-packages` で成功した。ルートの `[tool.uv.sources]` だけでは workspace member はルートの依存関係にならない。
- pytest はテスト未実装のため収集 0 件（終了コード 5）。合格とは扱わない。
- ロックファイルは一時環境で生成したのみ。M1-01 でルートの依存関係宣言・Makefile と整合させ、実際の smoke test を追加して `uv.lock` をコミットする。その後は `--locked` を用いる。
- E01/E03 の厳密な分位点計算用の依存関係（SciPy 等）は M2-01/03 の実装前に選ぶ。今回の調査で追加しない。

## 3. スライド環境

reveal.js 5.1.0 の既存 `package-lock.json` で一時コピーに `npm ci --ignore-scripts --no-audit --no-fund` を実施し、803 パッケージを取得した。

`--ignore-scripts` は preview に不要な依存パッケージの install/postinstall スクリプト（例: `node-qunit-puppeteer` 関連のセットアップ）を実行しないための安全策。テスト実行時には必要なスクリプトとセットアップを改めて確認する。

- Node 26.12.1: Gulp タスク読込み時に yargs の ES module scope エラー（`require is not defined`）。
- Node 24.23.0: [公式配布物](https://nodejs.org/dist/v24.23.0/)の SHA-256 を公式チェックサムと照合。Gulp のタスク一覧を取得でき、`gulp serve --host 127.0.0.1 --port 18743` で `/index.html` と `/dist/reveal.js` の HTTP 200 を確認した。古い依存関係に関する警告は残る。
- Node 18 は [EOL](https://nodejs.org/en/about/eol) のため、検証できた Node 24.23.0 を `.mise.toml` に設定する。通常のシェルの Node とは区別して起動する。

再現手順（リポジトリのスライドを編集せずに preview するだけなら、コミット済み `dist/` も利用可能）。

```sh
mise install
mise exec -- node --version
cd slides-jp
mise exec -- npm ci --ignore-scripts
mise exec -- npm start
```

今回はブラウザ上のレンダリング、PDF 出力、通常の install script を含むテストスイート、依存関係の更新や脆弱性監査は未実施。M2-05/M5-05 にて実際の LT 表示を検証する。

## 4. Geant4 の構築見通し（調査）

第一候補は 2026-10-01 公開の [Geant4 11.4.3](https://geant4.web.cern.ch/download/)（ソースタグ [v11.4.3](https://github.com/Geant4/geant4/releases/tag/v11.4.3)）。採用版は M3-01 で固定し、その版の公式文書を使用する。

以下の公式ガイド 3 件の `/documentation/dev/` URL は調査時点（2026-12-02）で doc Rev11.4 を指していたが、最新版に追随する可変 URL である。M3-01 で採用版に対応する固定版の参照先へ差し替える。

- Ubuntu 24.04 + GCC 13 + CMake、Linux arm64 を第一候補とする。Ubuntu ARM64 コンテナ自体の起動は検証済みだが、Geant4 の Linux arm64 ビルド成功を意味しない。公式の [前提条件](https://geant4.web.cern.ch/documentation/dev/ig_html/InstallationGuide/gettingstarted.html) には Ubuntu 24.04/GCC 13 の試験実績と macOS ARM 対応が記載されている。Linux arm64 の実ビルドで確認する。
- GUI/可視化なしのバッチ実行を優先する。Qt/OpenGL/X11/GDML 等の追加依存は標準版では不要な限り導入しない。公式 B1 example を M3-02 の smoke test に用いる。
- Geant4 のコンテナとホスト側 Python は分離し、共通 CSV/JSON で接続する。ベースイメージの digest、ソースタグ/チェックサム、コンパイラ、CMake 設定、アーキテクチャとデータセットの版を M3-01 の実装で記録する。
- 2026-12-02 の Ubuntu 24.04 manifest digest は `sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b`。取得時の記録であり、Geant4 イメージを作成済みという意味ではない。

### データセット

[11.4.3 の公式ソースの dataset 定義](https://github.com/Geant4/geant4/blob/v11.4.3/cmake/Modules/G4DatasetDefinitions.cmake) を参照。標準データ（G4NDL、G4EMLOW、PhotonEvaporation 等）は同タグで定義された版を揃え、追加のオプションデータは採用する物理過程に応じて判断する。

公式 [インストールガイド](https://geant4.web.cern.ch/documentation/dev/ig_html/InstallationGuide/installguide.html) の手順に従って CMake のデータ自動取得機能または版に対応する公式アーカイブを使う。公式の [post-install guide](https://geant4.web.cern.ch/documentation/dev/ig_html/InstallationGuide/postinstall.html) に従い、実行時のデータ位置を確認する。M3-01 で利用予定のデータ一覧・版・整合性・格納先を記録し、`geant4-config --check-datasets` と実際のバッチ起動で確認する。

### 容量・所要時間

公式 11.4 ガイドの例では標準データの取得に約 0.5 GB が必要とされるが、採用版の実際の取得容量を保証する値ではない。M3-01 で G4NDL を含む利用予定データセットのアーカイブ合計容量と展開後の容量を実測・記録する。コンパイル用中間ファイル・コンテナ層の容量も別途必要。現在のコンテナのメモリ約 3.8 GiB を考慮して、初回は 2 並列程度から開始し、必要に応じて調整する。

計画用の暫定枠: 初回ビルド＋データ取得に 1–3 時間、ディスクに 10–20 GiB 程度の余裕を確保する（実測ではない。ネットワーク・メモリ・ビルド構成で変動する）。実行時ディスク使用量とビルド時間を M3-01 で測定し更新する。Docker Desktop のディスク上限・空き容量は未確認なので構築前に確認する。

## 5. 判断と M1 / M3 への引き継ぎ

| 対象 | 次の完了条件 |
| --- | --- |
| M1-01 | Python 3.12、ルートから import、lockfile を整備。`Makefile` の `install` / `serve` / `test` を更新し、workspace の同期・実行方法（`--all-packages` またはルート依存宣言）、`mise exec` によるツール選択、ロック済みの依存導入を整合させる。少なくとも 1 件の実際のテストを `make test` で収集・実行 |
| M3-01 | ベース digest・Geant4 版・データセットと公式文書の参照版を固定、ARM64 headless ビルド、データの確認、データ取得・展開容量の実測、計算資源と所要時間を記録 |
| M3-02 | 最小 example/application を数イベントで実行して正常終了 |
| M2-05 / M5-05 | Node 24 LTS でスライド preview・ブラウザ表示・発表環境/PDF を確認 |

Geant4 ビルドを Python 実装開始の条件にしない。Docker の調査結果をもって M3 の完了とはしない。

## 6. M1-01 環境整備の検証記録

2026-12-02（JST）、M0-04 の調査結果に基づきルートの workspace を整備した。上記 §2 は調査時の構成・結果であり、現行のセットアップ手順は [README](../README.md#セットアップ) を参照。

- ルートの依存に `cowan-reines` を追加し、通常の `uv sync --locked` で workspace member もインストールされる構成にした。両プロジェクトの Python 要件は `>=3.12,<3.13`、uv は 0.9.18、Node.js は 24.23.0。解決した依存とハッシュは `uv.lock` で管理する。
- `mise exec -- uv sync --locked` だけでは uv 管理の Python 3.12.12 が選ばれたため、Makefile では mise の PATH 上の Python を `--python` に明示した。
- スライドは既存の `package-lock.json` を `npm ci --ignore-scripts` で使用する。HTTP preview はループバックに限定する。

| 実行した検証 | 結果 |
| --- | --- |
| `mise install` | Apple Silicon Mac 上で Python 3.12.16 / uv 0.9.18 / Node.js 24.23.0 / npm 11.21.3 / CMake 4.5.1 を導入 |
| `make install` | mise の Python 3.12.16 で workspace を同期、npm 803 パッケージ導入 |
| `make test` | 2 件収集・2 件合格（workspace import、Agg による PNG 生成）。NumPy 2.5.5 / Matplotlib 3.11.2 / pytest 9.2.0 |
| ルートからの `import cowan_reines` | 成功。member の `src/cowan_reines/__init__.py` を読み込む |
| `mise exec -- uv lock --check` | 成功 |
| `make serve` | `127.0.0.1:8000/index.html` と `/dist/reveal.js` が HTTP 200。確認後停止 |

通常の sandbox では外部キャッシュ、ネットワーク、Git の書き込みが制限されるため、許可を得た環境で実行した。`npm ci` の監査出力には 41 件の指摘（low 1、moderate 9、high 28、critical 3）があり、非推奨・循環依存の警告も残る。依存更新・指摘の詳細調査は別タスクとし、外部への公開は行わない。

この段階は環境 smoke test のみであり、信号生成・選別器、E01〜E04、Geant4、ブラウザでの表示・PDF、通常の install script を含むスライドのテスト、他 OS 上の実行は未検証。

## 7. M2-05 スライド環境の置き換え

2026-12-06（JST）、M2-05 のスライド下書きにあわせて、スライドの実行環境を [lt-slide-template](https://github.com/s-sasaki-earthsea-wizard/lt-slide-template) の `811d0cffb8994fed0600fe9b8f001eb8bf34d4ed` の構成に置き換えた。上記 §3 と §6 のスライドに関する記述（npm、Gulp、`package-lock.json`）は調査時・M1-01 時点の構成で、現行の手順は [slides-jp/README.md](../slides-jp/README.md) を参照。

- reveal.js 5.1.0 のソース一式（`css/`、`js/`、`dist/`、`plugin/`、`test/`、`examples/`、`gulpfile.js`、`package.json`、`package-lock.json`）を外し、reveal.js 5.2.1 の npm の配布物の `dist/` と `plugin/` だけを `slides-jp/vendor/reveal.js/` に置いた。`scripts/update-reveal.sh` が integrity を照合して入れ直す。
- preview は Gulp ではなく Python 3 の `http.server`（`make serve`、既定は 127.0.0.1:8000）。Node.js と npm は preview に使わない。`make install` は Python の依存関係だけを同期する。
- フォント（Shippori Mincho B1、Zen Maru Gothic）は `scripts/subset-fonts.sh`（`make fonts`）で `index.html` の字に絞り、`slides-jp/vendor/fonts/` に同梱する。
- PDF は decktape（`make pdf`）。Node.js はこの用途にだけ使う。`.mise.toml` の Node.js 24.23.0 は変更していない。
- npm の依存を持たなくなったので、§6 に記録した `npm ci` の監査指摘 41 件の対象（開発用の依存）はリポジトリから無くなった。同梱した配布物そのものの監査は行っていない。

| 実行した検証 | 結果 |
| --- | --- |
| `make install` | mise の Python 3.12.16、uv 0.9.18 で workspace を同期（npm は実行しない） |
| `make test` | 399 件合格 |
| `make serve PORT=8139` | `index.html`、`vendor/reveal.js/dist/reveal.js`、`styles/talk.css`、`assets/images/title.svg`、`vendor/fonts/ZenMaruGothic-Medium.woff2` が HTTP 200。確認後停止 |
| `make fonts` | 4 つのサブセットを生成。`index.html` の字のうち、本文のフォント（Zen Maru Gothic）に無いのは自己紹介の絵文字だけ |
| headless Chrome 158.0.8127.108 で全 31 枚を表示・計測 | 本文の下端は最大 635.9 px（上限 636 px）。横のはみ出し、SVG ラベルの重なり・24 px 未満、未読込の画像、未描画の数式はいずれも 0 件。エラーは `favicon.ico` の 404 だけ |
| `PUPPETEER_EXECUTABLE_PATH=<手元の Chrome> make pdf` | decktape 3.16.1（Node.js 26.12.1 で起動）で 31 ページ、960 × 540 pt。同梱フォント以外は、自己紹介の絵文字（Apple Color Emoji）とコードブロック（Osaka-Mono）だけ |

表示時の外部への要求は、数式の KaTeX 0.19.1（jsDelivr）と、reveal.js の sky テーマが `@import` する Google Fonts の CSS。後者のフォント（Quicksand、Open Sans）はテーマの上書きで使っておらず、読み込まれないことを確認した。外部への要求をすべて遮断して表示すると、31 枚とフッターは表示されるが、数式のある 8 枚で `$...$` が描画されずにそのまま出る。発表や書き出しはネットワークのある状態で行う。

未検証: Puppeteer が自前でダウンロードする Chrome での PDF 書き出し（この Mac のキャッシュ `~/.cache/puppeteer` の Chrome は壊れていて起動しなかったため、手元の Chrome を指定した）、mise の Node.js 24.23.0 での decktape、`make update-reveal` の再実行、Linux など他の OS、VRChat の会場での表示。
