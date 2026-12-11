<p align="center">
  <a href="../../README.md">English</a> · <a href="zh-CN.md">简体中文</a> · <a href="ja.md">日本語</a> · <a href="de.md">Deutsch</a> · <a href="fr.md">Français</a> · <a href="es.md">Español</a> · <a href="pt-BR.md">Português</a> · <a href="pl.md">Polski</a> · <strong>Русский</strong>
</p>

# Strata

Strata объединяет оперативную и видеопамять домашних компьютеров для совместного запуска языковых моделей. Каждый компьютер загружает только назначенные ему слои.

## Быстрый старт

Установите Git, uv и Python 3.12 или 3.13 на Windows, Linux или macOS. Эти команды запустят демоверсию приложения без загрузки весов модели.

```sh
git clone https://github.com/TechByte-300/Strata.git
cd Strata
uv sync
uv run python run_swarm.py --mode demo --desktop
```

## Запуск модели

Закройте демоверсию и выполните команду в той же папке. При первом запуске Strata скачает модель с Hugging Face.

```sh
uv run python run_swarm.py --mode real --hf-model HuggingFaceTB/SmolLM2-135M-Instruct --dtype int8 --desktop
```

## Помощь

[Релизы](https://github.com/TechByte-300/Strata/releases/latest) · [Сообщить об ошибке](https://github.com/TechByte-300/Strata/issues/new) · [API](../../README.md#tools) · [Security](../../SECURITY.md) · [MIT](../../LICENSE)
