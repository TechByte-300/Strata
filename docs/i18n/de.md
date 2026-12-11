<p align="center">
  <a href="../../README.md">English</a> · <a href="zh-CN.md">简体中文</a> · <a href="ja.md">日本語</a> · <strong>Deutsch</strong> · <a href="fr.md">Français</a> · <a href="es.md">Español</a> · <a href="pt-BR.md">Português</a> · <a href="pl.md">Polski</a> · <a href="ru.md">Русский</a>
</p>

# Strata

Strata bündelt Arbeits- und Grafikspeicher mehrerer Heimcomputer, um Sprachmodelle gemeinsam auszuführen. Jeder Rechner lädt nur die ihm zugewiesenen Schichten.

## Schnellstart

Installiere Git, uv und Python 3.12 oder 3.13 unter Windows, Linux oder macOS. Die Desktop-Demo lädt keine Modellgewichte herunter.

```sh
git clone https://github.com/TechByte-300/Strata.git
cd Strata
uv sync
uv run python run_swarm.py --mode demo --desktop
```

## Ein Modell ausführen

Schließe die Demo und führe diesen Befehl im selben Verzeichnis aus. Beim ersten Start lädt Strata das Modell von Hugging Face herunter.

```sh
uv run python run_swarm.py --mode real --hf-model HuggingFaceTB/SmolLM2-135M-Instruct --dtype int8 --desktop
```

## Hilfe

[Versionen](https://github.com/TechByte-300/Strata/releases/latest) · [Fehler melden](https://github.com/TechByte-300/Strata/issues/new) · [API](../../README.md#tools) · [Security](../../SECURITY.md) · [MIT](../../LICENSE)
