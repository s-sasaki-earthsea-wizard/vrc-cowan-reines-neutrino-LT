# ADR-0004: Python・スライド・Geant4 の実行環境を分離する

- 日付: 2026-12-02
- ステータス: Proposed（環境調査結果をレビューする）
- 対応: [M0-04 / Issue #4](https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT/issues/4)
- 関連: [ADR-0001](0001-implementation-and-experiment-plan.md)
- 調査の正本: [開発環境調査](../development_environment.md)

## 背景

初期の Python／Node／Geant4 設定は仮のものだった。Apple Silicon での実行に向け、既存設定のスモークテストを行った結果、通常の uv sync では workspace member の import ができず、Node 26 で既存 Gulp が起動しないことを確認した。一方、全 workspace の同期と Node 24 での HTTP 配信、Linux ARM64 コンテナの動作に成功した。

## 提案する決定

1. Python 3.12 を維持し、M1-01 で workspace の依存関係・ロック・テストを整備する。M1 の進行を Geant4 ビルドでブロックしない。
2. 検証済み Node 24.23.0 を mise に設定し、スライド用ロックファイルを利用する。Node 18 は EOL、Node 26 の現行依存関係との非互換を確認した。
3. Geant4 はホストに直接導入せず、Ubuntu 24.04/Linux arm64 の headless コンテナを第一候補にする。Geant4 11.4.3 を候補とし、採用版・データセット・ベースイメージ digest は M3-01 のビルド結果に基づき固定する。
4. 環境確認・資料調査・実際のビルドを区別し、M3-01/02 で最小のバッチ実行まで確認する。共通データ契約 v1 の境界は変更しない。

## 選択肢とトレードオフ

- ホスト直接構築: macOS ARM も選択肢だが、他環境との再現性を保つためコンテナを優先。
- x86_64 エミュレーション: ARM64 ビルドに問題がある場合のみ調査対象とし、性能・実行条件の差を記録。
- 最新 Node 追従: 既存スライド依存関係との互換を優先し、検証済み LTS を選ぶ。
- Geant4 を先に完全構築: 初期の計算待ちで M1/M2 が停滞するため採用しない。

詳細な検証コマンド、出典、未検証項目は調査の正本を参照。

## 追記（2026-12-06）

提案 2 のうち「スライド用ロックファイルを利用する」は、M2-05 でスライドを lt-slide-template の現行の構成（ビルド済みの reveal.js 5.2.1 を同梱、preview は Python 3 の `http.server`）へ載せ替えたため、当てはまらなくなった。Node.js は PDF 書き出しの decktape にだけ使う。経緯と検証結果は[開発環境調査 §7](../development_environment.md#7-m2-05-スライド環境の置き換え)を参照。この追記は事実の記録で、本 ADR のステータスは変更していない。
