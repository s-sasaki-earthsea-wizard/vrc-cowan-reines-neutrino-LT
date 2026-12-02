# M1-04: 観測候補の形成と遅延同時計測

- 実装日: 2026-12-03（JST）
- 状態: 実装・結合検証済み、[PR #16](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/pull/16) のレビュー対象
- 根拠: [M0-02 §4](python_coincidence_model.md#4-観測候補の形成とペアリング)、[M0-03 §2–3](data_format.md#2-共通規約)、[M1-02](m1_02_common_models.md)
- 実装: `simulation/pylogic/src/cowan_reines/coincidence.py`
- 検証: [M1-05](m1_05_selection_tests.md)

## API と観測区間

| 関数 | 入力 | 出力 |
| --- | --- | --- |
| `build_candidates(hits, *, duration_us, triad_ids, energy_cuts=EnergyCuts())` | 一つの観測区間の `Iterable[Hit]`、区間長（µs）、登録 triad、エネルギー条件 | `tuple[Candidate, ...]`。棄却候補を含み、`(time_us, candidate_id)` 順 |
| `pair_candidates(candidates, *, window_us)` | 一つの観測区間の `Iterable[Candidate]`、非負の有限な窓幅（µs） | `tuple[Pair, ...]`。全 prompt の `(time_us, candidate_id)` 順 |

選別器は観測と選別条件だけを受け取る。生成台帳、ヒット由来、シード、乱数生成器には依存しない。既存の不変な `Hit`、`Candidate`、`Pair`、`EnergyCuts` を使用し、新しい依存ライブラリや CSV / JSON スキーマ変更は加えない。

M1-02 で保留していた観測区間 ID の扱いは、**`Candidate` / `Pair` に追加せず、呼び出し側で区間を分離する** 方式とした。run 内の hit ID は一意だが、選別器は ID から区間や生成イベントを推定しない。複数区間の候補を一回の呼び出しに混ぜてはならない。各結果を実際の `observation_id` と関連付けるのは呼び出し側の責務とし、M2 の CSV 保存では既存の必須列を維持する。

区間ごとの結合例（小規模な独立観測、正式な E03 試行ではない）:

```python
from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.config import GenerationConfig
from cowan_reines.decay_model import generate_independent

observed, truth = generate_independent(
    GenerationConfig(),
    signal_count=16,
    duration_us=64,
    seed=42,
    experiment_id=3,
)
results = {}
for observation in observed.observations:
    candidates = build_candidates(
        observation.hits,
        duration_us=observation.duration_us,
        triad_ids=observed.triad_ids,
    )
    results[observation.observation_id] = {
        "candidates": candidates,
        "pairs_by_window": {
            window: pair_candidates(candidates, window_us=window)
            for window in (1, 2, 4, 8, 16, 32)
        },
    }
# Truth is reserved for the separate M2 evaluation.
```

連続観測も同じループで扱える（観測区間は一つ）。truth_only の E01 は観測区間がないため選別を適用しない。窓幅によってヒットの再生成・候補の再形成を行わない。

## 候補形成

1. `Observation` の既存の検証を再利用し、Hit レコード、ID の重複、観測端 `0 <= time_us < duration_us` を確認する。検証用の内部 Observation の ID は実際の区間 ID ではなく、選別結果には使用しない。登録 triad は観測が空でも検証し、片側の孤立ヒットも未登録 detector なら拒否する。
2. ヒットを `(time_us, hit_id)` 順に整列し、完全に等しい記録時刻ごとに triad と L/R に分ける。各側は数値 ID 順になっているため、順に対応させれば M0-02 の規則と一致する。エネルギーによる組み直しはしない。相手のないヒットは候補にしない。
3. `candidate_id = (left_hit_id, right_hit_id)` とし、共有時刻・観測エネルギーから候補を作る。既定の prompt は各槽 0.15〜0.50 MeV、delayed は各槽が正値かつ合計 3〜11 MeV（範囲の端を含む）。それ以外は rejected として保持する。EnergyCuts を変更した場合は別の候補化結果として扱う。暗黙のエネルギー・時刻の許容差は導入しない。

Hit、Candidate の型・数値検証は M1-02 の共通型に従う。有限な各槽エネルギーでも和が非有限なら Candidate の生成時に拒否する。run 全体の ID 一意性と区間分離は `ObservationDataset` と呼び出し側で保証する。

## ペアリング

入力された Candidate の分類を使用する（EnergyCuts を再適用する処理ではない）。候補のレコード型と全構成 hit ID の非再利用を検証するため、同じ候補や片方だけを共有する候補の重複も拒否する。棄却候補・窓幅 0 の場合も入力検証を省略しない。棄却候補は選別の対象にしない。

Prompt を全体で `(time_us, candidate_id)` 順、delayed を triad ごとに同じ順序で整列する。各 triad に未使用 delayed の FIFO キューを持つ。時系列順に prompt を処理する際:

- キュー先頭の delayed が prompt と同時刻または過去なら除去する。以後の prompt でも正の時間差にならないためである。
- 最も早い残りの delayed の記録時刻から prompt の記録時刻を引き、`0 < delta_t_us <= window_us` なら一対として受理し、その delayed をキューから除去する。
- 最も早い delayed でも窓を超えるなら、それ以降の delayed も当該 prompt には不適格なので、キューを残して次の prompt に進む。

この方法は M0-02 の貪欲規則と等価で、同時刻の並びも候補 ID（左、右の順）で固定する。時刻の判定を丸めた `t_p + W` で代用しない。キューと使用状況は関数呼び出しの内部に限定し、入力の候補や以前の選別結果は変更しない。

ヒット数を H、候補数を C とすると、候補形成は整列を含め O(H log H)、ペアリングは整列 O(C log C) とその後の走査 O(C)。各 delayed は高々一度キューから除去し、全候補対の列挙は不要である。作業メモリはそれぞれ O(H)、O(C)。

受理は物理的に真の対であることを意味しない。競合によって別の由来の候補と結び付く場合がある。真偽判定と効率・純度の集計は M2-01、CSV / JSON の入出力は M2-02、分布や理論値との比較は M2-03 の範囲とする。
