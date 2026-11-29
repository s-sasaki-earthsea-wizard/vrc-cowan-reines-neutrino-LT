# simulation/

- `pylogic/` — 遅延同時計測ロジック（Python）。prompt/delayed 信号を理想化したモデルで、
  実際のパルス波形や検出器形状は単純化している
- `geant4/` — 検出器応答シミュレーション（C++/CMake、Geant4）。ジオメトリ、光量、時間分解能など、
  `pylogic/` では省略した効果を再現する

両者の結果は `scripts/` 経由で `data/` に集約し、`slides-jp/` の図に使う。
