# M1-03: 信号・背景の生成器

- 実装日: 2026-12-02（JST）
- 根拠: [Python モデル §2–3・§7–8](python_coincidence_model.md)、[共通データ契約](data_format.md)、[M1-02](m1_02_common_models.md)
- 実装: `simulation/pylogic/src/cowan_reines/decay_model.py`
- テスト: `simulation/pylogic/tests/test_decay_model.py`

## API

すべての生成器は `GenerationConfig` と明示的な seed・experiment_id を受け取り、`(ObservationDataset, TruthDataset)` を返す。seed は 0〜2³²−1、experiment_id は 1〜2³²−1 の Python 整数を要求する（[M1-02](m1_02_common_models.md#乱数系列)）。後続の選別には前者のみを渡す。実験別の個数・時間・率は呼び出し側が指定する。

| 関数 | 用途 | 観測モード |
| --- | --- | --- |
| `generate_truth_only(config, signal_count=..., seed=..., experiment_id=...)` | E01: 観測端で切らない生成遅延の台帳 | truth_only |
| `generate_continuous(config, duration_s=..., seed=..., experiment_id=...)` | E02/E04: 任意の率の信号・prompt 背景・delayed 背景を同じ区間に重ねる | continuous |
| `generate_independent(config, signal_count=..., duration_us=..., seed=..., experiment_id=...)` | E03: 各信号を prompt 時刻 0 の独立区間に配置 | independent |

一組の triad のみをモデル化し、`triad_id` の既定値は `T0`。固定個数モードでは使用しない率が誤って指定されないよう、全率 0 を要求する。連続観測では長さ 0、全率 0、いずれかの過程の率 0 が許される。truth_only は標本数 0 を許し、independent はデータ契約に合わせて正の標本数と正の区間長を要求する。

小規模な E04 相当の生成例（正式な試行ではない）:

```python
from cowan_reines.config import GenerationConfig
from cowan_reines.decay_model import generate_continuous

observed, truth = generate_continuous(
    GenerationConfig(
        signal_rate_hz=100,
        prompt_rate_hz=2000,
        delayed_rate_hz=2000,
    ),
    duration_s=0.1,
    seed=42,
    experiment_id=4,
)
```

## 生成と乱数の抽出順

M1-02 の固定された PCG64 系列を変更せず、使用する系列を一試行に一度ずつ初期化する。時系列の抽出結果は整列せず、以下の順にイベント台帳を作成する。

1. 連続観測の信号数を系列 1 の Poisson(rate × duration_s) で抽出し、系列 2 でその個数分の一様な発生時刻（µs）を抽出する。独立観測では個数と時刻 0 を指定するため系列 1・2 は使わない。
2. 系列 3 で全信号の指数分布遅延を抽出する。NumPy が返した厳密な 0 は同じ系列で再抽出し、該当位置を元の順序で置換する。truth_only はこの系列のみを使用する。
3. 系列 4 で信号 prompt のエネルギーを `(N, 2)` の一様分布標本として L/R 順に抽出する。系列 5 で delayed の全エネルギーを N 個抽出して等分する。エネルギーは観測端による欠測の有無にかかわらず先に全件抽出する。
4. 連続観測の prompt 背景は系列 6・7・8、delayed 背景は系列 9・10・11 で別々に候補数、時刻、エネルギーを抽出する。背景エネルギーの方法は対応する信号段階と同じ。個々の槽の独立ヒット過程ではなく、L/R がそろった合成候補の実効発生過程である。
5. 観測ヒットを信号、prompt 背景、delayed 背景の順に統合する。信号内では各イベントの prompt L/R、観測可能な delayed L/R の順、背景内では各候補の L/R の順で未割当てヒットを保持する。系列 12 の `permutation(n_hits)` をその順に割り当て、観測 ID は run 全体で一意にする。独立観測でも同一の run-wide 順列を使い、区間ごとには割り当てない。出力する各観測区間のヒット行は ID 昇順とし、生成順を観測の行順に残さない。

時刻は binary64 の記録値を使い、観測区間は `[0, duration_us)` とする。一様抽出で丸めにより上端に達した時刻は同系列で再抽出する。delayed 時刻は prompt + D の記録値で判定し、特別な量子化や時間差への補正は行わない。非有限の生成遅延・delayed 時刻・期待件数は失敗扱いとする。

観測区間外の delayed は両槽とも生成ヒットから除くが、台帳の正の生成遅延とイベントは残す。真値の対応表は実際に観測されたヒットだけを参照する。合成モデルなので捕獲時刻・変換元イベント ID は null、capture_status は not_applicable とする。観測データセットと真値の参照整合性を返却前に検証する。

## 検証

- Python 3.12.16、NumPy 2.5.5、pytest 9.2.0。既存のロック済み環境を使用。
- 追加テスト 44 件。固定シードの各 Poisson・一様・指数分布標本と順列の直接照合、正の遅延と 0 の再抽出、エネルギーの等分・L/R 構成、観測端の内側・上端・外側、独立区間、背景のみ、空データ、設定検証、真値分離と参照整合性、系列の独立性と再現性を確認。
- `.venv/bin/python -m pytest simulation/pylogic/tests/test_decay_model.py -q`: 44 件合格。
- 標準の `make test`: PR #17 のレビュー対応後、全 140 件合格（環境 smoke 2 件、M1-02 94 件、M1-03 44 件）。キャッシュ書込を制限するサンドボックス内での回避策は [M1-02 の検証状況](m1_02_common_models.md#検証状況) を参照。
- 固定シード 42、再現性確認には 43 と異なる experiment_id も使用。抽出数・分布の統計的な合格判定とは区別する。
- PR #17 のレビュー対応時、M0-02 §7 の規模・設定における seed 42 の生成のみをスモーク実行し、全モードで正常終了した（下表）。選別・保存・統計判定は行っていない。

| 実験相当 | 観測区間数 | 生成イベント数 | 観測ヒット数 |
| --- | ---: | ---: | ---: |
| E01 | 0 | 100,000 | 0 |
| E02 | 1 | 400,336 | 800,672 |
| E03 | 100,000 | 100,000 | 400,000 |
| E04 | 1 | 410,340 | 840,908 |

M1-04 選別器との統合、M1-05 の先行選別テストおよび生成・選別スモークについては [M1-05 の検証記録](m1_05_selection_tests.md) を参照。CSV/JSON 保存、M2 の正式試行・統計判定、Geant4 は未検証。史実の装置応答や実測レートの再現は本生成器の適用範囲外。
