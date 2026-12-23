"""Aplicação: ciclo de vida, linha de comando, janelas e notificações."""

import logging
import signal
import sqlite3
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID, APP_NAME, __version__, paths, reminders
from .config import Config
from .content import display_title, format_datetime, plain_text
from .i18n import _
from .migrations import NewerSchemaError
from .models import Note
from .notebook import Notebook
from .service import Service
from .shell import ExtensionManager, ScreenLock
from .storage import Storage

log = logging.getLogger(__name__)
FALLBACK_DELAY = 2500

OPTIONS = (
    ("background", "b", GLib.OptionArg.NONE, _("Inicia sem abrir a central"), None),
    ("new", "n", GLib.OptionArg.NONE, _("Cria uma nota"), None),
    ("import-stdin", "", GLib.OptionArg.NONE, _("Cria uma nota com o texto da entrada padrão"), None),
    ("from-entrelinhas", "", GLib.OptionArg.STRING, _("Cria uma nota com um trecho do Entrelinhas"),
     _("TEXTO")),
    ("title", "", GLib.OptionArg.STRING, _("Título da nota criada"), _("TÍTULO")),
    ("toggle", "", GLib.OptionArg.NONE, _("Mostra ou oculta todas as notas"), None),
    ("quit", "q", GLib.OptionArg.NONE, _("Encerra o aplicativo em execução"), None),
    ("version", "v", GLib.OptionArg.NONE, _("Mostra a versão"), None),
)


