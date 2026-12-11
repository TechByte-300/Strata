<p align="center">
  <a href="../../README.md">English</a> · <a href="zh-CN.md">简体中文</a> · <strong>日本語</strong> · <a href="de.md">Deutsch</a> · <a href="fr.md">Français</a> · <a href="es.md">Español</a> · <a href="pt-BR.md">Português</a> · <a href="pl.md">Polski</a> · <a href="ru.md">Русский</a>
</p>

# Strata

Strata は家庭用 PC のメモリとビデオメモリを共有し、複数のマシンで言語モデルを実行します。各ノードは担当する層だけを読み込みます。

## クイックスタート

Windows、Linux、macOS で Git、uv、Python 3.12 または 3.13 を用意します。次のコマンドでモデルの重みをダウンロードせずにデモを起動できます。

```sh
git clone https://github.com/TechByte-300/Strata.git
cd Strata
uv sync
uv run python run_swarm.py --mode demo --desktop
```

## 実際のモデルを使う

デモを終了し、同じディレクトリで次のコマンドを実行します。初回は Hugging Face からモデルをダウンロードします。

```sh
uv run python run_swarm.py --mode real --hf-model HuggingFaceTB/SmolLM2-135M-Instruct --dtype int8 --desktop
```

## ヘルプ

[リリース](https://github.com/TechByte-300/Strata/releases/latest) · [問題を報告](https://github.com/TechByte-300/Strata/issues/new) · [API](../../README.md#tools) · [Security](../../SECURITY.md) · [MIT](../../LICENSE)
