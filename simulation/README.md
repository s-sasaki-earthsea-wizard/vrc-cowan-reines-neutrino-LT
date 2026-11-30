# simulation/

- `pylogic/` — 遅延同時計測ロジック（Python）。prompt/delayed 信号を理想化したモデルで、
  実際のパルス波形や検出器形状は単純化している
- `geant4/` — 検出器応答シミュレーション（C++/CMake、Geant4）。ジオメトリ、光量、時間分解能など、
  `pylogic/` では省略した効果を再現する

両者の観測ヒットは [共通データ契約（M0-03）](../docs/data_format.md) に従って同じ選別処理に渡す。生データ・真値は `data/raw/`（Git 管理外）、集計・実行条件は `data/results/` に保存し、`scripts/` 経由で `slides-jp/` の図に使う。