class Application(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE | Gio.ApplicationFlags.HANDLES_OPEN,
        )
        self.notebook: Notebook | None = None
        self.service: Service | None = None
        self.extension: ExtensionManager | None = None
        self.central: Any = None
        self.note_windows: dict[str, Any] = {}
        self._shell_listeners: list[Callable[[], None]] = []
        self._fallback_source = 0
        self.lock: ScreenLock | None = None
        self._startup_error = ""
        GLib.set_application_name(APP_NAME)
        GLib.set_prgname(APP_ID)
        Gtk.Window.set_default_icon_name(APP_ID)
        self.set_option_context_parameter_string(_("[ARQUIVO…]"))
        for name, short, kind, description, argument in OPTIONS:
            self.add_main_option(
                name, ord(short) if short else 0, GLib.OptionFlags.NONE, kind, description, argument
            )

    @property
    def config(self) -> Config:
        return self.notebook.config

    @property
    def shell_active(self) -> bool:
        return bool(self.service and self.service.shell_active)

    # Ciclo de vida

    def do_handle_local_options(self, options: GLib.VariantDict) -> int:
        if options.contains("version"):
            print(f"{APP_NAME} {__version__}")
            return 0
        if options.contains("import-stdin"):
            # Lido aqui porque a entrada padrão pertence a este processo, não à instância aberta.
            text = sys.stdin.buffer.read().decode("utf-8", "replace")
            if not text.strip():
                print(_("Nenhum texto recebido."), file=sys.stderr)
                return 1
            options.insert_value("text", GLib.Variant("s", text.replace("\0", "")))
        return -1

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        # Mantém lembretes e notas da área de trabalho mesmo sem janelas abertas.
        self.hold()
        try:
            storage = Storage()
        except (NewerSchemaError, OSError, sqlite3.Error) as error:
            log.error("Não foi possível abrir as notas: %s", type(error).__name__)
            self._startup_error = (
                _("Suas notas foram criadas por uma versão mais recente do À Margem. Atualize o "
                  "aplicativo para abri-las.")
                if isinstance(error, NewerSchemaError)
                else _("Não foi possível abrir o banco de notas. Nenhum dado foi alterado.")
            )
            return
        self.notebook = Notebook(storage, Config())
        self.service = Service(
            self.notebook,
            open_central=self.open_central,
            open_note=self.open_note,
            list_windows=self._describe_windows,
            shell_changed=self._shell_changed,
            quit_app=self.quit_safely,
        )
        if self.get_dbus_connection():
            self.service.export(self.get_dbus_connection())
        self.extension = ExtensionManager(self.get_dbus_connection(), self._notify_shell)
        self.lock = ScreenLock(self.get_dbus_connection(), self._lock_changed)
        self._add_actions()
        self._add_icons()
        self._apply_theme()
        self.config.connect(self._setting_changed)
        self.notebook.connect("note-added", self._note_changed)
        self.notebook.connect("note-updated", self._note_changed)
        self.notebook.connect("note-removed", lambda _n, note_id: self._close_window(note_id))
        self.notebook.connect("reset", self._notes_reset)
        self.notebook.connect("reminder-fired", self._notify_reminder)
        for number in (signal.SIGTERM, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, number, self._terminated)
        GLib.idle_add(self._after_startup)

    def _after_startup(self) -> bool:
        self.notebook.check_reminders()
        self.notebook.storage.refresh_automatic_copy()
        self._wait_for_shell()
        self.sync_windows()
        return GLib.SOURCE_REMOVE

    def _wait_for_shell(self) -> None:
        """Dá tempo para a extensão se apresentar antes de recorrer às janelas."""
        if not self.shell_active and not self._fallback_source:
            self._fallback_source = GLib.timeout_add(FALLBACK_DELAY, self._shell_did_not_answer)

    def _shell_did_not_answer(self) -> bool:
        self._fallback_source = 0
        self.sync_windows()
        self._notify_shell()
        return GLib.SOURCE_REMOVE

    def do_shutdown(self) -> None:
        if self.service:
            self.service.close()
        if self.notebook:
            self.notebook.close()
        Adw.Application.do_shutdown(self)

    def _terminated(self) -> bool:
        self.quit()
        return GLib.SOURCE_REMOVE

    def quit_safely(self, *_args: Any) -> None:
        """Encerra só depois de gravar tudo; se a gravação falhar, avisa e continua aberto."""
        if self.notebook and not self.notebook.flush():
            self.open_central()
            self.central.warn_unsaved()
            return
        if self.central:
            self.central.remember_size()
        self.quit()

    # Linha de comando

    def do_activate(self) -> None:
        self.open_central()

    def do_open(self, files: list[Gio.File], _count: int, _hint: str) -> None:
        self.open_linked([Path(file.get_path()) for file in files if file.get_path()])

    def do_command_line(self, command: Gio.ApplicationCommandLine) -> int:
        options = command.get_options_dict().end().unpack()
        files = [command.create_file_for_arg(name) for name in command.get_arguments()[1:]]
        if self._startup_error:
            command.printerr_literal(self._startup_error + "\n")
            if not options.get("background"):
                self._show_startup_error()
            else:
                self.quit()
            return 1
        if options.get("quit"):
            self.quit_safely()
        elif options.get("toggle"):
            self.config["notes_hidden"] = not self.config["notes_hidden"]
        elif options.get("text") or options.get("from-entrelinhas"):
            excerpt = options.get("from-entrelinhas")
            note = self.notebook.create_from_text(
                excerpt or options["text"], options.get("title", ""),
                tags=["Entrelinhas"] if excerpt else [],
            )
            self.present_note(note.id)
        elif options.get("new"):
            self.new_note(title=options.get("title", ""))
        elif files:
            self.open_linked([Path(file.get_path()) for file in files if file.get_path()])
        elif not options.get("background"):
            self.open_central()
        return 0

    def open_linked(self, paths: list[Path]) -> None:
        """Abre documentos como notas vinculadas, reaproveitando as que já existem."""
        for path in paths:
            linked = {note.linked_path: note.id for note in self.notebook.query()}
            known = linked.get(str(path.resolve()))
            try:
                self.open_note(known or self.notebook.create_linked(path).id)
            except (OSError, ValueError) as error:
                self.open_central()
                self.central.toast(str(error) if isinstance(error, ValueError)
                                   else _("Não foi possível abrir o arquivo."))

    def _show_startup_error(self) -> None:
        dialog = Adw.AlertDialog(heading=APP_NAME, body=self._startup_error)
        dialog.add_response("close", _("Fechar"))
        window = Adw.ApplicationWindow(application=self, title=APP_NAME)
        window.set_default_size(420, 260)
        window.present()
        dialog.connect("response", lambda *_args: self.quit())
        dialog.present(window)

    # Ações

    def _add_actions(self) -> None:
        simple: dict[str, Callable[..., None]] = {
            "quit": self.quit_safely,
            "new-note": lambda *_args: self.new_note(),
            "open-central": lambda *_args: self.open_central(),
            "preferences": lambda *_args: self.open_preferences(),
            "toggle-notes": lambda *_args: self.config.update(
                {"notes_hidden": not self.config["notes_hidden"]}
            ),
        }
        for name, callback in simple.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        with_note: dict[str, Callable[[str], Any]] = {
            "open-note": self.open_note,
            "reminder-snooze": self.notebook.snooze,
            "reminder-done": self.notebook.finish_reminder,
        }
        for name, callback in with_note.items():
            action = Gio.SimpleAction.new(name, GLib.VariantType("s"))
            action.connect("activate", self._run_with_note, callback)
            self.add_action(action)
        self.set_accels_for_action("app.new-note", ["<Control>n"])
        self.set_accels_for_action("app.preferences", ["<Control>comma"])
        self.set_accels_for_action("app.quit", ["<Control>q"])

    def _run_with_note(self, _action, parameter: GLib.Variant, callback: Callable) -> None:
        note_id = parameter.get_string()
        # A nota pode ter sido excluída depois da notificação.
        if self.notebook.find(note_id):
            callback(note_id)

    def new_note(self, kind: str | None = None, **values: Any) -> Note:
        note = self.notebook.create(kind, **values)
        self.present_note(note.id)
        return note

    def present_note(self, note_id: str) -> None:
        """Mostra uma nota recém-criada onde ela pode ser editada de imediato."""
        note = self.notebook.get(note_id)
        if note.display_mode == "desktop" and self.shell_active and not self.config["notes_hidden"]:
            self.service.focus_note(note_id)
        else:
            self.open_note(note_id)

    # Janelas

    def open_central(self) -> None:
        if self.central is None:
            from .ui.main_window import MainWindow

            self.central = MainWindow(self)
            self.central.connect("close-request", self._central_closed)
        self.central.present()

    def _central_closed(self, _window: Gtk.Window) -> bool:
        self.central = None
        if self.config["close_behavior"] == "quit":
            self.quit_safely()
        return False

    def open_preferences(self, page: str = "") -> None:
        self.open_central()
        self.central.open_preferences(page)

    def open_note(self, note_id: str) -> None:
        note = self.notebook.get(note_id)
        if not note.is_open and self.uses_window(note):
            self.notebook.update(note_id, is_open=True)
        window = self.note_windows.get(note_id)
        if window is None:
            window = self._create_window(note_id)
        window.present()
        window.focus_content()

    def _create_window(self, note_id: str) -> Gtk.Window:
        from .ui.note_window import NoteWindow

        window = NoteWindow(self, note_id)
        self.note_windows[note_id] = window
        window.connect("close-request", self._window_closed, note_id)
        # O caminho D-Bus da janela só existe depois de ela entrar no aplicativo.
        self.service.windows_changed()
        return window

    def _window_closed(self, _window: Gtk.Window, note_id: str) -> bool:
        self.note_windows.pop(note_id, None)
        self.notebook.flush()
        note = self.notebook.find(note_id)
        if note and note.is_open and self.uses_window(note) and not self.config["notes_hidden"]:
            self.notebook.close_note(note_id)
        self.service.windows_changed()
        return False

    def _close_window(self, note_id: str) -> None:
        if window := self.note_windows.pop(note_id, None):
            window.destroy()
            self.service.windows_changed()

    def uses_window(self, note: Note) -> bool:
        """Sem a extensão, notas da área de trabalho recorrem a janelas comuns."""
        return note.display_mode != "desktop" or not self.shell_active

    @property
    def shell_may_return(self) -> bool:
        """A extensão some no bloqueio da tela e volta sozinha depois dele."""
        locked = bool(self.lock and self.lock.active)
        return not self.shell_active and (locked or self._fallback_source != 0)

    def sync_windows(self, *, hiding: bool = False) -> None:
        hidden = self.config["notes_hidden"]
        waiting = self.shell_may_return
        wanted = {
            note.id
            for note in self.notebook.visible()
            if not hidden
            and self.uses_window(note)
            and (note.display_mode != "desktop" or not waiting)
        }
        for note_id in wanted - self.note_windows.keys():
            self._create_window(note_id).present()
        for note_id, window in list(self.note_windows.items()):
            note = self.notebook.find(note_id)
            if waiting and not hiding and note and note.display_mode == "desktop":
                continue  # Nada muda até saber se a extensão volta.
            # Janelas abertas só para editar uma nota da área de trabalho continuam abertas.
            editing = note and self.shell_active and note.display_mode == "desktop"
            if note_id in wanted or (hidden and not hiding and note and note.is_open):
                continue  # Com as notas ocultas, só permanece o que o usuário abriu depois.
            if hiding or not editing or window.is_fallback:
                self._close_window(note_id)

    def _describe_windows(self) -> dict[str, dict[str, Any]]:
        result = {}
        for note_id, window in self.note_windows.items():
            note = self.notebook.find(note_id)
            if note:
                own = note.display_mode != "desktop"
                result[f"{self.get_dbus_object_path()}/window/{window.get_id()}"] = {
                    "id": note.id, "above": note.display_mode == "above", "remember": own,
                    "x": note.x if own else -1, "y": note.y if own else -1,
                    "monitor": note.monitor_connector, "workspace": note.workspace_index,
                }
        return result

    # Reações

    def _note_changed(self, _notebook: Notebook, note_id: str, *changed: Any) -> None:
        names = changed[0] if changed else {"is_open"}
        note = self.notebook.get(note_id)
        if note.is_deleted or note.is_archived:
            self._close_window(note_id)
        elif names & {"is_open", "display_mode", "is_deleted", "is_archived"}:
            GLib.idle_add(self._sync_once)
        if "display_mode" in names:
            self.service.windows_changed()

    def _sync_once(self) -> bool:
        self.sync_windows()
        return GLib.SOURCE_REMOVE

    def _notes_reset(self, _notebook: Notebook) -> None:
        for note_id in list(self.note_windows):
            self._close_window(note_id)
        self.sync_windows()

    def _setting_changed(self, name: str) -> None:
        if name == "theme":
            self._apply_theme()
        elif name == "notes_hidden":
            self.sync_windows(hiding=self.config["notes_hidden"])

    def _add_icons(self) -> None:
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        for directory in paths.icon_dirs():
            theme.add_search_path(str(directory))

    def _apply_theme(self) -> None:
        schemes = {
            "light": Adw.ColorScheme.FORCE_LIGHT,
            "dark": Adw.ColorScheme.FORCE_DARK,
            "system": Adw.ColorScheme.DEFAULT,
        }
        self.get_style_manager().set_color_scheme(schemes[self.config["theme"]])

    def _shell_changed(self, active: bool) -> None:
        if active and self._fallback_source:
            GLib.source_remove(self._fallback_source)
            self._fallback_source = 0
        elif not active:
            self._wait_for_shell()
        self.sync_windows()
        self._notify_shell()

    def _notify_shell(self) -> None:
        for listener in tuple(self._shell_listeners):
            listener()

    def _lock_changed(self) -> None:
        if not self.lock.active:
            self._wait_for_shell()

    def watch_shell(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._shell_listeners.append(listener)
        return lambda: self._shell_listeners.remove(listener)

    # Lembretes

    def _notify_reminder(self, _notebook: Notebook, note_id: str, due: str) -> None:
        note = self.notebook.get(note_id)
        moment = reminders.parse(due)
        late = (datetime.now() - moment).total_seconds() > 120
        notification = Gio.Notification.new(display_title(note))
        text = plain_text(note).strip()
        if text == display_title(note):
            text = ""
        when = _("Era para {when}").format(when=format_datetime(moment)) if late else ""
        notification.set_body("\n".join(part for part in (when, text[:200]) if part))
        notification.set_priority(Gio.NotificationPriority.HIGH)
        target = GLib.Variant("s", note_id)
        notification.set_default_action_and_target("app.open-note", target)
        notification.add_button_with_target(_("Adiar 10 min"), "app.reminder-snooze", target)
        notification.add_button_with_target(_("Concluir"), "app.reminder-done", target)
        self.send_notification(f"lembrete-{note_id}", notification)
