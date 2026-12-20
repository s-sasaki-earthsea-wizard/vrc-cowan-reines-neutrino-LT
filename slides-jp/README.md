# スライド

VRChat 物理学集会 LT「見えないニュートリノを、どう見つけたのか？ 〜ライネス＝コーワン実験を数値実験で追体験する〜」の発表スライド。

## 概要

- [構成案](../docs/talk_outline.md) に沿った下書き（M2-05）。Python の数値実験（E01〜E04）に、Geant4 の結果を 2 枚（E05 と E10）加えてある
- 本編 31 枚と Appendix 13 枚。歴史、反応、検出器の説明（前史 3 枚、捕まえ方 1 枚、陽電子と中性子の仕組み 2 枚、ガンマ線の検出の仕組み 1 枚、1953 年と 1956 年の図 2 枚）と、合成した記録の 1 枚、Geant4 の 2 枚を増やしたので、持ち時間は 30 分を超えている。
  時間の配分は素材をそろえてから見直し、本編から外したスライドは Appendix に移して補足に使う。新しいスライドのノートは「持ち時間: 未配分」
- 各スライドの発表者ノート（`Note:`）に、持ち時間と話の運びを書いてある。プレビュー中に S キーを押すと発表者ウィンドウに出る
- ノートの `【要確認】` は、発表までに一次文献で確かめる項目。`grep -n '【要確認】' slides-jp/index.html` で一覧できる

| 章 | スライド | 持ち時間 | 構成案の節 |
| --- | --- | --- | --- |
| はじめに | 1〜4 | 1:00 | #1 |
| 歴史 | 5〜9 | 未調整（年表のみ 2:00） | #2 |
| 反応と検出器 | 10〜16 | 未調整 | #3、#4 |
| 時間差で選ぶ | 17〜18 | 4:00 | #4、#5 |
| 数値実験 | 19〜24 | 10:00 と未配分 1 枚（20） | #6、#7 |
| 粒子で確かめる | 25〜26 | 未配分 | #8 |
| 発見とは | 27〜28 | 3:00 | #9 |
| まとめ | 29〜31 | 1:00 | #10 |
| Appendix | 32〜44 | — | 1953 年と 1956 年の装置の比較、1956 年の検出器の部品、補足の図（F3、F4、F6）、Python と Geant4 の条件、全窓の結果、横取りの実例、限界、文献、再現手順 |

### 数値と図の出所

- 数値実験のスライドの数値は、正式試行の集計の値。当時の実測値ではない
  - Python（E01〜E04）: [`data/results/formal-v1/aggregate.json`](../data/results/formal-v1/aggregate.json)（[M2-03 の結果](../docs/m2_03_formal_experiments.md)）
  - 陽電子（E05）: [`data/results/e05-v1/aggregate.json`](../data/results/e05-v1/aggregate.json)（[E05 の結果](../docs/e05_positron_response_results.md)）
  - Cd の量（E10）: [`data/results/e10-v1/aggregate.json`](../data/results/e10-v1/aggregate.json)（[E10 の結果](../docs/e10_cadmium_dependence_results.md)）
- グラフと波形（`assets/images/` の `F*.svg` と、`record_and_pairs.svg` など内容で名付けた 7 点）は `scripts/make_figures.py` の出力をそのまま使っている（[M2-04 の図の記録](../docs/m2_04_presentation_figures.md)）。
  スライドで使うのは F3、F4、F6 と内容で名付けた 7 点。F5、F7、F7b は使っていない
- 波形の例（20、22、23、40）は、正式試行の生データから規則で選んだ [`examples.json`](../data/results/formal-v1-waveforms/examples.json) を描いたもの。パルスの形は表示用で、実測の波形ではない
- スライド内の模式図（インライン SVG）と表紙の `assets/images/title.svg` は手描きの説明図で、実測でも数値実験の出力でもない
- 史実と文献は [物理メモ](../docs/physics_notes.md) の R1〜R8 に従う

## 開発環境

