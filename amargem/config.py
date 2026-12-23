"""Preferências globais, gravadas em JSON de forma atômica."""

import json
import logging
import os
import tempfile
from collections.abc import Callable
from typing import Any

from . import paths
from .atmosphere import THEMES
from .models import DISPLAY_MODES, FONTS, KINDS, MAX_FONT, MIN_FONT, MIN_OPACITY, STYLES
from .palette import normalize_color

log = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "settings_version": 2,
    "theme": "system",
    "close_behavior": "background",
    "default_kind": "text",
    "default_color": "#FFF0B8",
    "rotate_colors": False,
    "default_style": "atmosphere",
    "default_font": "sans",
    "default_font_size": 14,
    "cursor": "thin",
    "default_opacity": 1.0,
    "default_mode": "desktop",
    "animations": True,
    "blur": True,
    "snap_to_grid": False,
    "snap_to_notes": True,
    "grid_size": 20,
    "default_monitor": "",
    "new_note_workspace": "all",
    "notes_hidden": False,
    "layout": "grid",
    "sort": "updated",
    "onboarding_done": False,
    "sync_offered": False,
    "window_width": 1080,
    "window_height": 720,
}
CHOICES: dict[str, tuple[str, ...]] = {
    "theme": THEMES,
    "close_behavior": ("background", "quit"),
    "default_kind": KINDS,
    "default_style": STYLES,
    "default_font": FONTS,
    "default_mode": DISPLAY_MODES,
    "cursor": ("block", "thin"),
    "new_note_workspace": ("all", "current"),
    "layout": ("grid", "list"),
    "sort": ("updated", "created", "title", "color"),
}
RANGES: dict[str, tuple[float, float]] = {
    "default_font_size": (MIN_FONT, MAX_FONT),
    "default_opacity": (MIN_OPACITY, 1.0),
    "grid_size": (8, 80),
    "settings_version": (2, 2),
    "window_width": (360, 6000),
    "window_height": (300, 4000),
}


def _upgrade(stored: dict[str, Any]) -> dict[str, Any]:
    """Leva à Atmosfera quem usava o visual de fábrica da 0.1; escolhas próprias ficam como estão."""
    if "settings_version" in stored:
        return stored
    factory = {"default_style": "paper", "default_color": "#FFF0B8", "rotate_colors": False}
    untouched = all(stored.get(name, value) == value for name, value in factory.items())
    if untouched:
        return {name: value for name, value in stored.items() if name != "default_style"}
    # Sem estilo gravado, valia o Papel.
    return {"default_style": "paper", **stored}


def clean(name: str, value: Any) -> Any:
    default = DEFAULTS[name]
    if name in CHOICES:
        if value not in CHOICES[name]:
            raise ValueError(f"valor inválido para {name}")
        return value
    if name == "default_color":
        return normalize_color(value)
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError(f"{name} deve ser verdadeiro ou falso")
        return value
    if name in RANGES:
        low, high = RANGES[name]
        return type(default)(min(high, max(low, value)))
    if not isinstance(value, str):
        raise ValueError(f"{name} deve ser texto")
    return value


class Config:
    def __init__(self) -> None:
        self.path = paths.config_path()
        self.values = dict(DEFAULTS)
        self._listeners: list[Callable[[str], None]] = []
        self._load()

    def _load(self) -> None:
        try:
            stored = json.loads(self.path.read_text("utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            # Um arquivo danificado não impede a abertura; os padrões assumem.
            log.warning("Configurações ilegíveis; usando os valores padrão.")
            return
        if isinstance(stored, dict):
            self.values.update(_valid(_upgrade(stored)))

    def __getitem__(self, name: str) -> Any:
        return self.values[name]

    def __setitem__(self, name: str, value: Any) -> None:
        self.update({name: value})

    def update(self, changes: dict[str, Any]) -> None:
        cleaned = {name: clean(name, value) for name, value in changes.items()}
        changed = [name for name, value in cleaned.items() if self.values[name] != value]
        if not changed:
            return
        self.values.update(cleaned)
        self._save()
        for name in changed:
            for listener in tuple(self._listeners):
                listener(name)

    def replace(self, stored: dict[str, Any]) -> None:
        """Aplica preferências de um backup, ignorando chaves que não existem mais."""
        self.update({**DEFAULTS, **_valid(_upgrade(stored))})

    def connect(self, listener: Callable[[str], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".config-")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(self.values, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            os.unlink(temporary)
            raise


def _valid(stored: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for name, value in stored.items():
        if name in DEFAULTS:
            try:
                result[name] = clean(name, value)
            except (TypeError, ValueError):
                continue
    return result
