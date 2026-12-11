<p align="center">
  <a href="../../README.md">English</a> · <a href="zh-CN.md">简体中文</a> · <a href="ja.md">日本語</a> · <a href="de.md">Deutsch</a> · <strong>Français</strong> · <a href="es.md">Español</a> · <a href="pt-BR.md">Português</a> · <a href="pl.md">Polski</a> · <a href="ru.md">Русский</a>
</p>

# Strata

Strata met en commun la mémoire vive et la mémoire vidéo de plusieurs ordinateurs pour exécuter un modèle de langage. Chaque machine charge uniquement les couches qui lui sont attribuées.

## Démarrage rapide

Installez Git, uv et Python 3.12 ou 3.13 sous Windows, Linux ou macOS. La démo ouvre l’application sans télécharger les poids du modèle.

```sh
git clone https://github.com/TechByte-300/Strata.git
cd Strata
uv sync
uv run python run_swarm.py --mode demo --desktop
```

## Exécuter un modèle

Fermez la démo et exécutez cette commande dans le même dossier. Au premier lancement, Strata télécharge le modèle depuis Hugging Face.

```sh
uv run python run_swarm.py --mode real --hf-model HuggingFaceTB/SmolLM2-135M-Instruct --dtype int8 --desktop
```

## Aide

[Versions](https://github.com/TechByte-300/Strata/releases/latest) · [Signaler un problème](https://github.com/TechByte-300/Strata/issues/new) · [API](../../README.md#tools) · [Security](../../SECURITY.md) · [MIT](../../LICENSE)
