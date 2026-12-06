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
