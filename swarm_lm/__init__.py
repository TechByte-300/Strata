"""SwarmLM / Strata: P2P distributed neural network inference."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version as _pkg_version

_FALLBACK_VERSION = "1.0.13"

try:
    __version__ = _pkg_version("strata")
except PackageNotFoundError:
    __version__ = _FALLBACK_VERSION
