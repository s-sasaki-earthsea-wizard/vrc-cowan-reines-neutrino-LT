# 共通データ形式 v1 の手製サンプル

これは [M0-03 のデータ契約](../../data_format.md) の例であり、実際の Geant4 / Python の実行結果ではない。観測と真値の関係を追跡できるよう、仮想の付与記録から共通ヒット・候補・ペア・集計までを手製で構成した。実際の保存構造では `summary.json` が `data/results/<run_id>/` に置かれるが、説明用のこのバンドルでは `metadata.json` とともに一か所に置いている。

| ファイル | 用途 |
| --- | --- |
| [metadata.json](metadata.json) | 版、実行条件、件数、観測区間・選別設定 |
| [source/geant4_events.csv](source/geant4_events.csv) | 架空の輸送イベント台帳 |
| [source/geant4_deposits.csv](source/geant4_deposits.csv) | 架空のイベント内相対時刻・付与エネルギー |
| [source/background_candidates.csv](source/background_candidates.csv) | 手製の合成背景候補（例の変換元、共通観測形式ではない）。`event_id` で [events.csv](events.csv) の `background_stage` を参照し、真値の prompt / delayed を対応づける |
| [observations.csv](observations.csv)、[hits.csv](hits.csv) | 選別器への唯一の観測データ入力 |
| [events.csv](events.csv)、[hit_truth.csv](hit_truth.csv) | 生成母数と由来の対応（評価専用） |
| [candidates.csv](candidates.csv)、[pairs.csv](selections/w4/pairs.csv) | 真値を使わない観測分類と受理ペア |
| [summary.json](summary.json) | 手計算した評価集計 |

## 変換例

観測区間は `[0, 20)` µs、time bin は 0.5 µs、遅延時間窓は 4 µs。真値の発生時刻は `events.csv` にあり、観測ヒットの時刻は共通クロックでビンの左端にそろえる。

| 生成イベント | 変換、観測・評価への反映 |
| --- | --- |
| signal `100`（輸送 `0`） | 発生 2 µs。L の二つの付与 `0`・`1` は 2.125、2.25 µs に配置されるので同一ビンで 0.25 MeV に集約（hit `10`）。R も時刻 2 µs にそろう。Delayed は時刻 6 µs。ID 組 `(10, 2)` と `(8, 4)` のペアは窓の上端ちょうどで受理される |
| signal `200`（輸送 `1`） | 発生 18 µs。Prompt は観測される。Delayed の付与 `7`・`8` は 20、20.125 µs であり観測区間外のため除外。生成イベントと元の付与は保存する |
| signal `300`（輸送 `2`） | 発生 10 µs。捕獲・付与なし。対応ヒットはないが分母 1 件分を保持する |
| background `10`、`11` | 9.125、11.25 µs に発生した手製の候補。共通クロックで 9、11 µs にそろえた二槽ヒットを合流させる。ID 組 `(1, 9)` と `(7, 0)` のペアも受理されるが、後から真値で背景同士と判定される |

数字が同じでも、ヒット ID と生成イベント ID は別の名前空間（例えば hit `10` は event `100` に由来し、event `10` ではない）。この例では 10 件のヒットの ID を手製で割り当て、行順・真値イベント番号・時刻を ID の意味としない。

## 手計算した期待値

| 計数・指標 | 値 |
| --- | ---: |
| 生成された信号イベント | 3 |
| 観測ヒット | 10 |
| Prompt / delayed 候補 | 3 / 2 |
| 全適格対 / 受理ペア | 2 / 2 |
| 真のペア / 誤ペア（背景同士） | 1 / 1 |
| 未検出信号イベント | 2 |
| 真のペア受理率 | 1/3 |
| 純度 | 1/2 |
| 誤ペア率（20 µs の連続観測） | 約 50,000 Hz |

この例では `observable_true_delay` の標本数は 1 であり、`generated_signal_events` の 3 とは異なる。また、誤ペア率は設計書 §7 に従って `1 / total_observation_time_s`（`1 / 0.00002`）で計算するため、`summary.json` の記録値は `49999.99999999999` Hz となる。数学的に等価な `1e6 / 20.0` の計算結果 `50000.0` Hz との差は binary64 の丸めによる 1 ULP であり、計数や観測時間の差ではない。独立検算での実数比較は設計書 §8 の許容差の方針に従う。

この値は契約の確認用であり、統計的な判定・物理的な発生率の推定には用いない。実行シードやソフトウェア版は適用外とし、メタデータの `run_kind` を `fixture` とした。
