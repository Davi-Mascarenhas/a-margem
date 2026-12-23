"""Integração opcional com o Entrelinhas, sem alterar nada que pertença a ele."""

import json
import logging
import os
import shlex
import shutil
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gi.repository import Gio, GLib

from . import paths
from .exchange import as_document
from .models import Note
from .sync import PEER_ID, valid_fields

log = logging.getLogger(__name__)
WEBSITE = "https://github.com/Davi-Mascarenhas/entrelinhas"
DESKTOP_FILE = "entrelinhas.desktop"

# A primeira abertura do WebKit pode demorar; com a janela pronta, a resposta é imediata.
CONFIRMATION_INTERVAL = 150
START_TIMEOUT, HANDOVER_TIMEOUT = 25.0, 5.0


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
    return paths.data_home() / PEER_ID / "library.sqlite3"


def _query(statement: str, *values: str) -> list[Any] | None:
    """Consulta o banco do Entrelinhas em modo somente leitura; None se não for possível."""
    path = database_path()
    if not path.is_file():
        return None
    try:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=1)
        try:
            return connection.execute(statement, values).fetchall()
        finally:
            connection.close()
    except sqlite3.Error:
        return None


def visual_preferences() -> dict[str, Any]:
    """Aparência usada no Entrelinhas, nos campos em comum; textos e projetos não são lidos."""
    rows = _query("SELECT value FROM preferences WHERE key = 'settings'")
    try:
        stored = json.loads(rows[0][0]) if rows else None
    except (TypeError, ValueError):
        return {}
    return valid_fields(stored) if isinstance(stored, dict) else {}


def _opened_at(path: Path) -> int | None:
    """Quando o Entrelinhas leu este documento pela última vez: 0 se nunca, None se ilegível."""
    rows = _query("SELECT updated_at FROM documents WHERE path = ?", str(path))
    return None if rows is None else int(rows[0][0]) if rows else 0


def handoff_document(note: Note) -> Path:
    """Arquivo com o conteúdo atual da nota, que continua como está no À Margem."""
    if note.linked_path and Path(note.linked_path).is_file():
        return Path(note.linked_path)
    path = as_document(note, paths.documents_dir())
    content = path.read_bytes()
    # Um envio repetido reabre o mesmo documento; se ele foi editado lá, nasce outro.
    for known in sorted(path.parent.glob("*.md")):
        if known != path and known.stat().st_size == len(content) and known.read_bytes() == content:
            path.unlink()
            return known
    return path


class Delivery:
    """Abre um documento e só confirma depois que o Entrelinhas realmente o recebeu.

    `finished` recebe "opened", "unconfirmed" (abriu, mas não confirmou a leitura) ou "failed".
    """

    def __init__(self, path: Path, finished: Callable[[str], None],
                 installation: Installation | None = None):
        self._path = path.resolve()
        self._finished = finished
        self._known = _opened_at(self._path)
        self._started = time.time()
        self._deadline = time.monotonic() + START_TIMEOUT
        self._handed_over = False
        self._source = GLib.timeout_add(CONFIRMATION_INTERVAL, self._check)
        installation = installation or detect()
        try:
            process = installation and Gio.Subprocess.new(
                [str(installation.executable), str(self._path)], Gio.SubprocessFlags.NONE)
        except GLib.Error:
            log.warning("Não foi possível iniciar o Entrelinhas.")
            process = None
        if process:
            process.wait_async(None, self._exited)
        else:
            GLib.idle_add(self._finish, "failed")

    def _exited(self, process: Gio.Subprocess, result: Gio.AsyncResult) -> None:
        if not self._source:
            return
        process.wait_finish(result)
        if not process.get_successful():
            self._finish("failed")
            return
        # Terminou sem erro: outra janela já estava aberta e aceitou o pedido.
        self._handed_over = True
        self._deadline = time.monotonic() + HANDOVER_TIMEOUT
        self._check()

    def _check(self) -> bool:
        if not self._source:
            return GLib.SOURCE_REMOVE
        opened = _opened_at(self._path)
        # O documento já aberto em uma guia só ganha foco, sem ser lido de novo.
        focused = self._handed_over and (self._known or opened is None)
        if focused or (opened and opened >= int(self._started)):
            return self._finish("opened")
        if time.monotonic() > self._deadline:
            return self._finish("unconfirmed")
        return GLib.SOURCE_CONTINUE

    def _finish(self, outcome: str) -> bool:
        if self._source:
            source, self._source = self._source, 0
            GLib.source_remove(source)
            self._finished(outcome)
        return GLib.SOURCE_REMOVE
