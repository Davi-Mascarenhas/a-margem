"""Serviço D-Bus que liga o aplicativo à extensão do GNOME Shell e a outros programas."""

import json
import logging
from collections.abc import Callable
from typing import Any

from gi.repository import Gio, GLib

from . import highlight, images
from .content import display_title, format_datetime, markdown_markup
from .atmosphere import current
from .models import KIND_LABELS, Note, TextTooLongError
from .notebook import Notebook
from .palette import appearance, luminance
from .reminders import parse
from .storage import NoteNotFoundError

log = logging.getLogger(__name__)
BUS_NAME = INTERFACE = "io.github.bitdevy.AMargem"
OBJECT_PATH = "/io/github/bitdevy/AMargem"
ERROR = f"{INTERFACE}.Error"

INTROSPECTION = f"""
<node>
  <interface name="{INTERFACE}">
    <method name="ListNotes"><arg name="section" type="s" direction="in"/><arg name="notes" type="s" direction="out"/></method>
    <method name="GetNote"><arg name="id" type="s" direction="in"/><arg name="note" type="s" direction="out"/></method>
    <method name="CreateNote"><arg name="values" type="s" direction="in"/><arg name="id" type="s" direction="out"/></method>
    <method name="UpdateNote"><arg name="id" type="s" direction="in"/><arg name="changes" type="s" direction="in"/></method>
    <method name="MoveNote">
      <arg name="id" type="s" direction="in"/><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/>
      <arg name="monitor" type="s" direction="in"/><arg name="workspace" type="i" direction="in"/>
    </method>
    <method name="ResizeNote">
      <arg name="id" type="s" direction="in"/><arg name="width" type="i" direction="in"/><arg name="height" type="i" direction="in"/>
    </method>
    <method name="ToggleItem"><arg name="id" type="s" direction="in"/><arg name="item" type="s" direction="in"/></method>
    <method name="CloseNote"><arg name="id" type="s" direction="in"/></method>
    <method name="TrashNote"><arg name="id" type="s" direction="in"/></method>
    <method name="DuplicateNote"><arg name="id" type="s" direction="in"/><arg name="copy" type="s" direction="out"/></method>
    <method name="Undo"><arg name="id" type="s" direction="in"/></method>
    <method name="Redo"><arg name="id" type="s" direction="in"/></method>
    <method name="SnoozeReminder"><arg name="id" type="s" direction="in"/><arg name="minutes" type="i" direction="in"/></method>
    <method name="FinishReminder"><arg name="id" type="s" direction="in"/></method>
    <method name="SetNotesVisible"><arg name="visible" type="b" direction="in"/></method>
    <method name="ToggleNotesVisible"><arg name="visible" type="b" direction="out"/></method>
    <method name="OpenCentral"/>
    <method name="Quit"/>
    <method name="OpenNote"><arg name="id" type="s" direction="in"/></method>
    <method name="EditNote"><arg name="id" type="s" direction="in"/><arg name="window" type="s" direction="out"/></method>
    <method name="CreateNoteFromClipboard"><arg name="text" type="s" direction="in"/><arg name="id" type="s" direction="out"/></method>
    <method name="CreateNoteFromExternal">
      <arg name="text" type="s" direction="in"/><arg name="title" type="s" direction="in"/>
      <arg name="source" type="s" direction="in"/><arg name="id" type="s" direction="out"/>
    </method>
    <method name="SendToEntrelinhas">
      <arg name="id" type="s" direction="in"/><arg name="outcome" type="s" direction="out"/>
    </method>
    <method name="GetSettings"><arg name="settings" type="s" direction="out"/></method>
    <method name="ListWindows"><arg name="windows" type="s" direction="out"/></method>
    <method name="RegisterShell"><arg name="info" type="s" direction="in"/></method>
    <signal name="NotesChanged"/>
    <signal name="NoteUpdated"><arg name="id" type="s"/><arg name="note" type="s"/></signal>
    <signal name="NoteDeleted"><arg name="id" type="s"/></signal>
    <signal name="VisibilityChanged"><arg name="visible" type="b"/></signal>
    <signal name="SettingsChanged"><arg name="settings" type="s"/></signal>
    <signal name="WindowsChanged"><arg name="windows" type="s"/></signal>
  </interface>
</node>
"""

