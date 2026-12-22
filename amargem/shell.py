"""Estado e instalação da extensão do GNOME Shell."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

from gi.repository import Gio, GLib

from . import paths
from .i18n import _

UUID = "a-margem@davi-mascarenhas"
SHELL_NAME = "org.gnome.Shell.Extensions"
SHELL_PATH = "/org/gnome/Shell/Extensions"
ACTIVE_STATE = 1
SCHEMA = "org.gnome.shell.extensions.a-margem"

STATUS_LABELS = {
    "active": _("Ativa: as notas ficam sobre o papel de parede"),
    "starting": _("Ligada, aguardando resposta do GNOME Shell"),
    "disabled": _("Instalada, mas desligada"),
    "relogin": _("Instalada: saia da sessão e entre de novo para concluir"),
    "error": _("A extensão encontrou um erro no GNOME Shell"),
    "missing": _("Não instalada"),
    "unsupported": _("O GNOME Shell não está disponível nesta sessão"),
}


def bundled_extension() -> Path | None:
    root = Path(__file__).resolve().parent.parent
    for path in (root / "extension" / UUID, root / UUID):
        if (path / "metadata.json").is_file():
            return path
    return None


def installed_extension() -> Path | None:
    for directory in paths.data_dirs():
        path = directory / "gnome-shell" / "extensions" / UUID
        if (path / "metadata.json").is_file():
            return path
    return None


def extension_version(path: Path) -> str:
    try:
        return str(json.loads((path / "metadata.json").read_text("utf-8")).get("version-name", ""))
    except (OSError, ValueError):
        return ""


class ExtensionError(RuntimeError):
    pass


def install() -> Path:
    """Copia a extensão para o perfil do usuário. Chamado só por escolha explícita."""
    source = bundled_extension()
    compiler = shutil.which("glib-compile-schemas")
    if source is None:
        raise ExtensionError(_("Os arquivos da extensão não acompanham esta instalação."))
    destination = paths.data_home() / "gnome-shell" / "extensions" / UUID
    staging = destination.with_name(f".{UUID}.nova")
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(source, staging)
    if compiler:
        Gio.Subprocess.new(
            [compiler, str(staging / "schemas")], Gio.SubprocessFlags.STDERR_SILENCE
        ).wait_check()
    if not (staging / "schemas" / "gschemas.compiled").is_file():
        shutil.rmtree(staging)
        raise ExtensionError(_("Instale o pacote libglib2.0-bin para preparar a extensão."))
    shutil.rmtree(destination, ignore_errors=True)
    staging.rename(destination)
    return destination


def shortcut_settings() -> Gio.Settings | None:
    """Atalhos globais pertencem à extensão, a única que pode registrá-los no Wayland."""
    path = installed_extension()
    if path is None or not (path / "schemas" / "gschemas.compiled").is_file():
        return None
    parent = Gio.SettingsSchemaSource.get_default()
    source = Gio.SettingsSchemaSource.new_from_directory(str(path / "schemas"), parent, False)
    schema = source.lookup(SCHEMA, False)
    return Gio.Settings.new_full(schema, None, None) if schema else None


class ExtensionManager:
    """Conversa com o GNOME Shell sem bloquear a interface."""

    def __init__(self, connection: Gio.DBusConnection | None):
        self.connection = connection

    def _call(self, method: str, parameters: GLib.Variant, done: Callable) -> None:
        if self.connection is None:
            done(None)
            return

        def finished(connection, result):
            try:
                done(connection.call_finish(result))
            except GLib.Error:
                done(None)

        self.connection.call(
            SHELL_NAME, SHELL_PATH, SHELL_NAME, method, parameters, None,
            Gio.DBusCallFlags.NO_AUTO_START, 3000, None, finished,
        )

    def status(self, registered: bool, done: Callable[[str], None]) -> None:
        if registered:
            done("active")
            return

        def answered(reply: GLib.Variant | None) -> None:
            if reply is None:
                done("unsupported")
                return
            info = reply.unpack()[0]
            installed = installed_extension() is not None
            if not info:
                done("relogin" if installed else "missing")
            elif info.get("error"):
                done("error")
            elif info.get("state") == ACTIVE_STATE:
                done("starting")
            else:
                done("disabled")

        self._call("GetExtensionInfo", GLib.Variant("(s)", (UUID,)), answered)

    def enable(self, done: Callable[[bool], None]) -> None:
        self._call(
            "EnableExtension",
            GLib.Variant("(s)", (UUID,)),
            lambda reply: done(bool(reply and reply.unpack()[0])),
        )
