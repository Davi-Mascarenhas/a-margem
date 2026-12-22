"""Notas ligadas a arquivos de texto do usuário, observados com Gio.FileMonitor."""

import logging
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

from gi.repository import Gio, GLib

from .i18n import _

log = logging.getLogger(__name__)
TEXT_SUFFIXES = (".md", ".markdown", ".txt")
MAX_BYTES = 1024 * 1024


def read_text(path: Path) -> str:
    if path.suffix.lower() not in TEXT_SUFFIXES:
        raise ValueError(_("Escolha um arquivo .md, .markdown ou .txt."))
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(_("O arquivo passa de 1 MB, grande demais para uma nota."))
    try:
        return path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError as error:
        raise ValueError(_("O arquivo não está em UTF-8.")) from error


def write_text(path: Path, text: str) -> None:
    """Substitui o arquivo de forma atômica, preservando permissões e atalhos."""
    path = path.resolve()
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


class LinkedFiles:
    def __init__(self, changed: Callable[[str], None]):
        self.changed = changed
        self._monitors: dict[str, Gio.FileMonitor] = {}
        self._sources: dict[str, int] = {}

    def watch(self, note_id: str, path: str) -> None:
        self.forget(note_id)
        try:
            monitor = Gio.File.new_for_path(path).monitor_file(
                Gio.FileMonitorFlags.WATCH_MOVES, None
            )
        except GLib.Error:
            log.warning("Não foi possível observar um arquivo vinculado.")
            return
        monitor.connect("changed", self._on_changed, note_id)
        self._monitors[note_id] = monitor

    def _on_changed(self, _monitor, _file, _other, _event, note_id: str) -> None:
        # Editores gravam em várias etapas; a leitura espera o arquivo assentar.
        if source := self._sources.pop(note_id, 0):
            GLib.source_remove(source)
        self._sources[note_id] = GLib.timeout_add(150, self._settled, note_id)

    def _settled(self, note_id: str) -> bool:
        self._sources.pop(note_id, None)
        self.changed(note_id)
        return GLib.SOURCE_REMOVE

    def write(self, note_id: str, path: str, expected: str, text: str) -> bool:
        """Grava a nota no arquivo, exceto se ele mudou fora do À Margem."""
        target = Path(path)
        try:
            if read_text(target) != expected:
                return False
            if b"\r\n" in target.read_bytes():
                text = text.replace("\n", "\r\n")
            write_text(target, text)
        except (OSError, ValueError):
            log.warning("Não foi possível gravar um arquivo vinculado.")
            return False
        self.watch(note_id, path)
        return True

    def forget(self, note_id: str) -> None:
        if monitor := self._monitors.pop(note_id, None):
            monitor.cancel()
        if source := self._sources.pop(note_id, 0):
            GLib.source_remove(source)

    def clear(self) -> None:
        for note_id in list(self._monitors):
            self.forget(note_id)
