<p align="center">
  <a href="../../README.md">English</a> · <a href="zh-CN.md">简体中文</a> · <a href="ja.md">日本語</a> · <a href="de.md">Deutsch</a> · <a href="fr.md">Français</a> · <strong>Español</strong> · <a href="pt-BR.md">Português</a> · <a href="pl.md">Polski</a> · <a href="ru.md">Русский</a>
</p>

# Strata

Strata combina la RAM y la memoria de vídeo de varios ordenadores domésticos para ejecutar modelos de lenguaje. Cada equipo carga solo las capas asignadas.

## Inicio rápido

Instala Git, uv y Python 3.12 o 3.13 en Windows, Linux o macOS. La demo abre la aplicación de escritorio sin descargar los pesos del modelo.

```sh
git clone https://github.com/TechByte-300/Strata.git
cd Strata
uv sync
uv run python run_swarm.py --mode demo --desktop
```

## Ejecutar un modelo

Cierra la demo y ejecuta este comando en la misma carpeta. La primera vez, Strata descarga el modelo de Hugging Face.

```sh
uv run python run_swarm.py --mode real --hf-model HuggingFaceTB/SmolLM2-135M-Instruct --dtype int8 --desktop
```

## Ayuda

[Versiones](https://github.com/TechByte-300/Strata/releases/latest) · [Informar de un problema](https://github.com/TechByte-300/Strata/issues/new) · [API](../../README.md#tools) · [Security](../../SECURITY.md) · [MIT](../../LICENSE)
