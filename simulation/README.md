# シミュレーション

`pylogic/` は合成信号・背景から遅延同時計測を調べる。Geant4 の E05 は陽電子の減速・消滅・槽への付与から、時間窓をかける前の即発候補の成立割合を求める。両者は同じ Python の候補化関数を使う。[E05 実験計画](../docs/e05_positron_response_plan.md)・[共通データ契約](../docs/data_format.md)

## E05 を再現する

プロジェクトルートで Docker Desktop または Linux arm64 の Docker と、`make install` 済みの Python 環境を使う。最初のコマンドが Geant4 本体・データの取得とビルド、公式 B1 の 3 イベントのスモークを行う。その後の輸送コンテナはネットワークなしで動く。

```sh
make geant4-build
work_dir=$(mktemp -d)
.venv/bin/python scripts/run_e05_transport.py rest 9052 100 "$work_dir/rest"
.venv/bin/python scripts/extract_geant4_data.py convert "$work_dir/rest" --run-id rest --data-dir "$work_dir/checks"
for trial in a b; do
  .venv/bin/python scripts/run_e05_transport.py moving 9051 10 "$work_dir/check-$trial" || exit 1
  .venv/bin/python scripts/extract_geant4_data.py convert "$work_dir/check-$trial" --run-id "check-$trial" --data-dir "$work_dir/checks" || exit 1
done
cmp "$work_dir/check-a/geant4_deposits.csv" "$work_dir/check-b/geant4_deposits.csv"
cmp "$work_dir/checks/raw/check-a/candidates.csv" "$work_dir/checks/raw/check-b/candidates.csv"
.venv/bin/python scripts/run_e05_transport.py moving 9053 1000 "$work_dir/pilot"
.venv/bin/python scripts/extract_geant4_data.py convert "$work_dir/pilot" --run-id pilot --data-dir "$work_dir/checks"
```

正式試行は同じイメージを使い、異なる 3 シードを個別に保存する。各変換はエネルギー収支・消滅時の運動学・全イベントの台帳・v1 バンドルを検証する。集計時にも生データから再計算する。

```sh
for seed in 10501 10502 10503; do
  run_id="e05-v1-s$seed"
  .venv/bin/python scripts/run_e05_transport.py moving "$seed" 10000 "$work_dir/$run_id" || exit 1
  .venv/bin/python scripts/extract_geant4_data.py convert "$work_dir/$run_id" --run-id "$run_id" --data-dir "$work_dir/data" || exit 1
done
.venv/bin/python scripts/extract_geant4_data.py aggregate --data-dir "$work_dir/data"
.venv/bin/python scripts/make_figures.py --batch-id e05-v1 --results-dir "$work_dir/data/results" --output-dir "$work_dir/figures"
```

単一 run の再検証には `scripts/extract_geant4_data.py verify RAW_DIR RESULTS_DIR` を使う。元の輸送表、モデルとビルドの情報、材料別の生成閾値を含むログは `raw/<run_id>/source/native/` にある。シード別の `response.json` には分子・分母と Wilson 95% 区間、段階別件数、消滅・収支の検算、左右の付与度数を保存する。E05 のゼロ窓は v1 で候補表を保存するための設定で、左右の時間条件は同じ 0.125 µs ビンに入ることとする。

## E06 を再現する

中性子の捕獲過程、捕獲由来の検出槽への付与、未捕獲・付与ゼロを集計する。実行条件と事前の判定基準は [E06 の計画](../docs/e06_neutron_response_plan.md) を参照。

```sh
docker build --platform linux/arm64 --tag cowan-reines-e06:11.4.3 simulation/geant4
work_dir=$(mktemp -d)
for trial in a b; do
  .venv/bin/python scripts/run_e06_transport.py 9061 1000 "$work_dir/pilot-$trial" || exit 1
done
for table in events.csv capture_photons.csv detector_deposits.csv capture_deposit_ids.csv conditions.json; do
  cmp "$work_dir/pilot-a/$table" "$work_dir/pilot-b/$table" || exit 1
done
.venv/bin/python scripts/summarize_e06_neutron.py --pilot "$work_dir/pilot.json" "$work_dir/pilot-a"

for seed in 10601 10602 10603; do
  .venv/bin/python scripts/run_e06_transport.py "$seed" 10000 "$work_dir/e06-v1-s$seed" || exit 1
done
.venv/bin/python scripts/summarize_e06_neutron.py "$work_dir/results/e06-v1/aggregate.json" \
  "$work_dir/e06-v1-s10601" "$work_dir/e06-v1-s10602" "$work_dir/e06-v1-s10603"
.venv/bin/python scripts/make_figures.py --batch-id e06-v1 --results-dir "$work_dir/results" --output-dir "$work_dir/figures"
```

生の `events.csv` は一次中性子の終了台帳で、時刻と捕獲核種を保存する。`detector_deposits.csv` は左右の槽への正の付与を記録し、`capture_photons.csv` と `capture_deposit_ids.csv` で由来を別に照合できる。輸送時の条件、ログ、ビルドに含めたソースとデータセット一覧は各 run に保存する。集計は3シードの台帳・参照・時刻を検証し、全生成数を分母とした指標を出力する。