SHELL_SETTINGS = (
    "animations", "blur", "snap_to_grid", "snap_to_notes", "grid_size", "default_monitor",
    "new_note_workspace", "notes_hidden", "cursor",
)
# Vincular arquivos exige uma escolha explícita na interface do aplicativo.
PROTECTED = {"id", "linked_path", "created_at", "updated_at", "is_deleted", "deleted_at"}


# Respondem quando o trabalho termina, e não ao fim da chamada.
DEFERRED = {"SendToEntrelinhas"}


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def payload(note: Note) -> dict[str, Any]:
    """Nota pronta para desenhar: a extensão não calcula contraste nem formatação."""
    result = note.to_dict()
    look = appearance(note.color, note.style, note.opacity, note.data)
    dark = luminance(look["ink"]) > 0.4
    result.update(look=look, label=display_title(note), kind_label=KIND_LABELS[note.kind], markup="")
    if note.kind == "markdown" and note.data.get("preview"):
        result["markup"] = markdown_markup(note.body, links=False)
    elif note.kind == "code":
        result["markup"] = highlight.markup(note.body, note.data.get("language", "auto"), dark)
    if note.kind == "image":
        path = images.path_of(note.data.get("image", ""))
        result["image_path"] = str(path) if path else ""
    due = note.reminder_due or note.reminder_at
    result["reminder_label"] = format_datetime(parse(due)) if due else ""
    return result


