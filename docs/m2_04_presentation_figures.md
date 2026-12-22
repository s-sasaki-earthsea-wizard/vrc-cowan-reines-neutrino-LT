# M2-04: Python 発表用グラフ F3〜F6

- 作成日: 2026-12-05（JST）
- 根拠: [LT 構成案 §5](talk_outline.md#5-図表の制作計画)、[M2-03 正式実験](m2_03_formal_experiments.md)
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

- F3: 8 µs の手製1区間。両槽に t=1 µs prompt、t=4 µs delayed、左槽のみ t=2.5 µs の孤立ヒット。両槽同じ振幅スケール。表示モデルは rise=0.1 µs / decay=0.2 µs。観測候補2件、W=2 µs では受理0、W=4 µs では受理1（Δt=3 µs）。2026-12-20 に、Δt が窓の端（4 µs）と重ならないよう delayed を t=5 µs から移した。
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

## スライド内の図（2026-12-20）

F3〜F7b は題を持つ 16:9 の図で、スライド全面に出す。
これとは別に、スライドの本文と並べる図を 7 点加えた。題は持たず、表示サイズで描くので、図の 18 pt がスライド上の 24 px にあたる。
ファイル名は番号ではなく、内容で付けた。

| 図 | データ | 内容 |
| --- | --- | --- |
| [record_and_pairs](../slides-jp/assets/images/record_and_pairs.svg) | formal-v1 の E04、シード 42 | 340,000 µs からの 2 ms。偶発のペア A（Δt = 6.5 µs）と真のペア B（Δt = 5.9 µs）の拡大 |
| [background_pairs](../slides-jp/assets/images/background_pairs.svg) | formal-v1 の E02 | 左: シード 42 の波形 8 件。右: 3 シード合計の適格対の数 |
| [signal_pairs](../slides-jp/assets/images/signal_pairs.svg) | formal-v1 の E03 | 左: シード 42 の波形 8 件。右: 3 シード合計の真の受理率 |
| [tradeoff](../slides-jp/assets/images/tradeoff.svg) | formal-v1 の E04 | 受理率と純度、F1 が最大の窓。3 シードの合計分子 ÷ 合計分母で、F6 のシード平均とは区別する |
| [stolen_pair](../slides-jp/assets/images/stolen_pair.svg) | formal-v1 の E04、シード 42 | 真の遅延が、W = 32 µs で背景の即発に横取りされる実例 |
| [positron_outcomes](../slides-jp/assets/images/positron_outcomes.svg) | e05-v1 | 陽電子 30,000 個の帰結の内訳 |
| [cadmium_dependence](../slides-jp/assets/images/cadmium_dependence.svg) | e10-v1 | 遅延の条件を満たした中性子の累積割合 |
| [correlated_purity](../slides-jp/assets/images/correlated_purity.svg) | e09-v1 と formal-v1 の E04 | 窓幅と純度。相関背景 25 Hz・100 Hz の上限 80%・50% の線 |
| [correlated_delta_t](../slides-jp/assets/images/correlated_delta_t.svg) | e09-v1 | 相関背景 100 Hz、W = 32 µs で受理した対の Δt の分布（本物・相関背景・偶発、それぞれの総数で正規化） |
| [on_off_subtraction](../slides-jp/assets/images/on_off_subtraction.svg) | e09-v1 | 偶発を見積もって引いた ON − OFF から本物の対を引いた残り、誤差棒 ±3σ、炉連動の対の真値 |
| [external_neutron_shield](../slides-jp/assets/images/external_neutron_shield.svg) | e11-v1 | 遅延型の候補を含むイベントの割合（対数目盛、Wilson 95% 区間、0 件は上限） |
| [muon_veto](../slides-jp/assets/images/muon_veto.svg) | e12-v1 | I・II が同時のミューオンの、エネルギーの条件 × 3 槽目の veto の 2×2 |
| [ibd_delay_cadmium](../slides-jp/assets/images/ibd_delay_cadmium.svg) | e07-v1 の段階 1 | Cd/H 0.005・0.010 で受理した対の Δt の分布（0.5 µs ごと、生成した事象に対する割合）と 0.75〜7 µs の平均 $m_1$ |
| [ibd_cadmium_ratios](../slides-jp/assets/images/ibd_cadmium_ratios.svg) | e07-v1 の段階 1 | Cd/H 0.010 / 0.005 の比（即発・遅延の候補、0.75〜7 µs の Cd 捕獲、2 つの範囲の対）、誤差棒 ±3σ |
| [ibd_cd113_factors](../slides-jp/assets/images/ibd_cd113_factors.svg) | e07-cd113-v1 と e07-v1 の段階 1 | 0.75〜7 µs の対の比を、Cd-113 の数密度を 2 倍にした効果と材料を 0.010 にした効果に分けたもの、誤差棒 ±3σ、帯は事前の予想 |

2026-12-21 に、E09・E11・E12 の 5 点（上の表の最後から 3〜7 行目）を加えた。スライドへの配置はまだしていない。
同日、E07 の 2 点（最後の 2 行）を加えた。E07 は発表とは別の確認なので、スライドには配置していない（入れるかは未定）。
2 型色覚の模擬（Machado ほか 2009 の行列）で、青緑と灰の色差が小さかったので（CIE76 の ΔE ≈ 7）、E09 の図では灰の代わりに濃い紺（`INK`）を使った（ΔE ≈ 29）。線種・記号・直接のラベルでも区別している。
E07 の比の図でも同じ理由で灰をやめ、即発・遅延を `INK`、Cd 捕獲を青緑、対を濃い橙にした（同じ模擬で ΔE ≥ 29）。Δt の図の 2 色の橙は ΔE ≥ 36 で、線種（実線・破線）と直接のラベルでも区別している。
同日、E07 の追加の計算の 1 点（最後の行）を加えた。Cd-113 の行を青緑、材料の行を濃い橙、両方を変えた行を `INK` にした（1 型・2 型・3 型色覚の模擬で ΔE ≥ 29）。どの行も文字のラベルで区別でき、スライドには配置していない。

### 窓の選び方と F1

`tradeoff` には、F1（受理率と純度の調和平均）が最大になる窓の印を付けた。窓は集計から作図時に求める。

| 窓幅 (µs) | 1 | 2 | 4 | 8 | 16 | 32 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| F1（3 シード合計） | 0.35 | 0.53 | 0.70 | **0.78** | 0.73 | 0.59 |

3 シードのどれでも、最大は 8 µs だった。受理率を重く見る F2 では、3 シードとも 16 µs が最大になる。
F1 は結果を見るために後から加えた指標で、M2-03 の事前判定には含まれない。どの窓がよいかは指標の重みと背景率で変わり、史実の窓の推定でもない。

### 波形の例の選び方

正式試行の生データは Git に入れていないので、[scripts/extract_waveform_examples.py](../scripts/extract_waveform_examples.py) が、図に使う候補だけを [examples.json](../data/results/formal-v1-waveforms/examples.json) に書き出す。
例はすべてシード 42 から、時刻順で条件に合う最初のものを選ぶ。目で見て選んではいない。

- **混ぜた記録**: 2 ms ごとに区切り、W = 8 µs で受理したペアが真・偽 1 組ずつになる最初の区間。
- **背景だけ**: 32 µs 以内に遅延候補がいる即発を、先頭から 8 件。全 200,484 件のうち、相手がいたのは 1,329 件。
- **信号だけ**: 先頭から 8 件。
- **横取り**: W = 16 µs で受理した真のペアの遅延が、W = 32 µs で背景の即発と組になった例のうち、時刻が窓の端から離れ、近くにほかの候補がない最初のもの。

パルスの形は F3 と同じ表示用のモデル（立ち上がり 0.1 µs、減衰 0.2 µs）で、選別器の入力ではない。
作図のときに、抽出した候補を実際の選別器に通し、保存済みのペアと一致することを確認する。一致しなければ作図を止める。

シード 42 では、W = 16 µs で受理した真のペアのうち 279 組が W = 32 µs で失われた。このうち 277 組は、遅延の相手が背景の即発に替わっていた。新しく受理できた真のペアは 181 組だった。

### 再生成と検証

```bash
# Needs the raw formal-v1 bundles (run_formal_experiments.py); the tracked JSON is enough to draw.
.venv/bin/python scripts/extract_waveform_examples.py
.venv/bin/python scripts/make_figures.py
.venv/bin/python scripts/make_figures.py --batch-id e05-v1
.venv/bin/python scripts/make_figures.py --batch-id e10-v1
```

- 全 4 バッチの図（PNG / SVG の計 26 ファイル）を別のディレクトリへ描き直し、コミットする図とバイト単位で一致した。F4〜F7b は変更前とも一致し、F3 だけが変わった。
- 選び方の規則は [test_slide_examples.py](../simulation/pylogic/tests/test_slide_examples.py) で確かめた。
- 全 44 枚のスライドを headless Chrome で表示し、本文の下端が 636 px 以下に収まることと、図の文字の重なりや欠けがないことを確認した。VRChat 内での見え方は未確認。
