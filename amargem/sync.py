"""Preferências em comum com o Entrelinhas, em um arquivo que os dois leem e escrevem.

O contrato completo está em docs/integracao-entrelinhas.md. Nenhum aplicativo toca no banco do
outro, e só mudanças feitas pelo usuário deste lado são gravadas: é isso que evita o eco.
"""

import fcntl
import json
import logging
import math
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from gi.repository import Gio, GLib

from . import APP_ID, __version__, paths
from .atmosphere import ATMOSPHERES, SYSTEM, resolve
from .config import Config
from .linked import write_text
from .models import FONTS, MAX_FONT, MIN_FONT

log = logging.getLogger(__name__)
VERSION = 1
PEER_ID = "io.github.bitdevy.entrelinhas"
MAX_BYTES = 64 * 1024
MIN_SHARED_FONT, MAX_SHARED_FONT = 12, 40
# O editor usa um corpo maior, próprio para páginas inteiras.
FONT_SCALE = 0.75
CURSORS = ("block", "thin", "hidden")
PUBLISH_DELAY, SETTLE_DELAY, RETRY_DELAY = 150, 80, 1000
LOCK_ATTEMPTS, LOCK_INTERVAL = 20, 0.02

# Configuração do À Margem -> campo do arquivo.
FIELDS = {
    "theme": "theme", "default_font": "fontFamily", "default_font_size": "fontSize",
    "cursor": "cursor",
}