## E10 を再現する

E06 の検出器で、標的の CdCl₂ の質量比だけを変える。質量比を指定しなければ E06 と同じ 0.005 になる。条件と事前の判定基準は [E10 の計画](../docs/e10_cadmium_dependence_plan.md)、結果は [E10 の検証結果](../docs/e10_cadmium_dependence_results.md) を参照。

```sh
docker build --platform linux/arm64 --tag cowan-reines-e10:11.4.3 simulation/geant4
work_dir=$(mktemp -d)

# Without a mass fraction the transport must reproduce the recorded E06 tables (seed 10601).
.venv/bin/python scripts/run_e06_transport.py 10601 10000 "$work_dir/e06-check" --image cowan-reines-e10:11.4.3
.venv/bin/python - "$work_dir/e06-check" <<'PY' || exit 1
import hashlib, json, pathlib, sys
runs = json.loads(pathlib.Path("data/results/e06-v1/aggregate.json").read_text())["runs"]
recorded = next(run["raw_sha256"] for run in runs if run["conditions"]["seed"] == 10601)
for name in ("events", "capture_photons", "detector_deposits", "capture_deposit_ids"):
    table = pathlib.Path(sys.argv[1], name + ".csv").read_bytes()
    assert hashlib.sha256(table).hexdigest() == recorded[name + ".csv"], name
print("E06 tables reproduced")
PY

for level in "0 1100" "0.005 1110" "0.0484 1120" "0.1691 1130"; do
  fraction=${level% *}
  for trial in 1 2 3; do
    seed="${level#* }$trial"
    .venv/bin/python scripts/run_e06_transport.py "$seed" 10000 "$work_dir/e10-v1-s$seed" \
      --image cowan-reines-e10:11.4.3 --cdcl2-mass-fraction "$fraction" || exit 1
  done
done
.venv/bin/python scripts/summarize_e10_cadmium.py "$work_dir/results/e10-v1/aggregate.json" "$work_dir"/e10-v1-s*
.venv/bin/python scripts/make_figures.py --batch-id e10-v1 --results-dir "$work_dir/results" --output-dir "$work_dir/figures"
```

`conditions.json` に質量比、溶液の密度、Cd/H 原子数比を記録する。溶液の密度は、水の分を 0.995 g/cm³ に固定して決めた仮定の値である。

## E11・E12 を再現する

外から入る中性子（E11）と宇宙線ミューオン（E12）は、別のプログラム `cowan_reines_external` で輸送する。world を一辺 5,000 mm に広げるのはこのプログラムだけで、E05・E06・E10 の既定（一辺 2,000 mm）は変えない。
条件・事前の予想は [E11 の計画](../docs/e11_external_neutron_shield_plan.md)・[E12 の計画](../docs/e12_cosmic_muon_veto_plan.md)、結果は [E11 の結果](../docs/e11_external_neutron_shield_results.md)・[E12 の結果](../docs/e12_cosmic_muon_veto_results.md) を参照。

まず、新しいイメージでも既定の設定の出力が保存済みのものとバイト単位で一致することを確かめる。

```sh
docker build --platform linux/arm64 --tag cowan-reines-e11:11.4.3 simulation/geant4
work_dir=$(mktemp -d)
.venv/bin/python scripts/run_e05_transport.py moving 10501 10000 "$work_dir/e05" --image cowan-reines-e11:11.4.3 || exit 1
.venv/bin/python scripts/run_e06_transport.py 10601 10000 "$work_dir/e06" --image cowan-reines-e11:11.4.3 || exit 1
.venv/bin/python scripts/run_e06_transport.py 11301 10000 "$work_dir/e10" --image cowan-reines-e11:11.4.3 \
  --cdcl2-mass-fraction 0.1691 || exit 1
.venv/bin/python - "$work_dir" <<'PY' || exit 1
import hashlib, json, pathlib, sys
work = pathlib.Path(sys.argv[1])
digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
e05 = json.loads(pathlib.Path("data/results/e05-v1-s10501/metadata.json").read_text())
for item in e05["provenance"]["input_artifacts"]:
    name = item["path"].removeprefix("source/native/")
    if name.endswith(".csv") or name == "run.json":
        assert digest(work / "e05" / name) == item["sha256"], name
for batch, seed, run in (("e06-v1", 10601, "e06"), ("e10-v1", 11301, "e10")):
    data = json.loads(pathlib.Path(f"data/results/{batch}/aggregate.json").read_text())
    runs = data.get("runs") or [r for level in data["levels"] for r in level["runs"]]
    recorded = next(r["raw_sha256"] for r in runs if r["conditions"]["seed"] == seed)
    names = ["events.csv", "capture_photons.csv", "detector_deposits.csv", "capture_deposit_ids.csv"]
    for name in names + (["conditions.json"] if batch == "e10-v1" else []):
        assert digest(work / run / name) == recorded[name], (batch, name)
print("E05, E06 and E10 outputs reproduced")
PY
```

