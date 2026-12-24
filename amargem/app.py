"""Aplicação: ciclo de vida, linha de comando, janelas e notificações."""

import logging
import os
import signal
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID, APP_NAME, __version__, atmosphere, entrelinhas, paths, reminders
from .config import Config
from .content import display_title, format_datetime, plain_text
from .i18n import _
from .migrations import NewerSchemaError
from .models import Note, TextTooLongError, clean_received
from .notebook import Notebook
from .service import Service
from .shell import ExtensionManager, ScreenLock
from .storage import Storage
from .sync import Sync
from .updates import Release, Updater

log = logging.getLogger(__name__)
FALLBACK_DELAY = 2500
START_TIMEOUT = 15
# Leva ao processo reaberto a versão que acabou de ser instalada.
UPDATED = "A_MARGEM_UPDATED"
# Códigos de saída de --from-entrelinhas e --import-stdin; fazem parte do contrato.
EXIT_FAILED, EXIT_INVALID_TEXT, EXIT_TOO_LONG = 1, 2, 3

OPTIONS = (
    ("background", "b", GLib.OptionArg.NONE, _("Inicia sem abrir a central"), None),
    ("new", "n", GLib.OptionArg.NONE, _("Cria uma nota"), None),
    ("import-stdin", "", GLib.OptionArg.NONE, _("Cria uma nota com o texto da entrada padrão"), None),
    ("from-entrelinhas", "", GLib.OptionArg.STRING,
     _("Cria uma nota com um trecho do Entrelinhas; “-” lê a entrada padrão"), _("TEXTO")),
    ("format", "", GLib.OptionArg.STRING, _("Formato do trecho: txt ou md"), _("FORMATO")),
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
        self.sync: Sync | None = None
        self.companion: entrelinhas.Installation | None = None
        self._deliveries: dict[str, list[Callable[[str], None]]] = {}
        self.updater = Updater(lambda: self.notebook.flush(), self._restart_updated)
        self.relaunch = False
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
        excerpt = options.lookup_value("from-entrelinhas", GLib.VariantType("s"))
        if excerpt is None and not options.contains("import-stdin"):
            return -1
        try:
            if excerpt is None:
                # Lido aqui: a entrada padrão pertence a este processo, não à instância aberta.
                text = sys.stdin.buffer.read().decode("utf-8", "replace").replace("\0", "")
                if not text.strip():
                    raise ValueError(_("Nenhum texto recebido."))
                options.insert_value("text", GLib.Variant("s", text))
            else:
                text = excerpt.get_string()
                if text == "-":
                    text = sys.stdin.buffer.read().decode("utf-8")
                options.insert_value("from-entrelinhas", GLib.Variant("s", clean_received(text)))
                kind = options.lookup_value("format", GLib.VariantType("s"))
                if kind and kind.get_string() not in ("txt", "md"):
                    raise ValueError(_("O formato deve ser txt ou md."))
        except ValueError as error:
            message = _("O texto não está em UTF-8.") if isinstance(error, UnicodeDecodeError) \
                else str(error)
            print(message, file=sys.stderr)
            return EXIT_TOO_LONG if isinstance(error, TextTooLongError) else EXIT_INVALID_TEXT
        if not self._ensure_running():
            print(_("Não foi possível iniciar o À Margem."), file=sys.stderr)
            return EXIT_FAILED
        return -1

    @staticmethod
    def _ensure_running() -> bool:
        """Inicia o serviço à parte: este processo só entrega o texto e devolve o resultado."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        except GLib.Error:
            return False

        def running() -> bool:
            return bus.call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                "NameHasOwner", GLib.Variant("(s)", (APP_ID,)), None, Gio.DBusCallFlags.NONE,
                -1, None).unpack()[0]

        if running():
            return True
        program = sys.argv[:1] if os.path.basename(sys.argv[0]) != "__main__.py" \
            else ["-m", __package__]
        subprocess.Popen(
            [sys.executable, *program, "--background"], start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + START_TIMEOUT
        while time.monotonic() < deadline:
            if running():
                return True
            time.sleep(0.05)
        return False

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
            can_send=lambda: self.can_send,
            send_note=self.send_to_entrelinhas,
        )
        if self.get_dbus_connection():
            self.service.export(self.get_dbus_connection())
        self.extension = ExtensionManager(self.get_dbus_connection(), self._notify_shell)
        self.lock = ScreenLock(self.get_dbus_connection(), self._lock_changed)
        self._add_actions()
        self._add_icons()
        style = self.get_style_manager()
        self.sync = Sync(self.config, style.get_dark)
        self._apply_theme()
        style.connect("notify::dark", lambda *_args: self._system_theme_changed())
        self.config.connect(self._setting_changed)
        self.companion = entrelinhas.detect()
        self.sync.connect(self._companion_changed)
        self.sync.start(watch=self.companion is not None)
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
        if self.sync:
            self.sync.close()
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

    def _restart_updated(self, release: Release) -> None:
        """Os arquivos já são os novos: continuar neste processo misturaria as versões."""
        os.environ[UPDATED] = str(release.version)
        self.relaunch = True
        self.quit_safely()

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
            return self._receive(command, options)
        elif options.get("new"):
            self.new_note(title=options.get("title", ""))
        elif files:
            self.open_linked([Path(file.get_path()) for file in files if file.get_path()])
        elif not options.get("background"):
            self.open_central()
        return 0

    def _receive(self, command: Gio.ApplicationCommandLine, options: dict[str, Any]) -> int:
        excerpt, title = options.get("from-entrelinhas"), options.get("title", "")
        if excerpt:
            self.refresh_companion()
        try:
            if excerpt:
                note = self.notebook.receive(
                    excerpt, title, "Entrelinhas",
                    "markdown" if options.get("format") == "md" else "text")
            else:
                note = self.notebook.create_from_text(options["text"], title)
        except ValueError as error:
            command.printerr_literal(f"{error}\n")
            return EXIT_TOO_LONG if isinstance(error, TextTooLongError) else EXIT_INVALID_TEXT
        except (OSError, sqlite3.Error) as error:
            log.error("Falha ao guardar um texto recebido: %s", type(error).__name__)
            command.printerr_literal(_("Não foi possível guardar a nota.") + "\n")
            return EXIT_FAILED
        self.present_note(note.id)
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

    def edit_note(self, note_id: str) -> None:
        """Leva a uma nota já existente onde ela mora, pronta para escrever."""
        note = self.notebook.get(note_id)
        if self.uses_window(note):
            self.open_note(note_id)
            return
        # A mesma nota não fica em dois lugares: a janela aberta pelo menu dá a vez ao original.
        self.notebook.flush()
        self._close_window(note_id)
        if not note.is_open or note.is_collapsed:
            self.notebook.update(note_id, is_open=True, is_collapsed=False)
        self.service.focus_note(note_id)

    # Entrelinhas

    @property
    def can_send(self) -> bool:
        """Sem a sincronização ligada ou sem o Entrelinhas, o botão de envio não aparece."""
        return bool(self.companion and self.sync and self.sync.enabled)

    def refresh_companion(self) -> None:
        """O Entrelinhas pode ser instalado ou removido com o À Margem aberto."""
        before = self.companion
        self.companion = entrelinhas.detect()
        if self.companion:
            self.sync.watch()
        if before != self.companion:
            self._companion_changed()

    def _companion_changed(self) -> None:
        self.service.settings_changed()
        self._redraw()

    def send_to_entrelinhas(self, note_id: str, finished: Callable[[str], None]) -> None:
        """Leva uma cópia da nota; `finished` recebe o resultado de `entrelinhas.Delivery`."""
        if note_id in self._deliveries:  # Um segundo clique espera o mesmo envio.
            self._deliveries[note_id].append(finished)
            return
        self.notebook.flush()
        try:
            path = entrelinhas.handoff_document(self.notebook.get(note_id))
        except (OSError, ValueError) as error:
            log.warning("Não foi possível preparar um documento: %s", type(error).__name__)
            finished("failed")
            return
        self._deliveries[note_id] = [finished]
        entrelinhas.Delivery(
            path, lambda outcome: self._delivered(note_id, outcome), self.companion)

    def _delivered(self, note_id: str, outcome: str) -> None:
        for finished in self._deliveries.pop(note_id):
            finished(outcome)

    # Janelas

    def open_central(self) -> None:
        self.refresh_companion()
        if self.central is None:
            from .ui.main_window import MainWindow

            self.central = MainWindow(self)
            self.central.connect("close-request", self._central_closed)
            if version := os.environ.pop(UPDATED, ""):
                self.central.toast(
                    _("Atualizado para a versão {version}. A extensão acompanha no próximo "
                      "login.").format(version=version))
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
        elif name == "cursor":
            self._redraw()
        elif name == "notes_hidden":
            self.sync_windows(hiding=self.config["notes_hidden"])

    def _add_icons(self) -> None:
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        for directory in paths.icon_dirs():
            theme.add_search_path(str(directory))

    def _apply_theme(self) -> None:
        style, theme = self.get_style_manager(), self.config["theme"]
        if theme == atmosphere.SYSTEM:
            style.set_color_scheme(Adw.ColorScheme.DEFAULT)
        else:
            style.set_color_scheme(
                Adw.ColorScheme.FORCE_DARK if atmosphere.ATMOSPHERES[theme].dark
                else Adw.ColorScheme.FORCE_LIGHT)
        if atmosphere.set_current(atmosphere.resolve(theme, style.get_dark())):
            self.service.atmosphere_changed()
            self._redraw()

    def _system_theme_changed(self) -> None:
        if self.config["theme"] == atmosphere.SYSTEM:
            self._apply_theme()
            self.sync.system_changed()

    def _redraw(self) -> None:
        from .ui.looks import refresh_looks

        refresh_looks()
        for window in self.note_windows.values():
            window.show_note()
        if self.central:
            self.central.redraw()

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
