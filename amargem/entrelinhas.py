"""Integração opcional com o Entrelinhas, sem alterar nada que pertença a ele."""

import json
import logging
import os
import shlex
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gi.repository import Gio, GLib

from . import paths
from .exchange import as_document
from .models import MAX_FONT, MIN_FONT, Note

log = logging.getLogger(__name__)
IDENTIFIER = "io.github.bitdevy.entrelinhas"
WEBSITE = "https://github.com/Davi-Mascarenhas/entrelinhas"
DESKTOP_FILE = "entrelinhas.desktop"

# Tema do Entrelinhas -> cor e tema correspondentes no À Margem.
THEMES = {
    "light": ("light", "#FAFAFA"),
    "dark": ("dark", "#27292D"),
    "sepia": ("dark", "#29251F"),
    "carmine": ("dark", "#302126"),
    "pride": ("dark", "#2B2533"),
    "tide": ("light", "#D7E5F2"),
}


@dataclass(frozen=True)
class Installation:
    executable: Path
    origin: str


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _from_desktop_file(path: Path) -> Path | None:
    entry = GLib.KeyFile()
    try:
        entry.load_from_file(str(path), GLib.KeyFileFlags.NONE)
        command = shlex.split(entry.get_string("Desktop Entry", "Exec"))
    except (GLib.Error, ValueError):
        return None
    if not command:
        return None
    found = Path(command[0]) if "/" in command[0] else shutil.which(command[0])
    return Path(found) if found and _executable(Path(found)) else None


def detect() -> Installation | None:
    """Procura um executável real; um atalho órfão não conta como instalação."""
    local = paths.data_home() / "entrelinhas" / "bin" / "entrelinhas"
    if _executable(local):
        return Installation(local, "local")
    if found := shutil.which("entrelinhas"):
        return Installation(Path(found), "path")
    for directory in paths.data_dirs():
        if found := _from_desktop_file(directory / "applications" / DESKTOP_FILE):
            return Installation(found, "desktop")
    return None


def open_file(path: Path, installation: Installation | None = None) -> bool:
    installation = installation or detect()
    if installation is None:
        return False
    try:
        Gio.Subprocess.new([str(installation.executable), str(path)], Gio.SubprocessFlags.NONE)
    except GLib.Error:
        log.warning("Não foi possível iniciar o Entrelinhas.")
        return False
    return True


def continue_writing(notebook: Any, note: Note) -> Path:
    """Dá à nota um arquivo próprio e vinculado, para o texto continuar nos dois lados."""
    if note.linked_path and Path(note.linked_path).is_file():
        return Path(note.linked_path)
    path = as_document(note, paths.documents_dir())
    # O documento já contém o título; a nota passa a espelhar o arquivo inteiro.
    kind = "markdown" if note.kind != "text" else "text"
    if note.kind in ("text", "markdown", "code"):
        notebook.update(note.id, kind=kind, body=path.read_text("utf-8"), linked_path=str(path))
    return path


def database_path() -> Path:
    return paths.data_home() / IDENTIFIER / "library.sqlite3"


def visual_preferences() -> dict[str, Any] | None:
    """Lê do Entrelinhas só aparência; documentos e projetos nunca são consultados."""
    path = database_path()
    if not path.is_file():
        return None
    try:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=1)
        try:
            row = connection.execute(
                "SELECT value FROM preferences WHERE key = 'settings'"
            ).fetchone()
        finally:
            connection.close()
        stored = json.loads(row[0]) if row else None
    except (sqlite3.Error, ValueError):
        return None
    if not isinstance(stored, dict):
        return None
    result: dict[str, Any] = {}
    if stored.get("theme") in THEMES:
        result["theme"], result["default_color"] = THEMES[stored["theme"]]
    if stored.get("fontFamily") in ("serif", "sans", "mono"):
        result["default_font"] = stored["fontFamily"]
    size = stored.get("fontSize")
    if isinstance(size, int | float) and not isinstance(size, bool):
        # O editor usa um corpo maior, próprio para páginas inteiras.
        result["default_font_size"] = min(MAX_FONT, max(MIN_FONT, round(size * 0.75)))
    return result or None
