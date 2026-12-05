# Python / Geant4 共通データ形式（v1）

- 策定日: 2026-11-30
- 対応タスク: [M0-03 / Issue #3](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/issues/3)
- 関連する決定: [ADR-0003](adr/0003-common-data-format.md)
- 選別・評価の仕様: [M0-02 設計書](python_coincidence_model.md)
- スキーマ版: `1.0.0`（レビュー対象の初版）

## 1. 目的と変換境界

Python の合成モデルと Geant4 の検出応答から同じ観測ヒットを構成し、同一の候補化・ペアリング処理に入力する。生成した粒子やイベントの識別情報は、変換に必要な場合と性能評価にのみ用いる。**選別器には真値の台帳やラベルを渡さない。** 共通形式は実際の検出器応答を再現したことを意味せず、モデル間の差を追跡するための境界である。

```mermaid
flowchart TD
    PY["Python: 合成ヒット・生成真値"] --> OBS["共通観測: observations / hits"]
    G4["Geant4: イベント・付与エネルギー"] --> CONV["変換: 時刻配置・集約・背景合成"]
    CONV --> OBS
    PY --> TRUTH["評価専用: events / hit_truth"]
    CONV --> TRUTH
    OBS --> SEL["観測区間ごとの共通選別器"]
    SEL --> PAIRS["候補・受理ペア"]
    PAIRS --> EVAL["評価・集計"]
    TRUTH --> EVAL
    META["metadata: モデル・条件・版"] --> CONV
    META --> SEL
    META --> EVAL
```

図の `metadata` から選別器に渡すのは検出器の構成と選別条件のみ（シード・生成数・モデルの真値パラメータは渡さない）。M0-02 のエネルギー条件・同時刻条件・決定的な一対一選別・評価指標を本書で変更しない。M0-03 ではファイル形式・型・集約規則を決め、コード実装や数値実験は M1 以降とする。

## 2. 共通規約

### 2.1 シリアライズ・数値・単位

- 表形式は UTF-8（BOM なし）の CSV、区切りはカンマ、ヘッダーは必須。JSON は UTF-8 の標準 JSON とし、非有限数を許す実装拡張は使わない。空の表もヘッダーを持つ。列の順は本書の記載順を標準とし、読み込みは列名で行う。
- ID と計数は非負整数（ID は `0` から `2^53 - 1` まで、計数も同範囲）。CSV では十進整数、JSON では整数、比較は数値順。先頭ゼロ付きの表記・小数・負号・指数表記を ID や計数に用いない。`run_id`・`selection_id` は別途定義する文字列 ID。
- 時刻・エネルギー等の実数は IEEE 754 binary64 とし、CSV/JSON には元の binary64 に往復できる十進表記（最短往復表記、または有効数字 17 桁など）で保存する。NaN、±∞、型違いは不正入力。非負量の `-0.0` は `0.0` と同一扱いとする。
- 必須の値は欠損を許さない。本書で nullable とした項目のみ、CSV では空欄、JSON では `null` で表現する。空欄・未定義と正当な値の 0 は区別する。文字列 `NaN` や `-1` を欠損の代用にしない。

| 量 | 単位 | フィールド例 |
| --- | --- | --- |
| 時刻・遅延・時間窓・集約幅 | µs | `time_us`, `delta_t_us`, `window_us`, `bin_width_us` |
| 観測時間（実行条件・率の分母） | s | `total_observation_time_s`（区間長は `duration_us`） |
| エネルギー | MeV | `energy_mev`, `edep_mev` |
| 長さ | mm | ジオメトリのパラメータ（`*_mm`） |
| 発生率・誤ペア率 | Hz（count/s） | `*_rate_hz` |

秒から µs は 10⁶ 倍、µs から秒は 10⁶ で割る。単位を数値セルに混ぜず、列名またはメタデータで固定する。変換後の記録時刻を保存時にさらに丸めない。選別は読み戻した記録時刻で厳密に行い、比較時の暗黙の epsilon は設けない。例えば E02 の 1,000 s は 10⁹ µs で、binary64 の隣接値の間隔は終端付近で約 1.2×10⁻⁷ µs。より長い時系列や細かい分解能で区別が失われる場合は、時刻表現・観測区間の分け方を再設計し、無断で量子化しない。

### 2.2 名前空間と識別子

- `run_id`: 一組の生成済み観測・真値と、その解析バンドルを識別する文字列（ASCII の英数字・`-`・`_`、1 文字以上、保存先で一意）。窓幅だけを変えても同じ `run_id` とヒット ID を使う。独立シードで再生成した入力は別の実行とする。窓幅以外の選別条件を変える派生バンドルは §6 に従い、元の実行を参照する。
- `observation_id`, `hit_id`, `event_id`: それぞれ実行内で一意な独立の整数名前空間。異なる実行の同じ整数は同一対象を意味しない。ヒット ID は欠番を許し、由来・粒子・段階・真の対関係を符号化しない。生成元が異なるヒットを重ねた後、一度だけ衝突のない ID を割り当てる。割当て順はエネルギー以外の観測情報（時刻等）または真値・エネルギーと独立な順列に基づく決定的な規則とし、同順位の処理も含めてその規則・乱数系列を記録する。イベント ID・段階・エネルギーによるソートは用いない。ラベルを変えても既存の観測 ID は変えない。
- `detector_id`: `<triad_id>:L` または `<triad_id>:R`。`triad_id` は ASCII の英数字・`-`・`_`、大文字小文字を区別する。初期配置は `T0:L`, `T0:R`。中央標的は観測槽ではないため、このヒット表に含めない。使用する triad をメタデータに列挙する。
- `candidate_id`: `(left_hit_id, right_hit_id)` の組。左・右の順の辞書式（各成分は整数）に比較する。例えば `(2, 10) < (10, 2)`。CSV では二列に分け、連結文字列や行番号を識別子にしない。
- `selection_id`: `run_id` 内で一意な文字列（`run_id` と同じ文字規則）。一つの観測セットへの一つの選別設定を識別する。受理ペアの識別子は、その選別設定内の `(prompt_candidate_id, delayed_candidate_id)` の組。

## 3. 観測と選別結果のスキーマ

### 3.1 観測区間: `observations.csv`

| 列 | 型 | 意味・制約 |
| --- | --- | --- |
| `observation_id` | int | 主キー |
| `duration_us` | float | 観測区間の長さ、非負・有限 |

各入力区間は独立の `[0, duration_us)`。開始を含み、終端は含まない。観測区間長が 0 ならヒットもイベントの配置もない。実行の `observation_mode` は次のいずれかとする。

| モード | 観測区間 | 選別・時間の扱い |
| --- | --- | --- |
| `continuous` | 1 行 | E02/E04 のように複数イベントと背景を一つの連続時系列へ重ねる。時間率を算出できる |
| `independent` | 1 行以上 | E03 のように一つずつ独立に選別する入力を複数保存。異なる区間同士を絶対に組み合わせない。区間長の和は連続観測の時間率に用いない |
| `truth_only` | 0 行 | E01 のような観測端を持たない生成分布の試験。ヒットと選別結果は空、観測時間は未定義 |

E03 は 64 µs の区間を生成イベントごとに一つ作る。観測区間を分けるのは生成データセットの実験条件であり、共通選別器が真値イベントでヒットをグループ化するわけではない。

### 3.2 観測ヒット: `hits.csv`

| 列 | 型 | 意味・制約 |
| --- | --- | --- |
| `observation_id` | int | 観測区間の外部キー（パーティション） |
| `hit_id` | int | 主キー、実行内一意 |
| `time_us` | float | 区間開始からの観測時刻、`0 <= time_us < duration_us` |
| `detector_id` | string | 登録された検出槽 ID |
| `energy_mev` | float | 当該ヒットの観測エネルギー、非負・有限 |

一回の選別に渡すレコードは `hit_id`, `time_us`, `detector_id`, `energy_mev` の四項目のみ。入力アダプタは `observation_id` で CSV を分けるが、この ID 自体を候補化の判断材料にしない。選別に必要な観測区間と検出器の構成・条件は引数として渡す。ファイルの行順に依存せず、時刻・ID の順序は M0-02 に従う。0 MeV は観測入力として表現できる（例えば境界条件のテスト用）が、候補の受理は M0-02 の正値・閾値条件による。

`energy_mev` は放出エネルギーではない。Python では合成観測エネルギー、Geant4 初期変換では検出槽に付与されたエネルギーの集約値を観測エネルギーの代理に使う。光量や較正済みの測定量とは区別してメタデータに意味を記録する。

### 3.3 候補: `candidates.csv`

同時刻・同一 triad の L/R を ID 順で組み合わせた結果（エネルギー条件での棄却を含む）。片槽のみの未組み合わせヒットはここに行を持たない。窓幅に依存しない M0-02 の候補化結果を一度だけ出力する。

| 列 | 型 | 意味・制約 |
| --- | --- | --- |
| `observation_id` | int | 観測区間 |
| `left_hit_id` | int | L の観測ヒットへの外部キー |
| `right_hit_id` | int | R の観測ヒットへの外部キー |
| `triad_id` | string | 両ヒットが属する triad |
| `time_us` | float | 両ヒットに共通する記録時刻 |
| `energy_left_mev` | float | L の観測値 |
| `energy_right_mev` | float | R の観測値 |
| `energy_sum_mev` | float | 両観測値の和 |
| `classification` | string | `prompt`, `delayed`, `rejected` のいずれか |

主キーは `(left_hit_id, right_hit_id)`。各ヒットは高々一行に現れる。区間、槽、時刻、エネルギーは参照したヒットと一致し、分類は M0-02 の閾値規則に従う。`classification` は観測量から決まる分類値であり、後述する真値の `stage` とは別物。

### 3.4 受理ペア: `selections/<selection_id>/pairs.csv`

| 列 | 型 | 意味・制約 |
| --- | --- | --- |
| `observation_id` | int | 観測区間 |
| `prompt_left_hit_id` | int | prompt 候補 ID の第 1 成分 |
| `prompt_right_hit_id` | int | prompt 候補 ID の第 2 成分 |
| `delayed_left_hit_id` | int | delayed 候補 ID の第 1 成分 |
| `delayed_right_hit_id` | int | delayed 候補 ID の第 2 成分 |
| `delta_t_us` | float | delayed 時刻 − prompt 時刻 |

二候補の ID は `candidates.csv` を参照し、同じ観測区間・triad で `0 < delta_t_us <= window_us` を満たす。プロンプト・遅延の分類がそれぞれ一致し、一つの候補は同じ `selection_id` 内で再利用しない。採否のみを表し、正誤や由来を列に含めない。

## 4. 評価専用の真値

### 4.1 生成イベント台帳: `events.csv`

生成した signal 1 件、または合成背景候補 1 件、または基礎応答試験用の発生イベント 1 件につき一行。検出ヒットが 0 件でも必ず行を残す。背景と信号を別々に生成しても、共通実行では `event_id` が一意になるよう再割当てする。

| 列 | 型 | 意味・制約 |
| --- | --- | --- |
| `event_id` | int | 主キー（評価専用） |
| `observation_id` | int / null | 配置先の観測区間。`truth_only` のときのみ null |
| `origin` | string | `signal`（真の信号発生）、`background`（合成背景候補）、`calibration`（E05/E06 等の基礎試験） |
| `event_time_us` | float / null | 区間内の発生時刻（有限、`0 <= event_time_us < duration_us`）。`truth_only` のときのみ null |
| `background_stage` | string / null | `background` のとき `prompt` または `delayed`、それ以外は null |
| `generated_delay_us` | float / null | Python 合成信号の生成遅延 D（正・有限、区間外の値も保存）。適用外は null |
| `source_event_id` | int / null | Geant4 由来なら変換元のイベント ID（§5）、合成イベントなら null |
| `capture_status` | string | `captured`, `not_captured`, `unknown`, `not_applicable` |
| `capture_time_rel_us` | float / null | `captured` のときのみ生成元のイベント原点からの捕獲時刻（非負）。他は null |

時間情報の意味を区別する。理想モデルの D は観測端で切る前の prompt から delayed までの生成遅延。Geant4 の捕獲までの相対時間はそのまま D や受理ペアの時間差とはみなさない。Geant4 の観測応答には未捕獲、未検出、複数パルスがあり得る。捕獲の状態を追跡していない場合は `unknown`、適用外（合成モデル、背景等）は `not_applicable` とする。

`truth_only` 以外では、`event_time_us` は対応する観測区間に対して `0 <= event_time_us < duration_us` を満たさなければならない。観測開始前と観測終端ちょうどのイベントは不正入力とし、区間長が 0 の場合は発生イベントを配置できない。E01 の `truth_only` では `observation_id` と `event_time_us` を null とし、生成遅延の母集団を台帳から直接読む。信号イベントの母数 `N_s` は `origin=signal` の行数であり、観測・候補・真値対応表の行数から逆算しない。途中の実行失敗を未検出に見立てることは禁止し、生成／輸送の正常完了を別途確認する。

### 4.2 ヒットの由来: `hit_truth.csv`

| 列 | 型 | 意味・制約 |
| --- | --- | --- |
| `hit_id` | int | 観測ヒットへの外部キー |
| `event_id` | int | 生成イベント台帳への外部キー |
| `stage` | string | `prompt`, `delayed`, `other`（どちらの段階にも由来しない既知の寄与） |

主キーは `(hit_id, event_id, stage)`。同じヒットに複数のイベントや段階が寄与する場合は複数行で保持し、同じ寄与の重複は一行にまとめる。例えば hit `70` に event `100` の prompt と event `200` の delayed が寄与したなら、`70,100,prompt` と `70,200,delayed` の二行で表す。各寄与はヒットと同じ観測区間に配置されたイベントを指す。背景の stage は台帳の `background_stage` と一致する。観測されなかったイベントは `events.csv` に残るが `hit_truth.csv` に対応行を持たないことがある。観測された一部のヒットだけに由来を付けて真の候補と判定しないため、集約した全寄与を保持する。

候補の真値は二つのヒットに対する対応行の集合から求める。全寄与が一つの signal / background イベント・一つの段階からなり、当該段階が観測分類と一致するときのみ純粋な候補とする。両候補が純粋で同一 signal の prompt と delayed である場合は真のペアとなる。それ以外は [M0-02 §5](python_coincidence_model.md#5-評価指標と分母) の四区分に従う。評価側で同じ signal を複数の正受理に数えない。

初期 Python モデルでは一イベントにつき各段階は一候補以下なので、真のペアの重複は生じない。Geant4 の複数パルスにより同じ signal に複数の真の受理ペアが生じた場合、M0-02 の `N_ok` と誤ペア四区分をそのまま両立できない。この場合にも観測ペアは保存するが、M0-02 準拠の真偽集計を不適用とし、M4 で重複の扱いを評価仕様として決定・レビューする。真値を利用して選別をやり直したり、任意にペアを誤分類したりしない。

シミュレーションの真偽評価には完全な由来対応が必要。真値が未出力・不完全なら観測のみの選別は可能だが、真の受理率や純度・誤ペア区分等は算出・判定しない。`other` は由来が不明という意味ではない。未解決の由来を `other` に置き換えない。評価用の完全な実行バンドルには生成イベント台帳を必須とする。由来が不完全な場合は判明している対応だけを記録し、`truth_status=incomplete` とする。E05/E06 等の `calibration` を含む基礎応答試験は M0-02 の信号・背景の真偽評価の対象外とする。

## 5. Geant4 からの変換

### 5.1 イベント内時刻と観測時刻

Geant4 の一イベントを一つの独立した輸送計算として扱う。イベント番号や計算時間は検出器の発生時刻ではない。初期の変換用出力境界を次のように定義する（詳細な Geant4 の保存実装は M4-01〜02）。

| 出力 | 必須の列と意味 |
| --- | --- |
| `geant4_events.csv` | `source_event_id`（int、一輸送実行内で一意）、`capture_status`、`capture_time_rel_us`（§4.1 と同じ意味）。未検出・未捕獲の正常完了イベントも含む |
| `geant4_deposits.csv` | `deposit_id`（int、一輸送実行内で一意）、`source_event_id`、`detector_id`、`time_rel_us`（float、非負、イベント原点からの相対時刻）、`edep_mev`（float、正・有限）、`stage`（評価専用、§4.2 と同じ） |

付与の記録は検出槽内でのエネルギー付与を対象にし、各 step の付与エネルギーとその step の終端時刻を一つの記録とする近似を採る。付与 0 は出力しない。粒子の全エネルギー・標的内の付与とは区別する。各値は Geant4 側の単位から µs・MeV へ明示的に変換して一度だけ出力する。ジオメトリ・粒子起源の記録が必要なら追加のネイティブデータに保持する。`stage` の対応は生成粒子・その二次粒子の起源に基づいて追跡するもので、観測エネルギーや時間窓から逆にラベルを付けない。具体的な追跡方法と妥当性は M4 で検証する。

変換器は一輸送実行の全イベントを `events.csv` の `source_event_id` で一対一に参照する（v1 では同じ輸送イベントを複製しない）。独立区間での検出応答を比較するなら各イベントを別の区間に配置し、発生時刻を 0 µs とする。連続時系列なら観測区間とその中の発生時刻 `t0` を別に生成・保存し、全付与の `time_rel_us` を共通の時刻へ移す。

```text
t_abs_us = event_time_us + time_rel_us
```

観測区間外（`t_abs_us >= duration_us`）の付与は観測ヒットに含めないが、元の付与データとイベント台帳は保持する。負値・非有限値・数値の桁落ちにより必要な時間分解能を区別できない設定は検証で扱う。

固定イベント数を配置する場合は区間内の一様発生時刻を生成するなど、条件付きの発生時刻モデルとする。ポアソン個数を使う場合は輸送するイベント数自体を先にその分布から決める。固定数とポアソン個数の実験を同一視せず、観測時間・発生率・イベント数の決め方・シードを保存する。

### 5.2 ヒット集約と時間分解能

M0-02 の理想 Python データは生成したパルスがすでに一槽一ヒットのため集約しない。意図的な時間量子化も行わない。一方、Geant4 の付与記録をそのままヒットとすると同一のパルスを複数回数える可能性があり、別槽で時刻が完全一致するとも限らない。初期の応答変換には、次の **共通クロックの固定幅ビン** を採用する。

1. 観測区間に配置した全付与記録を、観測区間の真の時刻端で先に切る。
2. 正・有限の幅 `bin_width_us = q` を設定する。区間ごとに 0 を原点とし、`k*q <= t_abs_us < (k+1)*q` に属する付与を `(observation_id, detector_id, k)` ごとに集約する。`k` は非負整数。境界は記録値と q の実数値で定義し、浮動小数点の除算が整数境界に丸められる場合もこの規則に従う。境界にちょうど一致する付与は右のビンに入る。
3. 一グループの `edep_mev` を決定的な加算（`deposit_id` 順の binary64 値を精度の高い総和で合計し、使用した方法を記録）で集約し、一つの観測ヒットとする。異なる検出槽は合算せず、イベント ID や真値 stage でビンを分けない。時系列上で異なるイベントが同じグループに入ることもある。
4. 観測時刻はビン左端 `k*q` を binary64 に変換した値。ビン番号の違う端が同じ記録時刻になる、区間外になる、エネルギー和が非有限になる設定は不正。L/R に共通クロックを使うため、同じビンの両槽は完全に同じ時刻となる。複数由来の寄与は §4.2 に残す。

観測区間長 `T = duration_us` は比較条件をそろえるため原則 q の整数倍とするが、v1 は非整数倍も許容する。`k*q < T` を満たす各ビンの実効区間は `[k*q, min((k+1)*q, T))` とし、末尾が部分ビンの場合も観測時刻はビン左端、エネルギーは区間内の付与だけの和とする。幅によるエネルギーの補正や観測時間の延長はしない。例えば `T = 20.3` µs、`q = 0.5` µs なら末尾は `[20.0, 20.3)` µs で、記録時刻は 20.0 µs。`T = 0` ではビンもヒットも存在しない。整数倍かどうかはステップ 2 と同じ記録値の実数値で定める。部分ビンの実効幅は保存した T と q から導出でき、結果の比較では末尾の幅が短いことも応答条件として区別する。

ビン幅は理想化された積分・時刻分解能のパラメータであり、1956 年装置の応答時間ではない。M4 で条件を決め、固定値とその理由を実験前に記録する。サンプルでは説明用に 0.5 µs を使う。この単純化では、同じ物理パルスでもビン境界をまたげば二つに分かれ、別のパルスが一つのビンに入れば混ざる。時間窓の差も量子化され得る。エネルギー付与から追加の光量変換・確率的分解能・デッドタイムは適用しない。後から追加する場合は別モデル版とする。

### 5.3 背景の重ね合わせ

M0-02 の合成背景はすでに L/R のヒットを持つ候補の実効発生過程であり、Geant4 の付与 step として扱わない。連続観測に背景を加える場合は、独立の乱数系列で同一観測区間に生成し、同じ時刻とエネルギー単位にする。Geant4 のビン応答と組み合わせるなら背景候補の時刻も同じ共通クロックへ量子化し、両槽の時刻を一致させる。観測端での制限は量子化前に適用し、末尾部分ビンでも候補発生時刻は実効区間内のものだけを含める。発生率に用いる観測時間は実際の区間長 T であり、丸め上げた時間ではない。

背景ヒットは応答変換済みの信号ヒットへ合流させて ID を割り当てる。同じ槽・同じ記録時刻に複数ヒットがあっても、背景とは再集約せず M0-02 の観測順で候補化する。したがって、この背景合成は信号・背景のアナログな波形の重なりを表さず、同じビンでの候補混在はあり得る。背景率は合流前の合成候補発生率であって、候補化後の分類数とは限らない。実際の背景輸送や波形の重なりも集約するモデルは後続拡張とし、混合するデータのレベル・応答仮定をモデル版に記録する。

同じビン・同じ triad に信号と背景のヒットが衝突すると、ID 割当ての相対順により L/R が元の組と交差して候補の混在・棄却が生じ得る。例えば両槽に信号と背景が各 1 件あり、両槽の相対順が独立かつ等確率の順列なら、交差する確率は 1/2 となる。エネルギーで ID の順を変えると交差や棄却の件数も変わり得るため、エネルギーと無関係に候補化する M0-02 の規則を守るために §2.2 の制約を適用する。M1 / M4 では割当て規則、同順位の処理、使用する独立乱数系列を実験前に固定し、`hit_id_assignment` に記録する。結果を見て順列を選び直さない。

## 6. 実行メタデータ: `metadata.json`

一生成実行（通常は 1 実験・1 乱数シード）につき一つ保存する。次のトップレベルキーは必須。モデル固有のパラメータは下記の名前付きオブジェクトに保持し、単位・値・適用外を明記する。

| キー | 型・必須内容 |
| --- | --- |
| `schema_version` | string、共通形式の版 `1.0.0` |
| `run_id`, `experiment_id` | string、実行 ID と E01〜E09 等の実験 ID |
| `run_kind` | `simulation` / `fixture`（手製の契約例） |
| `model` | object: `kind`（`python_ideal` / `geant4_response`）、`version`、`energy_definition`（`synthetic_observed` / `deposited_proxy` 等） |
| `observation_mode`, `total_observation_time_s` | §3.1 のモード、区間長の総和を秒に換算した数値。`truth_only` のみ null |
| `triad_ids` | array[string]、登録 triad の重複なしの一覧 |
| `counts` | object: `observation_count`, `generated_signal_events`, `generated_background_prompt_candidates`, `generated_background_delayed_candidates`, `generated_calibration_events`, `observed_hits`。台帳・ヒット表から独立に照合できる計数 |
| `parameters` | object: `generation`, `response`, `background`, `hit_id_assignment`（後述） |
| `random` | object: `seed`（int / null）、`streams`（array、下記） |
| `provenance` | object: `command`, `git_commit`, `git_dirty`, `software`, `input_artifacts`（下記） |
| `truth_status` | `complete`（台帳・全ヒットの由来が完全）、`incomplete`（真偽評価不可） |
| `selection_settings` | array[object]、`selection_id`, `window_us`（非負・有限）、`rule_version`、`energy_cuts`（`prompt_min_mev`, `prompt_max_mev`, `delayed_sum_min_mev`, `delayed_sum_max_mev`, `delayed_each_positive`）。未選別の実行（`truth_only` を含む）は空配列 |

v1 では同じ実行のすべての `selection_settings` で `rule_version` と `energy_cuts` を一致させ、窓幅のみを変える。候補ファイルを窓間で共有するためである。エネルギー条件や候補化規則を変更する比較は別の解析バンドルとし、再利用する元の観測・真値の参照を記録する（生成データを変更した試行とは区別する）。`energy_definition` が信号と背景で異なる合成では両方の定義を記録する。

`parameters` の内訳:

- `generation`: イベント数の決め方、時間配置モデル、実際に使う値（理想モデルなら `tau_us`, `signal_rate_hz`、生成エネルギー分布・範囲、遅延生成法等）。Geant4 なら初期粒子・ジオメトリ（長さ mm）・physics list・必須設定・輸送イベント数等。固定個数の場合はその条件を保存する。
- `response`: `aggregation`（`none` / `fixed_time_bin`）、`bin_width_us`（後者のみ正値、前者は null）、時刻原点・付与時刻の規約、加算方法、追加の応答・効率・分解能を適用したかどうか。
- `background`: 過程の種類・候補率（`prompt_rate_hz`, `delayed_rate_hz`）・エネルギー分布・配置・重ね合わせレベル。率が未定義の手製データは null、背景なしの合成モデルは率 0 と区別する。
- `hit_id_assignment`: ID の決定規則と、乱数を使う場合はその系列の参照。

実際のシミュレーションでは `random.seed` は再生成用の非負整数、`streams` の各要素に `name`, `algorithm`, `seed_material`（整数の列等、エンジンの初期化を再現できる JSON 値）と実験・系列 ID の割当てを記録する。M0-02 の NumPy PCG64/SeedSequence について、実験 ID・生成要素ごとの ID、消費順を固定・保存する。Geant4 側の乱数エンジン・シードと時系列配置・背景側の系列は別に記録する。乱数なしなら seed は null、streams は空配列。乱数状態が再現できない場合は同条件の再現済みと主張しない。

`provenance.command` は起動・変換・選別の実行コマンドの配列。`git_commit` は使用したコードの完全なコミット SHA、`git_dirty` は未コミットの変更有無（JSON boolean）。dirty な実行では変更内容のスナップショットも参照先に保存する。`software` は使用した Python / NumPy / Geant4 / 変換器等の版と、適用される Geant4 データセット名・版、Docker イメージ識別情報を含むオブジェクト。`input_artifacts` は変換元のファイルまたは保存済み条件への参照（原則として生データバンドルからの相対 `path` と `sha256`）。入力がない生成実行なら空配列とする。手製の例では実行コード・ソフトウェア等を捏造せず、適用外を null や空オブジェクト・配列として `run_kind=fixture` と明記する。

## 7. 集計・保存場所・版管理

実行ごとに一つのディレクトリを作る。`data/raw/` 以下は Git 管理外とし、ネイティブの Geant4 出力（従来の `simulation/geant4/output/` も Git 管理外）、変換済み観測・真値・全候補・全受理ペアを再実行用に保存する。正式な集計と実行条件は `data/results/` に置く。

```text
data/
├── raw/<run_id>/
│   ├── metadata.json
│   ├── source/                    # Optional native/normalized upstream output
│   ├── observations.csv
│   ├── hits.csv
│   ├── events.csv
│   ├── hit_truth.csv
│   ├── candidates.csv
│   └── selections/<selection_id>/pairs.csv
└── results/<run_id>/
    ├── metadata.json              # Identical copy of the run metadata
    ├── summary.json
    └── histograms.csv             # Optional aggregated distributions
```

実行途中と完了済みバンドルを区別し、ファイル・参照と件数の検証が完了してから正式な結果として扱う。未選別の実行では候補 CSV をヘッダーのみとし、`selections` 配下の出力と集計の選別設定配列は空とする。窓変更は元の観測・真値を再生成せず、異なる `selection_id` で保存する。選別実行後のメタデータでは raw と results のコピーを一致させる。独立試行の集計は各 `run_id` と選別設定を参照する別集計とし、シード別の結果を消さない。CSV/JSON の集計と条件は Git に記録可能とし、巨大な生ファイルや個別ヒットはコミットしない。`scripts/make_figures.py` は集計データから `slides-jp/assets/images/` の発表図を作る。

`summary.json` の基本構造は `schema_version`, `run_id`, `selections`（選別設定ごとのオブジェクト配列）、`generation_statistics`（生成分布の集計、適用外は null）。各選別の必須項目は以下のとおり。

| キー | 内容 |
| --- | --- |
| `selection_id` | メタデータの該当設定を参照 |
| `counts` | `prompt_candidates`, `delayed_candidates`, `rejected_candidates`, `eligible_pairs`（全適格対 X）、`conflicts`（M0-02 の C）、`accepted_pairs`、`true_pairs`, `false_pairs`, `missed_signal_events`、`false_by_category`（`mixed_or_stage_mismatch`, `background_background`, `signal_background`, `different_signal_events`） |
| `metrics` | `true_acceptance`, `purity`, `false_pair_rate_hz`。各値は `numerator`, `denominator`, `value`, `unit` を持つ。率の分母は連続観測時間（秒） |
| `validation` | 事前判定の参照値・不確かさ・許容範囲・実際の判定、実験別の追加集計（未実施なら null） |

真値が不完全または §4.2 の評価契約を満たさない場合、真偽に依存する集計値・比率を null にする（`false_by_category` の各件数も null）。分母 0 の `value` も null。観測量だけで得られる候補数・ペア数は保存する。独立区間の誤ペア時間率は分母・値とも null。分母ゼロでも分子の実計数は保存する。各 metric の `unit` は無次元比率なら `1`、時間率なら `Hz` とする。E01 の生成統計・E02〜E04 の実験別判定の詳細項目は M2 で本契約と M0-02 を満たすよう追加する。

各 metric の `value` は分母が正で両計数・量が定義されている場合、保存した `numerator / denominator` を binary64 で計算する。特に誤ペア率は `numerator / total_observation_time_s` とし、観測時間を µs のまま使った別の計算式で置き換えない。

時間差の集計 CSV は、`selection_id`（窓に依存しない分布は空欄）、`distribution`（`generated_delay`, `observable_true_delay`, `accepted_all`, `accepted_true`, `accepted_false`）、`bin_left_us`, `bin_right_us`（最終オーバーフロービンのみ空欄）、`count`, `total_count` とする。時間区間は M0-02 §5.2 の左閉右開。各 `distribution` と `selection_id` の組について全ビン（オーバーフローを含む）の `sum(count) == total_count` とし、分母は同じ分布の標本総数を保存する。Python の `generated_delay` は生成信号数 `N_s` が分母だが、`observable_true_delay` の分母は観測端・欠測・候補形成の影響を受けた後も観測可能な真のペア数（窓幅によらない分布の標本総数）であり、`N_s` ではない。受理ペアの各分布もそれぞれの標本総数を使う。分母 0 は正規化未定義とする。∞ を非有限数で出力しない。

版の更新は Semantic Versioning の考え方に従う。型・単位・主キー・判定意味等の互換性を壊す変更はメジャー版、後方互換な追加はマイナー版、意味を変えない訂正はパッチ版。読取側は未対応の版を明示的に拒否し、暗黙に別の単位や規則へ変換しない。共通形式の版と生成モデル・選別規則・ソフトウェアの版は別に追跡する。

## 8. 後続の入力・出力検証

| 検証項目 | 期待する結果 |
| --- | --- |
| 型・単位・境界 | 不正な ID、数値、未登録 detector、区間外のヒット・発生イベント（終端ちょうどを含む）、NaN / ∞、不正な窓を拒否。時刻・整数は保存／読み戻しで一致 |
| 主キー・外部キー | 重複 ID、孤立した真値行、別区間の参照を拒否。完全な真値なら各ヒットの由来が 1 件以上 |
| 件数と欠測 | 全生成イベントが台帳に存在し、計数がメタデータと一致。未検出／区間外の delayed を母数から落とさない |
| 観測だけでの選別 | 観測と条件が同じなら真値ファイルの除去・ラベルの入替え・CSV の行順変更で選別結果が変わらない |
| 対の一貫性 | 候補のヒット参照と順序、ペアの分類・窓境界・同一 triad・非再利用。独立観測間を越えない |
| 変換の一貫性 | 単位変換、時刻配置・区間端、ビン境界（末尾部分ビンを含む）、複数付与のエネルギー保存と由来の集合、合成背景の同一時刻と非衝突 ID。同一ビンの衝突時も固定した ID 割当て規則で再現できること |
| 評価の一貫性 | M0-02 の真偽計数・分母・ゼロケース・ヒストグラム境界と分布ごとの件数保存。評価不能時は null とし、観測値を捨てない |

メトリクスの決定的なテストでは §7 の計算式を使い、保存値との一致を確認する。数学的に等しい別の式による独立検算では binary64 の演算順に伴う微小な丸め差が生じ得るため、実数の集計値に限り事前に定めた許容差（例えば `math.isclose` の `rel_tol=1e-12, abs_tol=0.0`）で比較できる。ID・整数計数・時刻の往復保存および選別・ビンの境界判定にはこの許容差を適用しない。

M1-02 / M1-05 は共通型と決定的テスト、M2 は出力・集計・統計判定、M4-04 は Geant4 の変換を実装する。M2-02 の実装されたリーダー・CLI の対応範囲・互換性方針・検証実績は [M2-02 実装記録](m2_02_simulation_io.md) を参照する。

M2-02 の汎用リーダーは v1.0.0 の必須値を厳密に照合し、未知の互換的な JSON 拡張を保持する。選別規則の意味に影響する未知の設定は拒否する。窓の変更は同じ run ID の別保存先スナップショットとして生成元を保持し、旧データを上書きしない。互換的な追加キー `histogram_scale_us` は分布のビン尺度を明示し、物理生成時定数を持たない観測データでの分布集計にも使用できる。これは物理モデルの `tau_us` の変更を意味しない。

## 9. 手製サンプル（シミュレーション結果ではない）

[`docs/examples/common_data_v1/`](examples/common_data_v1/README.md) に共通バンドルの小例を置く。20 µs の観測区間に三つの架空の信号イベントと独立な二つの背景候補を配置し、付与の集約と時刻変換、真のペア、誤ペア、区間端での欠測、ヒットが一つもないイベントを表現する。サンプルの数値は契約の例示用で、物理モデルの統計的な参照値・実測値ではない。