[reveal.js](https://github.com/hakimel/reveal.js) 5.2.1 と [lt-slide-template](https://github.com/s-sasaki-earthsea-wizard/lt-slide-template) の「水彩の地図帳」テーマで作っている。
reveal.js は npm の配布物からビルド済みの `dist/` と `plugin/` だけを `vendor/reveal.js/` に入れてあるので、プレビューに Node.js は要らない（Python 3 があれば足りる）。

## 使い方

### プレビュー

リポジトリ直下で次を流すと、ローカルサーバー（Python 3 の `http.server`）が起動する。止めるときは Ctrl-C:

```bash
make serve
```

ブラウザで <http://127.0.0.1:8000> を開く。

- ポートは `make serve PORT=8080` で変えられる。
  同じネットワークの別の端末から見るときは `make serve HOST=0.0.0.0` にする（同じネットワークの誰からでも見える）
- `PORT` と `HOST` はコマンドラインで渡す。export した環境変数は効かない
- ただの静的サーバーなので、ファイルを変えても自動では再読み込みされない。ブラウザで再読み込みする（URL にスライドの番号が入るので、見ていたスライドに戻る）。
  CSS や画像が古いままに見えるときは Cmd+Shift+R（Windows と Linux では Ctrl+Shift+R）で読み直す
- 数式の KaTeX は jsDelivr から読むので、数式の表示にはネットワークが要る。つながらないと、数式のあるスライドで `$...$` がそのまま出る

### フォントのサブセットを作り直す

見出しと本文のフォントは、スライドで使う字だけに絞って `vendor/fonts/` に同梱している。
**スライドの文字を変えたら**、リポジトリ直下で次を流す。google/fonts から元の TTF を取ってきて（`.cache/fonts/`、git の対象外）、`index.html` で使っている字とかな・英数・記号に絞る。[uv](https://docs.astral.sh/uv/) が要る。

```bash
make fonts
```

### PDF に書き出す

[decktape](https://github.com/astefanutti/decktape) で `slides-jp/slides-jp.pdf` に書き出す（git の対象外）。decktape は `npm install -g decktape` で入れる。

```bash
make pdf
```

- 数式の KaTeX を読むので、書き出しにはネットワークが要る
- スライドの文字を変えたときは、先に `make fonts` を流す
- decktape が使う Puppeteer の Chrome が起動しないときは、手元の Chrome を環境変数で指定する:

  ```bash
  PUPPETEER_EXECUTABLE_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" make pdf
  ```

- Linux では AppArmor の制限のため `--no-sandbox` を既定にしている。`make pdf DECKTAPE_ARGS=...` で decktape のオプションを置き換えられる

### reveal.js を入れ直す

`vendor/reveal.js/` は直接編集しない。リポジトリ直下で次を流すと、`scripts/update-reveal.sh` に固定した版を入れ直す（curl、openssl、tar を使う。Node.js は要らない）。

```bash
make update-reveal
```

版を上げるときは、`scripts/update-reveal.sh` の先頭のコメントの手順で版と integrity を書き換え、全スライドの表示を確かめてから、リポジトリ直下の [NOTICE](../NOTICE) の版も直す。

## スライドの書き方

メインファイルは `index.html`。Markdown を `<textarea data-template>` に書く。

### ファイルの役割

| ファイル | 役割 |
| --- | --- |
| `index.html` | スライド本文と、フッターを作るスクリプト |
| `styles/custom-style.css` | lt-slide-template のテーマ。**テンプレートと同一に保つ**（再同期できるようにするため） |
| `styles/talk.css` | この発表だけの追加。テーマの後に読む |
| `vendor/` | reveal.js とフォント。直接編集しない |
| `assets/images/` | 図（`scripts/make_figures.py` の出力）、表紙の絵、アイコン、QR コード |

### 版面

- **1280×720（16:9）。** 見出しが上、本文はフッターとのあいだで縦に中央寄せ。
  本文はフッター（上端 652 px）より上、下端 636 px までに収める。はみ出したら文を削るか図を小さくする
- スライドの区切りは「`---` だけの行」。発表者ノートは各スライドの末尾に `Note:` で書く
- **章とフッター。** 章の最初のスライドに `<!-- .slide: data-chapter="章名" -->` を書くと、次の章までがその章になる。
  フッター（章名・進捗バー・ページ番号）は `index.html` の `buildFooters` が作る。
  表紙は `class="title-slide"`、Appendix の扉は `class="divider" data-appendix="true"`（ここから先は章名だけ出す）
- 表紙の絵は `assets/images/title.svg`（16:9。下 192 px は題の帯で隠れる）
- 配色を変えるときは、`styles/custom-style.css` を書き換えず、`styles/talk.css` で `--atlas-*` 変数を上書きする（本文は地に対し 4.5:1 以上）。
  図の即発＝青、遅延＝橙は `styles/talk.css` の `--talk-prompt` / `--talk-delayed`（`scripts/make_figures.py` の図と同じ対応。丸とひし形でも区別する）

### 部品

- テーマの部品: `simple-box`（箱）、`highlight-box`（要点）、`results-box`（表）、`summary-list`（まとめ）、`caption`、`credit`。
  文字を詰めるときは `dense`。表は HTML の `<table>` で書く
- 図と文を横に並べるときは `two-column` の中に `column-figure`（図の幅のまま）と `column-text`（残りの幅）を置く
- 図の一部だけを見せるときは、画像を編集せず `figure-crop`（縦横とも切るなら `figure-crop figure-crop-2d`）で切り抜く。手順は `custom-style.css` のコメント
- この発表の追加（`styles/talk.css`）:
  - `figure-wide`: 題を持たない横長の図を、本文の幅いっぱいに出す。図は表示サイズ（96 px/in）で描いてあるので、`width` と `height` を変えない
  - `confusion`: 混同行列の表。`prompt-mark` / `delayed-mark`: 文中の即発（●）と遅延（◆）の印
  - `figure-plate` と `img.plate`: 題を持つ 16:9 の図（F3、F4、F6）をスライド全面に出す。フッターは出ない
  - `reaction`（`.term` / `.op`）: 反応式を、項ごとの名前と役割つきで並べる
  - `box-row` と `box-title`: 箱を横に並べる
  - `ratio` と `ratio-line`: 日本語の項を持つ分数（KaTeX を使わない）
  - `big-number`、`numeric-table`、`tr.mark`: 持ち帰ってほしい数字、右寄せの数値列、強調する行
- **`.progress` などのクラス名を自作しない。** reveal.js 自身のクラス（`.progress`、`.controls`、`.slide-number` など）とぶつかる

### 模式図（インライン SVG）

- `svg.diagram` で書き、ラベルは表示上 24 px 以上にする
- **SVG の中に空行を入れない。** Markdown の HTML ブロックがそこで切れる
- `marker` などの `id` は文書全体で一意にする（`s8-blue`、`s10-arrow` のようなスライド番号か、`h53-arrow`、`sr56-stack` のような内容の略号を付ける。
  スライドを足すと番号がずれるので、新しい図は内容の略号にしている）

### 数式と文字

- 数式は KaTeX（`$...$` / `$$...$$`）。版は `index.html` の `Reveal.initialize` の `katex: { version: '0.19.1' }` で固定している
- Markdown の中の数式で `\{`、`\,`、`\;`、`\|` を使わない。Markdown のエスケープとして消える（`\lbrace`、`\lvert` などで書く）。`<` は `\lt` と書く
- 下付き文字 `_` を 2 つ以上含む数式は、空行を挟まない `<div>` で囲む。Markdown が `_..._` を強調として食う
- 太字の中身が `+` などの記号で始まるときは `**` ではなく `<b>` を使う
- 本文のフォント（Zen Maru Gothic）には下付き数字 `₂`（U+2082）などが無く、そこだけ別のフォントで出る。`CdCl<sub>2</sub>` のように `<sub>` で書く

### 収まりの確認

- headless Chrome で全スライドを 1 枚ずつ表示して測る（puppeteer は decktape に同梱のものを使う）。
  本文の下端、横のはみ出し、SVG のラベルの大きさと重なり、画像の読み込み、描画されていない数式を見る
- reveal.js は既定で 4% の余白を取るので、表示倍率は 0.96 になる。測った値は `Reveal.getScale()` で割ってスライドの座標に直す
- 撮るときは遷移を切る（`Reveal.configure({ transition: 'none' })`）。範囲を指定したスクリーンショット（clip）は古いフレームを返すことがあるので、見た目は全画面で見る
- PDF は `pdffonts slides-jp/slides-jp.pdf` で、同梱フォント以外に落ちた字がないかを見る

## 免責事項

- 本スライドの内容に従ったいかなる結果において著者は一切の責任を負いません

## ライセンスと出典

第三者の著作物（reveal.js、フォント）とテンプレート由来の部分の条件は、リポジトリ直下の [NOTICE](../NOTICE) を参照。
文献の一覧は [物理メモ](../docs/physics_notes.md) を正本とする。
