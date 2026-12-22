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
    system = [
        directory / "gnome-shell" / "extensions" / UUID
        for directory in paths.data_dirs() if directory != paths.data_home()
    ]
    for path in (root / "extension" / UUID, *system):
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


def needs_update() -> bool:
    """A cópia no perfil do usuário não acompanha sozinha as novas versões do aplicativo."""
    installed, bundled = installed_extension(), bundled_extension()
    if installed is None or bundled is None or paths.data_home() not in installed.parents:
        return False
    return extension_version(installed) != extension_version(bundled)


def _shell_settings() -> Gio.Settings | None:
    source = Gio.SettingsSchemaSource.get_default()
    if source is None or source.lookup("org.gnome.shell", True) is None:
        return None
    return Gio.Settings.new("org.gnome.shell")


def enabled_on_login() -> bool:
    settings = _shell_settings()
    return settings is not None and UUID in settings.get_strv("enabled-extensions")


def enable_on_login() -> None:
    """O GNOME Shell no Wayland só enxerga extensões novas depois de uma nova sessão."""
    settings = _shell_settings()
    if settings is None:
        return
    enabled = settings.get_strv("enabled-extensions")
    if UUID not in enabled:
        settings.set_strv("enabled-extensions", [*enabled, UUID])


CONFLICT_SCHEMAS = (
    "org.gnome.desktop.wm.keybindings", "org.gnome.shell.keybindings",
    "org.gnome.mutter.keybindings", "org.gnome.mutter.wayland.keybindings",
    "org.gnome.settings-daemon.plugins.media-keys",
)


def shortcut_in_use(accelerator: str, normalize: Callable[[str], object]) -> str:
    """Nome da ação do GNOME que já usa a combinação, ou vazio."""
    source = Gio.SettingsSchemaSource.get_default()
    wanted = normalize(accelerator)
    for name in CONFLICT_SCHEMAS:
        schema = source.lookup(name, True) if source else None
        if schema is None:
            continue
        settings = Gio.Settings.new(name)
        for key in schema.list_keys():
            value = settings.get_value(key)
            if value.get_type_string() != "as":
                continue
            if any(item and normalize(item) == wanted for item in value.unpack()):
                return schema.get_key(key).get_summary() or key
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


class ScreenLock:
    """Acompanha o bloqueio da tela, durante o qual o GNOME Shell desliga as extensões."""

    # org.gnome.ScreenSaver é um intermediário iniciado sob demanda; este nome é do próprio Shell.
    NAME = "org.gnome.Shell.ScreenShield"
    INTERFACE, PATH = "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver"

    def __init__(self, connection: Gio.DBusConnection | None, changed: Callable[[], None]):
        self.active = False
        self._changed = changed
        if connection is None:
            return
        connection.signal_subscribe(
            self.NAME, self.INTERFACE, "ActiveChanged", self.PATH, None, Gio.DBusSignalFlags.NONE,
            lambda *args: self._set(args[5].unpack()[0]),
        )
        Gio.bus_watch_name_on_connection(
            connection, self.NAME, Gio.BusNameWatcherFlags.NONE,
            lambda *_args: self._ask(connection), lambda *_args: self._set(False),
        )

    def _ask(self, connection: Gio.DBusConnection) -> None:
        def answered(_connection: Gio.DBusConnection, result: Gio.AsyncResult) -> None:
            try:
                self._set(connection.call_finish(result).unpack()[0])
            except GLib.Error:
                self._set(False)

        connection.call(
            self.NAME, self.PATH, self.INTERFACE, "GetActive", None, None,
            Gio.DBusCallFlags.NO_AUTO_START, 3000, None, answered,
        )

    def _set(self, active: bool) -> None:
        if active != self.active:
            self.active = active
            self._changed()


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
