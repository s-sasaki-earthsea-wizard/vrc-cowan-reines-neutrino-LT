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