class SyncError(RuntimeError):
    """O arquivo não pôde ser atualizado; `reason` é "busy", "invalid", "newer" ou "io"."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _round(value: float) -> int:
    return math.floor(value + 0.5)


def valid_fields(values: dict[str, Any]) -> dict[str, Any]:
    """Só o que tem forma e valor conhecidos; um campo ruim não invalida os outros."""
    result: dict[str, Any] = {}
    for name, options in (("theme", ATMOSPHERES), ("fontFamily", FONTS), ("cursor", CURSORS)):
        if isinstance(values.get(name), str) and values[name] in options:
            result[name] = values[name]
    size = values.get("fontSize")
    if isinstance(size, int | float) and not isinstance(size, bool) and math.isfinite(size):
        result["fontSize"] = min(MAX_SHARED_FONT, max(MIN_SHARED_FONT, _round(size)))
    return result


def to_shared(config: Config, system_dark: bool) -> dict[str, Any]:
    size = _round(config["default_font_size"] / FONT_SCALE)
    return {
        "theme": resolve(config["theme"], system_dark),
        "fontFamily": config["default_font"],
        "fontSize": min(MAX_SHARED_FONT, max(MIN_SHARED_FONT, size)),
        "cursor": config["cursor"],
    }


def to_local(values: dict[str, Any]) -> dict[str, Any]:
    """Mudanças de configuração equivalentes aos campos válidos."""
    values = valid_fields(values)
    result: dict[str, Any] = {}
    if "theme" in values:
        result["theme"] = values["theme"]
    if "fontFamily" in values:
        result["default_font"] = values["fontFamily"]
    if "fontSize" in values:
        size = _round(values["fontSize"] * FONT_SCALE)
        result["default_font_size"] = min(MAX_FONT, max(MIN_FONT, size))
    if values.get("cursor") in ("block", "thin"):  # Uma nota não tem cursor invisível.
        result["cursor"] = values["cursor"]
    return result


def read(path: Path) -> tuple[str, dict[str, Any]]:
    """Estado do arquivo ("ok", "absent", "invalid" ou "newer") e seu conteúdo."""
    try:
        with path.open("rb") as file:
            content = file.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            return "invalid", {}
        document = json.loads(content.decode("utf-8-sig"))
    except FileNotFoundError:
        return "absent", {}
    except (OSError, ValueError, RecursionError):
        return "invalid", {}
    version = document.get("version") if isinstance(document, dict) else None
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        return "invalid", {}
    return ("newer", {}) if version > VERSION else ("ok", document)


class Sync:
    def __init__(self, config: Config, system_dark: Callable[[], bool] = lambda: False):
        self.config = config
        self.path = paths.sync_path()
        self.enabled = False
        self.problem = ""
        # O Entrelinhas se apresenta no arquivo quando passa a conhecer este contrato.
        self.peer = False
        self._system_dark = system_dark
        self._listeners: list[Callable[[], None]] = []
        self._unsent: set[str] = set()
        self._applying = False
        self._publish_source = self._settle_source = 0
        self._monitor: Gio.FileMonitor | None = None
        self._stop_config: Callable[[], None] | None = config.connect(self._setting_changed)

    def start(self, *, watch: bool = True) -> None:
        self.reload()
        if self.enabled:
            self._introduce()
        if watch or self.path.exists():
            self.watch()

    def close(self) -> None:
        if self._stop_config is None:
            return
        self._stop_config()
        self._stop_config = None
        if self._monitor:
            self._monitor.cancel()
            self._monitor = None
        if self._settle_source:
            GLib.source_remove(self._settle_source)
            self._settle_source = 0
        if self._unsent:
            self._publish()
        if self._publish_source:
            GLib.source_remove(self._publish_source)
            self._publish_source = 0

    def connect(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    # Leitura

    def watch(self) -> None:
        if self._monitor:
            return
        # Na pasta, e não no arquivo: a troca atômica cria um arquivo novo a cada gravação.
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._monitor = Gio.File.new_for_path(str(self.path.parent)).monitor_directory(
                Gio.FileMonitorFlags.WATCH_MOVES, None)
        except (OSError, GLib.Error):
            log.warning("Não foi possível observar a sincronização com o Entrelinhas.")
            return
        self._monitor.connect("changed", self._file_changed)
        self.reload()  # O que mudou antes de observar não gera aviso.

    def _file_changed(self, _monitor, file: Gio.File, other: Gio.File | None, _event) -> None:
        names = {item.get_basename() for item in (file, other) if item}
        if self.path.name in names and not self._settle_source:
            self._settle_source = GLib.timeout_add(SETTLE_DELAY, self._settled)

    def _settled(self) -> bool:
        self._settle_source = 0
        self.reload()
        return GLib.SOURCE_REMOVE

    def reload(self) -> None:
        state, document = read(self.path)
        before = (self.enabled, self.problem, self.peer)
        self.problem = state if state in ("invalid", "newer") else ""
        if state != "invalid":  # Ilegível por um instante não desliga o que estava ligado.
            self.enabled = document.get("syncEnabled") is True
            apps = document.get("apps")
            self.peer = isinstance(apps, dict) and isinstance(apps.get(PEER_ID), dict)
        if self.enabled and state == "ok":
            self._apply(document)
            if self._unsent:
                self._schedule(PUBLISH_DELAY)
        if before != (self.enabled, self.problem, self.peer):
            self._notify()

    def _apply(self, document: dict[str, Any]) -> None:
        """Traz só o que difere: um valor equivalente ao daqui não conta como mudança."""
        ours = to_shared(self.config, self._system_dark())
        incoming = {
            name: value for name, value in valid_fields(document).items()
            if value != ours[name] and name not in self._unsent
        }
        if incoming:
            self._applying = True
            try:
                self.config.update(to_local(incoming))
            finally:
                self._applying = False

    def _notify(self) -> None:
        for listener in tuple(self._listeners):
            listener()

    # Escrita

    def enable(self, imported: dict[str, Any] | None = None) -> None:
        """Liga nos dois lados. O que veio do Entrelinhas prevalece sobre o que havia aqui."""
        values = {**to_shared(self.config, self._system_dark()), **valid_fields(imported or {})}
        self._unsent.clear()
        self.watch()
        self._write({**values, "syncEnabled": True}, replace_invalid=True)
        self.reload()

    def disable(self) -> None:
        if not self.enabled:
            return
        self._unsent.clear()
        self._write({"syncEnabled": False}, replace_invalid=True)
        self.reload()

    def system_changed(self) -> None:
        """O GNOME alternou entre claro e escuro."""
        if self.config["theme"] == SYSTEM:
            self._setting_changed("theme")

    def _setting_changed(self, name: str) -> None:
        if name in FIELDS and self.enabled and not self._applying:
            self._unsent.add(FIELDS[name])
            self._schedule(PUBLISH_DELAY)

    def _schedule(self, delay: int) -> None:
        if self._publish_source:
            GLib.source_remove(self._publish_source)
        self._publish_source = GLib.timeout_add(delay, self._publish)

    def _publish(self) -> bool:
        self._publish_source = 0
        ours = to_shared(self.config, self._system_dark())
        try:
            self._write({name: ours[name] for name in self._unsent})
        except SyncError as error:
            # Com o arquivo ilegível, a próxima versão legível retoma o envio.
            if error.reason in ("busy", "io"):
                self._schedule(RETRY_DELAY)
        else:
            self._unsent.clear()
        return GLib.SOURCE_REMOVE

    def _introduce(self) -> None:
        try:
            self._write({})
        except SyncError:
            log.warning("Não foi possível atualizar a sincronização com o Entrelinhas.")

    def _write(self, changes: dict[str, Any], *, replace_invalid: bool = False) -> None:
        """Relê, altera só os campos pedidos e troca o arquivo, sem apagar o que não conhece."""
        try:
            with self._lock():
                state, document = read(self.path)
                if state == "newer" or (state == "invalid" and not replace_invalid):
                    raise SyncError(state)
                if state == "invalid":
                    os.replace(self.path, self.path.with_suffix(".json.invalido"))
                apps = document.get("apps")
                result = {
                    **document, "version": VERSION, **changes,
                    "apps": {**(apps if isinstance(apps, dict) else {}),
                             APP_ID: {"version": __version__, "protocol": VERSION}},
                }
                result.setdefault("syncEnabled", False)
                if result != document:
                    write_text(self.path, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        except OSError as error:
            raise SyncError("io") from error

    @contextmanager
    def _lock(self) -> Iterator[None]:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.path.with_name("sync.lock").open("a") as file:
            for attempt in range(LOCK_ATTEMPTS):
                try:
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if attempt + 1 == LOCK_ATTEMPTS:
                        raise SyncError("busy") from None
                    time.sleep(LOCK_INTERVAL)
            yield  # Fechar o arquivo solta a trava.