正式試行のコマンドは、それぞれの結果の文書の「検算と再現」にある。輸送の出力は `primaries.csv`（一次粒子）、`fates.csv`（一次粒子の終わり方）、`entries.csv`（一次粒子が各層に最初に入った時刻）、`captures.csv`（すべての中性子捕獲）、`deposits.csv`（槽ごと・0.125 µs のビンごとに合計した付与）と `conditions.json`。
`scripts/summarize_external.py` が全表を検証して合算し、`scripts/verify_external_sqlite.py` が集計コードを通さずに SQLite で数え直す。

Docker のバインドマウントを NAS（SMB）に直接向けると、削除できない一時ファイルが残ることがあった。輸送は SSD の作業領域で行い、全ファイルの SHA-256 を照合してから NAS へコピーする。

## E07 を再現する

逆ベータ崩壊（E07）は、別のプログラム `cowan_reines_ibd` で輸送する。一次粒子は Python（`scripts/make_e07_primaries.py`）で作った CSV を読むだけで、検出器と world は E05・E06・E10 と同じ（一辺 2,000 mm）。
条件・事前の予想は [E07 の計画](../docs/e07_ibd_cadmium_plan.md)、結果と正式試行のコマンドは [E07 の結果](../docs/e07_ibd_cadmium_results.md#検算と再現) を参照。
新しいイメージ（`cowan-reines-e07:11.4.3`）でも、E05・E06・E10・E11・E12 の既定の出力が保存済みのものとバイト単位で一致することを先に確かめた。

輸送の出力は `primaries.csv`（読んだ一次粒子の写し）、`fates.csv`（一次粒子の終わり方）、`captures.csv`（すべての中性子捕獲）、`capture_photons.csv`（捕獲光子）、`annihilation_photons.csv`（陽電子の消滅光子）、`deposits.csv`（槽への付与。時刻、由来、捕獲光子の track ID を持つ）、`flight_checks.csv`（飛行中の消滅の保存則の残差）と `conditions.json`。
`scripts/summarize_e07_ibd.py` が全表を検証して段階 1・段階 2 を集計し、`scripts/verify_e07_sqlite.py` が集計コードを通さずに SQLite で数え直す。
集計は、計画の事前の確認が一つでも通らないとき、また Cd-113 の存在比が天然でない輸送を読んだときに、出力を残さずに止まる。検算は、計画にある run がそろっていることを先に確かめる。
集計は段階 2 の観測と真値を `data/raw/e07-v1/` に書く。NAS（SMB）への小さなファイルの書き込みは遅いので、`--stage-dir` で SSD に書いてから SHA-256 を照合して移す。

追加の計算（`e07-cd113-v1`）では、`run_e07_transport.py --cd113-scale K` で Cd-113 の存在比を K 倍にし、増減した分を Cd-112 で埋める（`cowan_reines_ibd` の省略できる 5 番目の引数）。元素ごとの原子の数密度は天然の材料と同じにする。
倍率を与えたときは、標的の材料の記録 `target_material.json`（密度、電子の密度、原子番号ごとの原子の数密度、放射長、平均励起エネルギー、Cd の同位体の存在比など）も書く。倍率を与えないとき、出力は変わらない。
この計算は `cowan-reines-e07-cd113:11.4.3` のイメージで行い、既定の E05・E06・E10・E11・E12 と `e07-v1` の出力がバイト単位で一致することを先に確かめた。
`scripts/summarize_e07_cd113.py` が事前の確認と段階 1 を集計し、`scripts/verify_e07_sqlite.py` が SQLite で数え直す（バッチの計画にある run と段階だけを求め、`e07-cd113-v1` は段階 1 だけ）。条件は [追加の計算の計画](../docs/e07_cd113_substitution_plan.md)、結果とコマンドは [追加の計算の結果](../docs/e07_cd113_substitution_results.md#検算と再現) を参照。

## E06 の同位体ごとの登録をやめた確認

`run_e06_transport.py --target-composition natural` で、標的の Cd と Cl を天然組成の元素のまま登録する（既定は `isotopes`）。Geant4 11.4.3 の HP 捕獲の同位体選択の不具合を確かめるためだけのもので、正式試行には使わない。[E06 の結果の付録](../docs/e06_neutron_response_results.md#付録-同位体ごとの登録をやめた確認2026-12-21)

```sh
.venv/bin/python scripts/run_e06_transport.py 10601 10000 "$work_dir/natural-s10601" \
  --image cowan-reines-e11:11.4.3 --target-composition natural || exit 1
PYTHONPATH=scripts .venv/bin/python scripts/summarize_e06_natural.py "$work_dir/e06-natural-check.json" "$work_dir/natural-s10601" "$work_dir/e06"
```

## E09 を再現する（Python）

E09 は Geant4 を使わない。E04 と同じ生成器に相関背景を足し、相関背景なしの設定が保存済みの formal-v1 E04 とバイト単位で一致することを確かめてから、正式の 12 run を実行する。手順は [E09 の結果](../docs/e09_correlated_background_results.md#検算と再現) を参照。
