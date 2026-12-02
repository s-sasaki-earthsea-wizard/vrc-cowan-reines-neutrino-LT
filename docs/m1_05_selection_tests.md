# M1-05: 選別の決定的テスト（先行ドラフト）

- 策定日: 2026-12-02（JST）
- 対応: [Issue #15](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/issues/15)
- 根拠: [M0-02 §4.2–4.4](python_coincidence_model.md#42-即発候補とエネルギー条件)、[M0-03 §2–3](data_format.md#2-共通規約)
- 状態: テスト先行。M1-02〜04 の実装は未着手なので、テストの合格・タスク完了とはしない。

## 方針

手製の観測ヒットに対し、人手で定めた候補 ID・分類・受理ペア ID・時間差を比較する。乱数、シード、シミュレーション真値、史実の計数結果は使用しない。
境界の直外・直内には binary64 の隣接値（`math.nextafter`）を使い、暗黙の許容誤差を導入しない。

テスト本体は `simulation/pylogic/tests/test_coincidence.py`。以下は実装前の期待値を固定するテスト計画であり、数値実験結果ではない。

| 対象 | テストで固定する期待値 |
| --- | --- |
| 空・欠測・非同時・片槽 | L/R が同じ triad・同時刻で揃わなければ候補化しない |
| エネルギー | prompt は両槽 0.15〜0.50 MeV、delayed は両槽が正かつ和 3〜11 MeV。端は受理、直外は棄却。棄却候補はペアにしない |
| 遅延時間 | `0 < Δt <= W`。0・逆順・上端直外・窓幅 0 は不受理。上端と上下の直内は受理 |
| 同時刻のヒット | 数値 ID の昇順で L/R を対応させ、エネルギーに合わせた再組み合わせをしない。余ったヒットは使用しない |
| 競合・複数イベント | 最初の prompt、最も早い未使用 delayed を優先。同時刻なら ID 順。両候補を再利用しない。入力行順に不変 |
| 検出槽・区間 | triad をまたがない。別々の観測区間を選別する場合は独立に呼び出す |
| 真値の分離 | 背景由来と想定した手製ヒットでも観測情報だけで偶発対を受理できる。正誤の分類は行わない |
| 再選別 | 同じ候補から窓幅を変えて再実行し、元と同じ窓幅に戻せば同じ結果 |
| 不正入力 | 重複 ID、範囲・型違いの ID、不正な検出器、非有限・負の物理量、区間外時刻、不正な窓幅は拒否。観測終端は不受理、直前と最大 ID は有効 |

## API の叩き台（M1-02 / M1-04 でレビュー）

実装に依存し過ぎないよう、データ契約に沿う小さなインターフェースを提案する。現時点では公開 API の確定ではない。型名・関数名などの変更時はテストのアダプタを調整し、同一入力と期待値は維持する。

- `cowan_reines.models.Hit(hit_id, time_us, detector_id, energy_mev)`: データクラスの観測ヒット。真値を含めない。
- `cowan_reines.coincidence.build_candidates(hits, *, duration_us, triad_ids)`: 一つの観測区間の検証と候補化。棄却候補も返す。候補は `candidate_id`、`triad_id`、`time_us`、`energy_left_mev`、`energy_right_mev`、`energy_sum_mev`、`classification` を提供。
- `cowan_reines.coincidence.pair_candidates(candidates, *, window_us)`: `prompt_candidate_id`、`delayed_candidate_id`、`delta_t_us` を持つ受理ペアを prompt の処理順で返す。再実行で候補の状態を変更しない。

## 実際の検証と残作業

M1-01 の環境（Python 3.12.16、pytest 9.2.0、ロック済み依存）で `make test` を実行。

- 73 件収集（M1-01 smoke test 2 件、M1-05 先行テスト 71 件）。
- smoke test 2 件合格。先行テスト 71 件は未実装の `cowan_reines.models` の import で setup error。pytest は終了コード 1、make は終了コード 2。
- 期待値と実際の選別結果を比較する段階には到達していない。実装の欠落が明示されるため skip / xfail は使用していない。このブランチを main にマージしない。

完了前に M1-02〜04 の実装と API を整合させ、全ケースを実行・合格させる。この先行テストでは区間ごとの独立呼び出しは扱うが、CSV 入力アダプタによる区間分割や実行全体の ID 一意性は未検証。M1-03 の生成器と選別器の接続、実際に生成された背景のみ・真値除去後の入力も追加で検証する。評価器・E01〜E04 の統計的な判定は M2 の範囲とし、本タスクで合格扱いにしない。
