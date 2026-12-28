# Zenodo で公開するデータセット

E01〜E12 の生データと集計を [Zenodo](https://zenodo.org/) で公開したときの設定と文書。
梱包と送信には [zenodo-dataset-publisher](https://github.com/s-sasaki-earthsea-wizard/zenodo-dataset-publisher) を使う（`uvx` が取得するので、導入は要らない）。

**状況: 版 1.0.0 を公開済み。[doi:10.5281/zenodo.25713612](https://doi.org/10.5281/zenodo.25713612)**

```mermaid
flowchart LR
  R[(生データ<br>data/raw)] --> P[make zenodo-package]
  S[data/results] --> P
  C[zenodo/cowan-reines-v1/<br>設定と文書] --> P
  P --> V[make zenodo-verify]
  V --> D[sandbox の下書き]
  D --> D2[本番の下書き]
  D2 -->|人が確認| U[公開: DOI]
```

| ファイル | 中身 |
| --- | --- |
| [`dataset.toml`](cowan-reines-v1/dataset.toml) | どのファイルをどのアーカイブに入れるか、公開してはいけない文字列の検査 |
| [`README.md`](cowan-reines-v1/README.md) | レコードに付ける README（英語）。条件、ファイル、列、限界、ライセンス |
| [`metadata.json`](cowan-reines-v1/metadata.json)、[`description.html`](cowan-reines-v1/description.html) | レコードの題名、作者、関連する DOI と、説明文 |
| [`run-info.json`](cowan-reines-v1/run-info.json) | 実行日、ソフトウェアの版、イメージ ID。`PROVENANCE.json` に写される |

## 手順

```bash
make zenodo-list                     # アーカイブごとのファイル数
make zenodo-package                  # 梱包。中断したら ZENODO_ARGS=--resume で続ける
make zenodo-verify                   # 読み戻して、すべての SHA-256 を確かめる
make zenodo-draft                    # sandbox に下書きを作る
make zenodo-status
make zenodo-draft ZENODO_ENV=production
make zenodo-publish ZENODO_ENV=production CONFIRM=<下書きの ID> SUMS_SHA256=<SHA256SUMS の sha256>
```

- **公開すると DOI が登録され、取り消せない。** 先に下書きをブラウザで確認する。
- 文書をコミットしてから梱包する。コミットしていないと、ツールが止める。
- `data/raw` の中がネットワークの共有への symlink になっているときは、`ZENODO_RAW=<共有側の data/raw>` を付ける。入力の中の symlink で梱包が止まるため。
- トークンはリポジトリに置かない。置き場所は[ツールの README](https://github.com/s-sasaki-earthsea-wizard/zenodo-dataset-publisher#token) を参照。

## ライセンス

| 対象 | 条件 |
| --- | --- |
| データ、集計、レコードの文書 | CC BY 4.0 |
| アーカイブに入っているソースコード | Apache License 2.0 またはそれ以降の版 |
| `G4DatasetDefinitions.cmake`（Geant4 の配布物） | Geant4 Software License。条文と謝辞を、レコードの README に載せた |

## 版 1.0.0 の公開の記録

- [x] sandbox の下書きを作り、ブラウザで表示を確かめる
- [x] タグ `dataset-v1.0.0` を付け、そのコミットで梱包し直す（`--resume`）
- [x] 本番の下書きを梱包および sandbox の下書きと照合して公開する
- [x] DOI を、ルートの README とこのページに書く
