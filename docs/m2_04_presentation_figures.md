# M2-04: Python 発表用グラフ F3〜F6

- 作成日: 2026-12-05（JST）
- 根拠: [LT 構成案 §5](talk_outline.md#5-必須図表の制作計画)、[M2-03 正式実験](m2_03_formal_experiments.md)
- 図のデータ: [formal-v1](../data/results/formal-v1/aggregate.json)（F3 の手製模式例のみ別）
- 生成: [scripts/make_figures.py](../scripts/make_figures.py)

PNG（1920 × 1080、16:9）と SVG（文字をパスに変換）を `slides-jp/assets/images/` に置く。
図は実測値や実際の検出器の波形ではなく、理想化した Python 合成モデルの結果。
選別に真値や模式波形を使っていない。
日本語の軸名、時間・件数（率）・モデル条件、線種/マーカーの違い、各分母を明示した。

| 図 | 目的 | 図ファイル（PNG / SVG） |
| --- | --- | --- |
| F3 | 両槽の即発候補、孤立ヒットの除外、段階間窓を分離 | [PNG](../slides-jp/assets/images/F3_waveform_and_windows.png) / [SVG](../slides-jp/assets/images/F3_waveform_and_windows.svg) |
| F4 | E01 の指数分布、E03 の窓打ち切り、E04 の競合込み真偽別受理分布 | [PNG](../slides-jp/assets/images/F4_delay_distributions.png) / [SVG](../slides-jp/assets/images/F4_delay_distributions.svg) |
| F5 | E02 の X と K および理論参照、E03 の二項予測範囲と理論受理率 | [PNG](../slides-jp/assets/images/F5_reference_checks.png) / [SVG](../slides-jp/assets/images/F5_reference_checks.svg) |
| F6 | E04 の真受理率・純度・誤ペア数、各 seed と試行間 SD | [PNG](../slides-jp/assets/images/F6_mixed_tradeoff.png) / [SVG](../slides-jp/assets/images/F6_mixed_tradeoff.svg) |

## 図の読み方

- F3: 8 µs の手製1区間。両槽に t=1 µs prompt、t=5 µs delayed、左槽のみ t=2.5 µs の孤立ヒット。両槽同じ振幅スケール。表示モデルは rise=0.1 µs / decay=0.2 µs。観測候補2件、W=2 µs では受理0、W=4 µs では受理1（Δt=4 µs）。
- F4: 7個のビン（左閉右開、32 µs 以上のオーバーフローを含む）を等間隔に並べ、相対度数を示す。ビン幅は異なるため確率密度ではない。各分布固有の総標本数を分母にした。E01 は n=300,000、E03 W=8 µs の真受理は n=259,464、E04 同窓の真/誤受理は n=25,549 / 9,908。理論の窓打ち切りは E03 だけに重ねた。E04 の真・誤は異なる母数で正規化した形状比較であり、真偽比率ではない。
- F5: E02 は3試行合計の X の期待値±4 SD（工学的判定帯）と実測の X / K を区別。E03 は3試行合計300,000件の率で、中央99.875%の厳密二項予測範囲を重ねる。予測帯は小さいため遠目では理論線と点がほぼ重なる。
- F6: seed 別の窓掃引を記号で表示（読み取りやすさのため横位置をわずかにずらす）。濃い線・点・エラーバーは独立した3 seed の指標の平均±標本 SD。合計分子/合計分母の率とは区別し、信頼区間と解釈しない。誤ペア数は1 seed 当たり100 s の件数。W=16→32 µs の真受理率低下を隠さず、最適窓の断定はしない。

## 再生成

```bash
.venv/bin/python scripts/make_figures.py
# Optional: specify an installed Japanese font
.venv/bin/python scripts/make_figures.py --font-family "Hiragino Sans"
```

既定では `data/results/formal-v1/aggregate.json` と対応する seed 別 summary.json / histograms.csv のみを読み込み、フォーマット・条件・判定済みバッチを確認してから作図する。
生データの再生成は不要。
`--results-dir`、`--batch-id`、`--output-dir` で入力・出力を明示できる。
日本語フォントは Hiragino Sans、Noto Sans CJK JP、IPAexGothic、Yu Gothic の順で利用可能なものを選び、不在時はエラーにする。
今回の作図は Matplotlib 3.11.2、Hiragino Sans。

## 実際の検証

- 4図全ての PNG を目視確認し、日本語グリフ、軸・単位、凡例、模式/合成モデルの明記、F3 の両槽同スケール、F6 の seed 別記号を確認した。
- 別の空出力ディレクトリへ同じ集計から再生成し、PNG/SVG の計8ファイルが既存の出力とバイト単位で一致した。PNG の 1920 × 1080 とファイル整合性、SVG の XML 構造と文字パス化を確認した。生成ログに欠落グリフ警告なし。
- PR 作成時に Matplotlib が SVG の複数行 path データへ付ける行末空白を正規化した。PNG は元の出力とバイト一致、SVG は行末空白以外の変更がないことを確認し、正規化後の全8ファイルの再生成一致も確認した。
- 実際の VRChat 内スクリーンでの視認性は未確認。

## 未実施範囲

LT 本体への配置・旧スライドの整理、会場距離からの視認性確認は M2-05 / M5-05 で行う。
Geant4 の比較図は M5。

## PR #22 レビュー対応（2026-12-05）

- F4 の注記にビン別の割合が真偽比ではないことを明示した。M2-05 でも各分布が異なる分母を持つことを説明する。
- F5 左パネルの「偶発対数」「3 試行の対数 (件)」を「偶発ペア数」「3 試行のペア数 (件)」に変更し、対数スケールとの誤読を避けた。
- F6 の全パネル共通の「平均 ± SD」凡例を中立色・各パネル色の明記に変更した。
- F4〜F6 の PNG を目視確認し、文字欠落・重なりがないこと、全8ファイルの再生成バイト一致を確認した。F3 と正式集計データは変更していない。
