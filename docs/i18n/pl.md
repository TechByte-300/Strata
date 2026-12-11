<p align="center">
  <a href="../../README.md">English</a> · <a href="zh-CN.md">简体中文</a> · <a href="ja.md">日本語</a> · <a href="de.md">Deutsch</a> · <a href="fr.md">Français</a> · <a href="es.md">Español</a> · <a href="pt-BR.md">Português</a> · <strong>Polski</strong> · <a href="ru.md">Русский</a>
</p>

# Strata

Strata łączy pamięć RAM i pamięć kart graficznych domowych komputerów, aby wspólnie uruchamiać modele językowe. Każdy komputer wczytuje tylko przypisane mu warstwy.

## Szybki start

Zainstaluj Git, uv oraz Python 3.12 lub 3.13 w systemie Windows, Linux lub macOS. Wersja demonstracyjna uruchamia aplikację bez pobierania wag modelu.

```sh
git clone https://github.com/TechByte-300/Strata.git
cd Strata
uv sync
uv run python run_swarm.py --mode demo --desktop
```

## Uruchamianie modelu

Zamknij demonstrację i wykonaj poniższe polecenie w tym samym katalogu. Przy pierwszym uruchomieniu Strata pobierze model z Hugging Face.

```sh
uv run python run_swarm.py --mode real --hf-model HuggingFaceTB/SmolLM2-135M-Instruct --dtype int8 --desktop
```

## Pomoc

[Wydania](https://github.com/TechByte-300/Strata/releases/latest) · [Zgłoś problem](https://github.com/TechByte-300/Strata/issues/new) · [API](../../README.md#tools) · [Security](../../SECURITY.md) · [MIT](../../LICENSE)