class Service:
    def __init__(
        self,
        notebook: Notebook,
        *,
        open_central: Callable[[], None],
        open_note: Callable[[str], None],
        edit_note: Callable[[str], str],
        list_windows: Callable[[], dict[str, Any]],
        shell_changed: Callable[[bool], None],
        quit_app: Callable[[], None],
        can_send: Callable[[], bool] = lambda: False,
        send_note: Callable[[str, Callable[[str], None]], None] = lambda _id, done: done("failed"),
    ):
        self.notebook = notebook
        self.open_central = open_central
        self.open_note = open_note
        self.edit_note = edit_note
        self.list_windows = list_windows
        self.shell_changed = shell_changed
        self.quit_app = quit_app
        self.can_send = can_send
        self.send_note = send_note
        self.connection: Gio.DBusConnection | None = None
        self.shell_sender = ""
        self.shell_info: dict[str, Any] = {}
        self._registration = self._watch = self._name = 0
        self._handlers = [
            notebook.connect("note-added", self._note_changed),
            notebook.connect("note-updated", self._note_changed),
            notebook.connect("note-removed", lambda _n, note_id: self.signal("NoteDeleted", "(s)", note_id)),
            notebook.connect("reset", lambda _n: self.signal("NotesChanged")),
        ]
        self._disconnect_config = notebook.config.connect(self._setting_changed)

    # Ciclo de vida

    def export(self, connection: Gio.DBusConnection, own_name: bool = True) -> None:
        interface = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION).interfaces[0]
        self.connection = connection
        self._registration = connection.register_object(OBJECT_PATH, interface, self._call, None, None)
        if own_name:
            self._name = Gio.bus_own_name_on_connection(
                connection, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, None
            )

    def close(self) -> None:
        for handler in self._handlers:
            self.notebook.disconnect(handler)
        self._disconnect_config()
        if self._watch:
            Gio.bus_unwatch_name(self._watch)
        if self._name:
            Gio.bus_unown_name(self._name)
        if self.connection and self._registration:
            self.connection.unregister_object(self._registration)
        self.connection = None

    @property
    def shell_active(self) -> bool:
        return bool(self.shell_sender)

    # Sinais

    def signal(self, name: str, signature: str = "", *values: Any) -> None:
        if self.connection is None or self.connection.is_closed():
            return
        parameters = GLib.Variant(signature, values) if signature else None
        self.connection.emit_signal(None, OBJECT_PATH, INTERFACE, name, parameters)

    def _note_changed(self, _notebook: Notebook, note_id: str, *_changed: Any) -> None:
        # Sem a extensão ninguém consome o conteúdo, então nada trafega pelo barramento.
        note = self.notebook.find(note_id) if self.shell_active else None
        if note:
            self.signal("NoteUpdated", "(ss)", note_id, _dump(payload(note)))

    def _setting_changed(self, name: str) -> None:
        if name == "notes_hidden":
            self.signal("VisibilityChanged", "(b)", not self.notebook.config[name])
        if name in SHELL_SETTINGS:
            self.settings_changed()

    def settings_changed(self) -> None:
        self.signal("SettingsChanged", "(s)", self._settings())

    def atmosphere_changed(self) -> None:
        """As cores vão junto de cada nota; só as da Atmosfera mudam com ela."""
        self.settings_changed()
        for note in self.notebook.visible():
            if note.style == "atmosphere":
                self._note_changed(self.notebook, note.id)

    def windows_changed(self) -> None:
        self.signal("WindowsChanged", "(s)", _dump(self.list_windows()))


    def _settings(self) -> str:
        look = current()
        return _dump({
            **{name: self.notebook.config[name] for name in SHELL_SETTINGS},
            "can_send": self.can_send(), "accent": look.accent, "accent_text": look.accent_text,
        })

    # Métodos

    def _call(
        self, _connection, sender, _path, _interface, method, parameters, invocation
    ) -> None:
        try:
            handler = getattr(self, f"_do_{method}")
            if method in DEFERRED:
                handler(*parameters.unpack(), invocation)
                return
            result = (
                handler(sender, *parameters.unpack())
                if method == "RegisterShell"
                else handler(*parameters.unpack())
            )
        except NoteNotFoundError:
            invocation.return_dbus_error(f"{ERROR}.NotFound", "Nota não encontrada.")
        except TextTooLongError as error:
            invocation.return_dbus_error(f"{ERROR}.TooLong", str(error))
        except (ValueError, TypeError, KeyError, StopIteration) as error:
            invocation.return_dbus_error(f"{ERROR}.Invalid", f"Pedido inválido: {type(error).__name__}")
        except Exception:
            log.exception("Falha ao atender %s", method)
            invocation.return_dbus_error(f"{ERROR}.Failed", "Não foi possível concluir o pedido.")
        else:
            invocation.return_value(result)

    def _do_ListNotes(self, section: str) -> GLib.Variant:
        notes = self.notebook.visible() if section == "visible" else self.notebook.query(section)
        return GLib.Variant("(s)", (_dump([payload(note) for note in notes]),))

    def _do_GetNote(self, note_id: str) -> GLib.Variant:
        return GLib.Variant("(s)", (_dump(payload(self.notebook.get(note_id))),))

    def _do_CreateNote(self, values: str) -> GLib.Variant:
        return self._created(self.notebook.create(**self._changes(values)))

    def _do_UpdateNote(self, note_id: str, changes: str) -> None:
        # A extensão já esvaziou o que tinha a enviar: daqui em diante o texto é do aplicativo.
        if not self.notebook.save(note_id, **self._changes(changes)):
            raise OSError("gravação pendente")

    @staticmethod
    def _changes(text: str) -> dict[str, Any]:
        values = json.loads(text)
        if not isinstance(values, dict) or PROTECTED & values.keys():
            raise ValueError("campos não permitidos")
        return values

    @staticmethod
    def _created(note: Note) -> GLib.Variant:
        return GLib.Variant("(s)", (note.id,))

    def _do_MoveNote(self, note_id: str, x: int, y: int, monitor: str, workspace: int) -> None:
        self.notebook.update(
            note_id, x=x, y=y, monitor_connector=monitor, workspace_index=workspace
        )

    def _do_ResizeNote(self, note_id: str, width: int, height: int) -> None:
        self.notebook.update(note_id, width=width, height=height)

    def _do_ToggleItem(self, note_id: str, item_id: str) -> None:
        self.notebook.toggle_item(note_id, item_id)

    def _do_CloseNote(self, note_id: str) -> None:
        self.notebook.close_note(note_id)

    def _do_TrashNote(self, note_id: str) -> None:
        self.notebook.trash([note_id])

    def _do_DuplicateNote(self, note_id: str) -> GLib.Variant:
        return self._created(self.notebook.duplicate(note_id))

    def _do_Undo(self, note_id: str) -> None:
        self.notebook.undo(note_id)

    def _do_Redo(self, note_id: str) -> None:
        self.notebook.redo(note_id)

    def _do_SnoozeReminder(self, note_id: str, minutes: int) -> None:
        self.notebook.snooze(note_id, min(10080, max(1, minutes)))

    def _do_FinishReminder(self, note_id: str) -> None:
        self.notebook.finish_reminder(note_id)

    def _do_SetNotesVisible(self, visible: bool) -> None:
        self.notebook.config["notes_hidden"] = not visible

    def _do_ToggleNotesVisible(self) -> GLib.Variant:
        hidden = not self.notebook.config["notes_hidden"]
        self.notebook.config["notes_hidden"] = hidden
        return GLib.Variant("(b)", (not hidden,))

    def _do_OpenCentral(self) -> None:
        self.open_central()

    def _do_Quit(self) -> None:
        # Só depois desta resposta: encerrar fecha a conexão por onde ela segue.
        GLib.idle_add(self._quit)

    def _quit(self) -> bool:
        self.quit_app()
        return GLib.SOURCE_REMOVE

    def _do_OpenNote(self, note_id: str) -> None:
        self.notebook.get(note_id)
        self.open_note(note_id)

    def _do_EditNote(self, note_id: str) -> GLib.Variant:
        self.notebook.get(note_id)
        return GLib.Variant("(s)", (self.edit_note(note_id),))

    def _do_CreateNoteFromClipboard(self, text: str) -> GLib.Variant:
        if not text.strip():
            raise ValueError("texto vazio")
        return self._created(self.notebook.create_from_text(text))

    def _do_CreateNoteFromExternal(self, text: str, title: str, source: str) -> GLib.Variant:
        return self._created(self.notebook.receive(text, title, source))

    def _do_SendToEntrelinhas(self, note_id: str, invocation: Gio.DBusMethodInvocation) -> None:
        self.notebook.get(note_id)  # Recusa notas inexistentes.
        self.send_note(note_id, lambda outcome: invocation.return_value(
            GLib.Variant("(s)", (outcome,))))

    def _do_GetSettings(self) -> GLib.Variant:
        return GLib.Variant("(s)", (self._settings(),))

    def _do_ListWindows(self) -> GLib.Variant:
        return GLib.Variant("(s)", (_dump(self.list_windows()),))

    def _do_RegisterShell(self, sender: str | None, info: str) -> None:
        self.shell_info = json.loads(info)
        self.shell_sender = sender or "direto"
        if self._watch:
            Gio.bus_unwatch_name(self._watch)
            self._watch = 0
        if sender:
            # Quando a extensão é desligada ou o Shell reinicia, o nome some do barramento.
            self._watch = Gio.bus_watch_name_on_connection(
                self.connection, self.shell_info.get("name") or sender,
                Gio.BusNameWatcherFlags.NONE, None, self._shell_vanished,
            )
        self.shell_changed(True)

    def _shell_vanished(self, *_args: Any) -> None:
        if self.shell_sender:
            self.shell_sender = ""
            self.shell_changed(False)
