<p align="center">
  <a href="../../README.md">English</a> · <a href="zh-CN.md">简体中文</a> · <a href="ja.md">日本語</a> · <a href="de.md">Deutsch</a> · <a href="fr.md">Français</a> · <a href="es.md">Español</a> · <strong>Português</strong> · <a href="pl.md">Polski</a> · <a href="ru.md">Русский</a>
</p>

# Strata

O Strata combina a memória RAM e a memória de vídeo de computadores domésticos para executar modelos de linguagem. Cada máquina carrega apenas as camadas que lhe foram atribuídas.

## Início rápido

Instale o Git, o uv e o Python 3.12 ou 3.13 no Windows, Linux ou macOS. A demonstração abre o aplicativo sem baixar os pesos do modelo.

```sh
git clone https://github.com/TechByte-300/Strata.git
cd Strata
uv sync
uv run python run_swarm.py --mode demo --desktop
```

## Executar um modelo

Feche a demonstração e execute o comando abaixo na mesma pasta. Na primeira execução, o Strata baixa o modelo do Hugging Face.

```sh
uv run python run_swarm.py --mode real --hf-model HuggingFaceTB/SmolLM2-135M-Instruct --dtype int8 --desktop
```

## Ajuda

[Versões](https://github.com/TechByte-300/Strata/releases/latest) · [Relatar um problema](https://github.com/TechByte-300/Strata/issues/new) · [API](../../README.md#tools) · [Security](../../SECURITY.md) · [MIT](../../LICENSE)
