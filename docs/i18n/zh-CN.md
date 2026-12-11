<p align="center">
  <a href="../../README.md">English</a> · <strong>简体中文</strong> · <a href="ja.md">日本語</a> · <a href="de.md">Deutsch</a> · <a href="fr.md">Français</a> · <a href="es.md">Español</a> · <a href="pt-BR.md">Português</a> · <a href="pl.md">Polski</a> · <a href="ru.md">Русский</a>
</p>

# Strata

Strata 将多台家用电脑的内存和显存汇集起来，共同运行语言模型。每个节点只加载分配给自己的模型层。

## 快速开始

在 Windows、Linux 或 macOS 上安装 Git、uv 和 Python 3.12 或 3.13。以下命令会启动桌面演示，无需下载模型权重。

```sh
git clone https://github.com/TechByte-300/Strata.git
cd Strata
uv sync
uv run python run_swarm.py --mode demo --desktop
```

## 运行真实模型

关闭演示后，在同一目录下运行以下命令。首次启动会从 Hugging Face 下载模型。

```sh
uv run python run_swarm.py --mode real --hf-model HuggingFaceTB/SmolLM2-135M-Instruct --dtype int8 --desktop
```

## 帮助

[版本下载](https://github.com/TechByte-300/Strata/releases/latest) · [报告问题](https://github.com/TechByte-300/Strata/issues/new) · [API](../../README.md#tools) · [Security](../../SECURITY.md) · [MIT](../../LICENSE)
