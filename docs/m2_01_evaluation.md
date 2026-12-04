# M2-01: 真偽分類と評価集計

- 策定日: 2026-12-04（JST）
- 対応: [Issue #19](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/issues/19)
- 根拠: [M0-02 §5–6](python_coincidence_model.md#5-評価指標と分母)、[M0-03 §4.2・§7–8](data_format.md)、[M1-04](m1_04_coincidence.md)
- 状態: 実装・結合検証済み（PR #21 の実装レビュー対象）。

## 1. 境界とタスク分担

生成器は観測と真値を分け、選別器は観測だけを受け取る。評価器は選別が完了してから観測・候補・受理ペアを評価用真値に関連付け、計数と指標を返す。真値を用いて候補形成・再選別・ペアの入替えを行わない。既存の Hit / Candidate / Pair と v1 の必須列・実験条件は変更しない。

| タスク | 責務 |
| --- | --- |
| M2-01 | 意味の検証、真偽分類、計数、指標、全適格対 X・競合 C・真偽適格対、5 種の遅延分布 |
| M2-02 | run / selection ID、区間対応とバンドルの完全性、CSV/JSON の入出力、CLI |
| M2-03 | E01〜E04 の固定条件で実行、解析式・Gamma/二項分位点・CDF による判定、3 シードの結果と不確かさ |
| M2-04 | 発表用の集計データの可視化 |

M2-01 は正式試行を実行しない。実験別の参照・統計判定は実装後にも独立にレビューする。

## 2. API

`cowan_reines.evaluation` に評価専用の不変レコードと関数を実装した。

| API | 意味 |
| --- | --- |
| `IntervalSelection(observation_id, candidates, pairs)` | 一つの観測区間の候補（rejected を含む）と一窓の受理ペア。タプルとして保持 |
| `evaluate_selection(observed, selections, *, window_us, tau_us, truth=None)` | ObservationDataset と全区間の結果を受け取り、SelectionEvaluation を返す |
| `generated_delay_histogram(observed, truth, *, tau_us)` | 生成台帳の D の窓非依存ヒストグラム。truth_only にも適用。評価不能なら None |

同じ観測・候補を何度でも別の窓の結果と評価できる。区間は位置ではなく observation_id で照合し、空区間の結果も必須とする。truth_only は観測選別の実行対象外なので evaluate_selection では拒否し、生成統計関数のみ利用する。E01 の個別 D の平均・和・CDF は M2-03 が台帳を直接使用する。

### 2.1 戻り値

- `SelectionEvaluation.counts`: prompt_candidates, delayed_candidates, rejected_candidates, eligible_pairs, conflicts, accepted_pairs（常に整数）。generated_signal_events, eligible_true_pairs, eligible_false_pairs, true_pairs, false_pairs, missed_signal_events（整数または None）。
- `counts.false_by_category`: mixed_or_stage_mismatch, background_background, signal_background, different_signal_events（各整数または None）。
- `SelectionEvaluation.metrics`: true_acceptance, purity, false_pair_rate_hz。各 Metric は numerator, denominator, value, unit を持つ。
- `SelectionEvaluation.histograms`: observable_true_delay, accepted_all, accepted_true, accepted_false（各 DelayHistogram または None）。生成遅延は別関数。DelayHistogram は bin_edges_us, counts（タプル）, total_count を持つ。
- `SelectionEvaluation.truth_evaluation_status`: complete / unavailable / incomplete / not_applicable。適用外の理由を別フィールド（truth_unavailable_reason）で報告する。固定の値は次表に従う（complete の場合は None）。
- `SelectionEvaluation.has_unused_eligible_pair`: 全適格対のうち両端が未使用のものが存在するか。M2-03 の極大マッチング検証で利用。観測のみから計算する。

出力データの集計フィールドは M0-03 の必須項目に対応する。実験別の追加計数・極大性は M2-02/03 で v1 の validation 等への格納方法を確定する。集計には Python int、binary64、None を使用し、v1 の計数上限（2⁵³−1）を超える計数や非有限の指標は拒否する。JSON への変換は M2-02 で行う。

| truth_evaluation_status | truth_unavailable_reason |
| --- | --- |
| complete | None |
| unavailable | truth_not_provided |
| incomplete | incomplete_truth |
| not_applicable | calibration_run または duplicate_true_acceptance |

## 3. 不正入力と評価適用外

### 3.1 観測・選別の整合性

- 全区間への一意な参照、候補の両側 ID・triad・時刻・エネルギーの元ヒットとの一致、候補間でのヒット再利用禁止を確認する。候補の分類は既存選別結果を使用し、評価器でエネルギーカットを再適用しない。
- 受理ペアは当該区間で存在する prompt/delayed 候補を参照し、同一 triad、記録値の減算で計算した Δt の一致と 0 < Δt ≤ W、各候補の非再利用を確認する。
- これらの違反は真値の有無にかかわらず例外とする。選別器の完全な候補化・貪欲順の保証は M1-04/05 の責務。評価器は構造的に正しい結果を渡す前提で再選別しない。未使用候補同士に適格対が残る場合は隠さず has_unused_eligible_pair を真にして報告する。
- 入力の行・区間の順序で集計値を変えず、入力を変更しない。

### 3.2 真値

truth が渡された場合は既存 validate_truth を使用し、参照・重複・完全指定時の全ヒット由来の存在を検証する。incomplete の場合も既知行の参照矛盾を無視しない。完全性を偽って由来行を省略した入力は ValueError。未出力（None）・incomplete・calibration を含む実行・一信号に複数真受理が生じる場合は有効な観測を保持したまま真偽集計を不適用とする。最後のケースは M4 の重複方針を決めるまで真偽集計を強行しない。構造検証と、提供された真値の validate_truth による検証を適用外判定より優先する。理由が重なるときは未出力、incomplete、calibration、複数真受理の順で判定する。複数の純粋な適格対が存在しても真受理が一つ以下ならそれだけで適用外にはしない。

真値の適用外は全真偽計数（Ns、Xtrue/Xfalse、Nok/Nerr/Nmiss、誤ペア4区分）と真偽依存分布を None とし、観測計数、X、C、accepted_all、極大性は保持する。Metric の numerator は None、観測から判明している purity の denominator は Npair、連続時間率の denominator は観測秒数を保持する。真の受理率の分母は None。独立区間での時間率は denominator/value とも None。真偽判定可能でも 0 分母の value は None（分子の計数は保存）。

## 4. 計数の定義

- 各候補の全構成ヒットの全寄与を (event_id, stage) の集合とする。両ヒットに由来があり、集合が一要素で、選別分類と生成段階が一致し、origin が signal または background の場合だけ純粋。
- 同一 signal の純粋 prompt と delayed を真のペアとする。それ以外は M0-02 §5.1 の優先順で (1) 混在/段階不一致 (2) 背景同士 (3) 信号と背景 (4) 異なる信号に排他的分類する。
- Ns は生成台帳の origin=signal の行数。欠測・区間外 delayed・無受理のイベントも残す。Nok は真の受理数、Npair は全受理数、Nerr=Npair−Nok、Nmiss=Ns−Nok。件数保存則を検算する。
- 真の受理率は Nok/Ns、純度は Nok/Npair、誤ペア率は Nerr/(duration_us / 1_000_000)。連続時間率の分母は秒、value は保存した numerator / denominator で計算する。独立観測では時間率を算出しない。
- X は区間・triad 内で 0 < Δt ≤ W の全 prompt × delayed 対の数。C は各端点の次数 k に対する k(k−1)/2 の総和。ペアリングとは独立に数える。Xtrue は適格対の中の純粋な同一信号、Xfalse=X−Xtrue。Nok≤Xtrue、Nerr≤Xfalse。X は窓幅 0 で 0。
- 実装は区間・triad ごとに整列した時刻の単調走査または二分探索で次数を集計する方針。丸めた t_p+W の比較で置き換えない。真の適格対と窓非依存の真の観測遅延は同一イベントでグループ化して求める。M1 の初期モデルでは各段階一候補以下。多重候補の場合も全適格対を保持する必要はない。小規模な全探索参照で検証する。

## 5. 遅延分布

ビン境界は τ×(0, 0.25, 0.5, 1, 2, 4, 8) と最後の上端 None（オーバーフロー）。有限・狭義増加を確認し、τ の不正値・尺度のアンダーフロー/オーバーフローによる不正境界を拒否する。左閉右開で記録値を分類する。最後のビンを含めて sum(counts)=total_count。空の有効分布は 0 件のビン列であり未定義の分布 None と区別する。相対度数は M2-04 で total_count から求め、0 件なら未定義。

| 分布 | 標本 |
| --- | --- |
| generated_delay | 台帳の全 signal の D（観測端・欠測に依存しない）。完全な適用可能な台帳で全 signal の D が存在する場合のみ |
| observable_true_delay | 同区間・同 triad の純粋な同一信号の prompt/delayed が形成され記録時刻差が正になる全対。窓幅・一対一選別に依存しない |
| accepted_all | 全受理ペアの Δt |
| accepted_true | 真の受理ペアの Δt |
| accepted_false | 誤受理ペアの Δt |

生成遅延ヒストグラムの適用条件を以下の表で固定する。ビン設定は適用外でも検証し、truth が渡された場合は validate_truth を実行して参照矛盾を拒否した後に適用可否を判定する。

| 生成台帳の状態 | 戻り値 |
| --- | --- |
| truth=None、incomplete、calibration を含む、または signal の D が一つでも None | None |
| 完全・適用可能で signal が0件（背景のみまたは空） | 0件の7ビン、total_count=0 |
| 完全・適用可能で全 signal の D が存在 | D のヒストグラム |
| 不正な真値参照、ビン設定 | 例外 |

observable_true_delay と生成遅延の分母は一般に異なる。generated_delay は候補選別が不適用な truth_only でも生成台帳が有効なら利用できる。選別結果が重複真受理で適用外の場合、選別評価由来の observable_true_delay/accepted_true/accepted_false は None とし、独立の生成統計は妨げない。窓上端に一致する Δt は受理されてもヒストグラムではその境界の右側のビンに入る。

## 6. 実装前に固定する手計算ケース

### A. 全誤ペア区分・未検出（連続 20 µs、τ=4、W=2）

手製の候補を 1/2、4/5、7/8、10/11、13/14 µs に一組ずつ、16 µs に対のない prompt、18 µs に rejected を置く。最初の組を真、続く組を背景同士、信号と背景、異なる信号、混在で構成する。信号台帳は 7 行（生成遅延 1,2,2,4,1,4,8 µs）。2 行は正受理も真の観測両段階も持たず、そのうち 1 行はヒットなし。

| 量 | 期待値 |
| --- | --- |
| prompt / delayed / rejected | 6 / 5 / 1 |
| X / C / Xtrue / Xfalse | 5 / 0 / 1 / 4 |
| Ns / Npair / Nok / Nerr / Nmiss | 7 / 5 / 1 / 4 / 6 |
| 誤ペア4区分 | 各1 |
| 受理率、純度、時間率 | 1/7, 1/5, 4/(20/1_000_000) Hz |
| generated_delay bins 0,1,2,4,8,16,32,overflow | (0,2,2,2,1,0,0) |
| observable_true_delay / accepted_true | (0,1,0,0,0,0,0) |
| accepted_all / accepted_false | (0,5,0,0,0,0,0) / (0,4,0,0,0,0,0) |

### B. 競合（連続 8 µs、τ=4、W=3）

Prompt p1=1 (signal A)、p2=2 (B)、delayed d1=3 (B)、d2=4 (A)。4 適格対、各頂点次数2なので C=4。選別は p1→d1 と p2→d2。真の適格対は2だが真受理は0。Nerr=2（異なる信号）、Nmiss=2、純度・受理率は0。observable_true_delay は 1 と3 µs の2標本、accepted_false は 2 µs の2標本。W=1 なら p2→d1 のみ真受理、X=1/C=0 で observable_true_delay は不変。

### C. 区間分離・ゼロ・不適用

- 別区間に prompt と delayed だけを置く。同一 triad・時刻差が窓内でも X=0、C=0、受理0。2信号とも未検出、独立時系列の時間率の分母/value は None。
- 空連続観測、T=0、完全な空台帳: 全計数0、各 metric の分子0、分母0、value None、分布のビンは全て0。
- 背景だけの1受理: Ns=0、受理率 None、純度0、誤ペア1。完全な真値なしの場合は観測 X/C/受理数を維持し、Nok/Nerr/Nmiss/真偽別ヒストグラムは None。
- incomplete、calibration、複数真受理、完全指定なのに欠落した由来、誤った参照を区別する。
- 一信号の一候補に複数段階・複数背景寄与が存在する場合、同一信号でも stage 違いの場合は混在/段階不一致に分類する。
- W=0、Δt=0、窓上端/隣接外、異 triad、区間順序・入力順序、ビン上端（1,2,4,8,16,32）と 32 を超えた標本を固定する。

## 7. 実装前の検証計画と履歴

先行テストでは上記 A/B/C の代表ケースを実装前に固定する。追加ケースとして、混在の各種類・不正候補とペア参照、ビン隣接値・無効な τ の検査を実装前に揃える。実装後に実生成器→選別器→評価器（E01〜E04 小規模、seed 42、6 窓）を接続し、独立全探索と変種による検出力を確認する。正式試行は M2-03。

以下は実装前のドラフト時点の記録である。実装後の結果は §8 に記録する。

### 先行ドラフトの実測（2026-12-04）

- `test_evaluation.py` に 28 件の決定的な期待値を記述し、pytest で全件収集した（skip / xfail なし）。
- `UV_CACHE_DIR=$(mktemp -d) UV_NO_SYNC=1 MPLCONFIGDIR=$(mktemp -d) make test`: 既存 253 件合格、先行 28 件は未実装の評価モジュールの import による setup error。意図した実装前の状態であり、28 件の評価結果はまだ検証していない。M1-06 は独立ブランチ（PR #20）のため今回の既存件数に含めていない。
- A の手製 fixture について、M1 の validate_truth による参照検証、候補 12 件と受理 5 件が既存選別器と一致すること、独立した全探索で X=5 / C=0 となることを確認した。
- 先行テストの実行・独立参照実装、変種検証、小規模結合試験は実装時に行う。正式な E01〜E04 の統計試行は M2-03。

### レビュー対応による実装前の期待値確定（2026-12-04）

PR #21 のレビューの実装前必須4件とテスト補強6件を反映した。換算は M0-03 §2.1 に揃え、評価不能理由・生成遅延分布の適用条件を固定した。先行28件のうち秒換算の3ケースの期待値を契約に合わせて修正し、適用外理由・全真偽項目・極大性のアサートを補強した。27ケースを追加し、実装前に55件を収集した。M1-06 マージ後の main（5170273）を取り込んだ環境で、既存301件合格、先行55件は評価モジュール未実装の import による setup error。skip / xfail は使用していない。


## 8. 実装と検証結果（2026-12-04）

実装: `simulation/pylogic/src/cowan_reines/evaluation.py`。観測区間ごとの候補・受理対の参照を先にすべて検証し、次に真値を検証する。構造に反する入力と真偽評価が適用外の入力を区別する。観測のみの結果の集計と真偽の事後分類は分離され、選別器を呼び直さない。候補分類を再計算しない。入力のレコード・配列は変更しない。真値に複数寄与があれば不純として扱い、受理された同一信号が複数なら run 全体の真偽依存項目のみを null にする。

全適格対 X と競合 C は各区間・triad 内で時刻順に走査する。各 prompt から見た delayed の適格範囲を二つの単調ポインタで求め、遅延側の次数を範囲加算と累積和で計数する。両端未使用の適格対は未使用 delayed の累積個数で判定する。候補数を N とすると整列 O(N log N)、以後 O(N) の走査、メモリ O(N)。全適格対は保存しない。

真の適格対と窓非依存の真遅延分布は純粋な同一信号・triad の時刻でグループ化する。遅延候補一つなら記録値の差を直接比較し、複数なら記録値の減算を比較キーとする二分探索で適格範囲／ビン別件数を得る。O(N log N)（ビン数固定）、個々の適格対を列挙しない。棄却候補は適格対に含めない。全計数と指標の分子・分母を個別に保持する。生成遅延は選別に依存しない関数で集計する。

### 使用例

```python
from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.config import GenerationConfig
from cowan_reines.decay_model import generate_independent
from cowan_reines.evaluation import (
    IntervalSelection, evaluate_selection, generated_delay_histogram,
)

observed, truth = generate_independent(
    GenerationConfig(), signal_count=16, duration_us=64,
    seed=42, experiment_id=3,
)
selections = []
for observation in observed.observations:
    candidates = build_candidates(
        observation.hits, duration_us=observation.duration_us,
        triad_ids=observed.triad_ids,
    )
    selections.append(IntervalSelection(
        observation.observation_id, candidates,
        pair_candidates(candidates, window_us=4),
    ))
result = evaluate_selection(
    observed, selections, window_us=4, tau_us=4, truth=truth,
)
generated = generated_delay_histogram(observed, truth, tau_us=4)
```

### 検証

- 先行期待値55件をコミット `526aeb7` で実装前に固定し、実装後に変更せず全件合格した。共通データ契約の秒換算に合わせた修正は実装前のレビュー対応で行った。
- スクラッチの独立全探索参照実装でも55件合格。共通型と公開結果型を再利用するが、参照検証・全候補対の列挙・真値分類・ビン集計を独立に記述した。
- スクラッチの本実装に24変種を個別に注入して検証した。旧28件（契約準拠の秒換算へ修正済み）は4変種（右閉ビン、observable_true_delay の窓打ち切り、rejected 混入、秒換算の乗算）を検出し、20変種がすり抜けた。更新55件は24変種の全てを検出。未変更版はそれぞれ28/55件合格した。
- 24変種の内訳: 上記4、理由常時None、生成遅延の incomplete 無視・欠損Dスキップ・calibration受理、極大性を X>K に置換、不完全真値の参照検証省略、delayed不純無視、信号背景の片方向判定、候補ヒット再利用・左右・triad・時刻・右エネルギーの検証省略、ペア分類・triadの検証省略、片側候補共有の許容、窓幅検証省略、2区間目以降の省略、不適用時の真偽適格対漏洩、複数適格対だけで不適用。スクラッチはコミットしない。
- 結合テスト6件（`test_evaluation_integration.py`）: seed 42 の小規模 E01/E02/E03/E04、E02〜E04 は0と6窓（1,2,4,8,16,32 µs）で観測・真値を固定。独立全探索で X/C・真偽適格対・極大性・真偽分類・全指標・分布を照合。観測のみの計数と真値ありの観測計数の一致、入力順不変も確認した。合計20組の複数パルス・複数 triad・独立区間の手製乱数観測で5窓を適用し、実受理・空受理の200評価を全探索と比較した。2,000×2,000 の密な適格グラフで X=4,000,000、C=2×2,000×C(2,000,2) を確認（全対を保存しない）。
- 標準 `make test`: **362件合格**（既存301＋先行55＋結合6、0.65 s）。Python 3.12.16 / NumPy 2.5.5 / Matplotlib 3.11.2 / pytest 9.2.0。依存・ロック・選別器・共通スキーマ・既存のテストは変更なし。

### 計画規模のスモーク（正式試行ではない）

```bash
.venv/bin/python -u scripts/smoke_evaluation.py
```

初期計画と同じ E02〜E04 の生成規模、seed 42、W=4 µs の1窓のみ。観測の生成・選別から評価・生成遅延分布へ接続し、観測極大性と件数保存則、M1-05 の受理数との一致を確認した。生データや正式な集計結果は保存しない。下記はスモーク計数と実行時間（参考値）であり、統計判定ではない。

| 実験相当 | 区間 | 候補 | X | C | K | 生成＋選別 (s) | 評価 (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| E02 | 1 | 400,336 | 164 | 1 | 163 | 4.780 | 1.285 |
| E03 | 100,000 | 200,000 | 63,048 | 0 | 63,048 | 2.012 | 0.447 |
| E04 | 1 | 420,454 | 8,189 | 119 | 8,072 | 4.740 | 1.314 |

M2-02 の CLI / CSV・JSON 永続化、M2-03 の正式3シード・全窓・統計判定、M2-04 の図、Geant4 は未実施。E01 の平均・和・CDF の判定、E02 の解析式、不確かさ・3シード集計も M2-03 の範囲。

### 実装レビュー後の追加検証（2026-12-05）

- PR #21 の実装レビューの軽微1件に対応し、同一ヒットの複数寄与で other の行を先頭に置くテストを1件追加した（従来の期待値は変更なし）。
- スクラッチの複数寄与後勝ち上書き変種は追加前の61件（先行55＋結合6）で合格し、追加後の62件で該当1件が失敗することを確認した。未変更版62件・独立全探索参照の単体56件は合格。評価器本体は無変更。
- 任意指摘にも対応し、規模スモークの判定は assert から明示的な RuntimeError に変更した。通常実行・python -O の両方で上表の E02〜E04 の区間数、候補数、X、C、K が一致した。python -O でも失敗条件が RuntimeError を送出することを確認した。
- 標準 `make test`: **363件合格**（既存301＋先行55＋結合6＋実装レビュー追加1、1.08 s）。依存・ロック・共通型・観測選別器・評価器本体は無変更。正式試行等の未実施範囲は上記のとおり。
